#!/usr/bin/env python3
"""创作工作台：一个常驻的本机网页，左边是全部作品（视频 + 图文，正在做的和历史的），右边按工序切 tab。

    python3 studio.py [--port 8760]      # 打开 http://127.0.0.1:8760/

作品放在哪由本机配置 ~/.config/evg-studio/config.json 决定（不进仓库）：
    {"video_roots": [{"path": "...", "layout": "episodes"|"flat", "group": "早期视频"}],
     "tuwen_roots": [{"path": "..."}], "series_names": {"vg_视频模型": "视频模型"}}

现有项目只在明确提交时写入 pages/inbox/。新建空白视频使用仓库模板，不调用模型。
只用标准库，只监听 127.0.0.1。
"""
from __future__ import annotations

import argparse
import base64
import json
import mimetypes
import os
import re
import sys
import subprocess
import tempfile
import shlex
import shutil
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "skills/e2e-video-generation/scripts"))
import artifacts
from serve import enqueue, receipt
from codex_viewer import MODEL
import sync as vsync  # noqa: E402  一致性检查和视频流程共用一份（vk status / vk sync）
CONFIG = Path(os.environ.get("EVG_STUDIO_CONFIG", "~/.config/evg-studio/config.json")).expanduser()

VIDEO_EXT = {".mp4", ".mov", ".webm", ".m4v"}
AUDIO_EXT = {".mp3", ".wav", ".m4a"}
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg"}
DOC_EXT = {".pdf"}
TEXT_EXT = {".md", ".txt", ".html", ".json"}
SKIP_DIRS = {"node_modules", "__pycache__", ".git", "_old", "_snap", ".hyperframes", "vendor", "fonts"}


ROOT = None
CREATE_LOCK = threading.Lock()
SCRIPTS = HERE.parent / "skills/e2e-video-generation/scripts"


def load_config():
    if ROOT:
        return {"video_roots": [{"path": str(ROOT), "layout": "flat", "group": "正在做"}]}
    if CONFIG.exists():
        return json.loads(CONFIG.read_text("utf-8"))
    return {"video_roots": [], "tuwen_roots": [], "series_names": {}}


def draft_root():
    for root in load_config().get("video_roots", []):
        base = Path(root["path"]).expanduser().resolve()
        if base.is_dir() and not root.get("legacy") and root.get("writable", True):
            return base / "_wip" if root.get("layout") == "episodes" else base
    return None


def create_work(data):
    title = str(data.get("title", "")).strip()
    direction = str(data.get("direction", "")).strip()
    if not re.fullmatch(r"[\w][\w .，、？（）()！-]{0,69}", title) or len(direction) > 2000:
        raise ValueError("片名须为 1–70 个字，避免目录符号。方向最多 2000 字。")
    base = draft_root()
    if not base or base.is_symlink():
        raise ValueError("请用 --root 指定可写作品目录，或配置 video_roots")
    with CREATE_LOCK:
        base.mkdir(parents=True, exist_ok=True)
        dest = base / title
        if dest.exists() or dest.is_symlink():
            raise ValueError("已有同名作品，请改名或直接打开它。")
        with tempfile.TemporaryDirectory(dir=base, prefix=".evg-") as td:
            src = Path(td) / "video"
            subprocess.run([sys.executable, str(SCRIPTS / "vk"), "new", "video", "--local", "--dir", td,
                            "--style", "paper", "--no-outro"], cwd=HERE, capture_output=True, check=True, timeout=15)
            brief = src / "BRIEF.md"
            brief.write_text(("# " + title + "\n\n" + direction + "\n\n" if direction else "") +
                             brief.read_text("utf-8").replace("「video」", "「" + title + "」"), encoding="utf-8")
            (src / "发布记录.md").write_text(f"# {title}\n\n| 平台 | 最终链接 | 上传时间 | 对应提交 |\n| --- | --- | --- | --- |\n", encoding="utf-8")
            if shutil.which("git"):
                subprocess.run(["git", "init", "-q", "-b", "main"], cwd=src, check=True, timeout=10)
            src.rename(dest)
        return wid(dest)


def wid(path: Path) -> str:
    return base64.urlsafe_b64encode(str(path).encode()).decode().rstrip("=")


def unwid(s: str) -> Path:
    return Path(base64.urlsafe_b64decode(s + "=" * (-len(s) % 4)).decode())


def mtime(p: Path) -> float:
    """作品的最后修改时间：看几处常改的文件，不全盘扫。"""
    best = p.stat().st_mtime
    for name in ("script.md", "materials/timing.json", "materials/facts.md", "preview.html", "post.json",
                 "上传版.md", "deliver", "studio.json", "BRIEF.md"):
        q = p / name
        if q.exists():
            best = max(best, q.stat().st_mtime)
    return best


# ------------------------------------------------------------------ 扫作品
def split_date(name: str):
    m = re.match(r"^(\d{4}-?\d{2}-?\d{2})[_ ]?(.*)$", name)
    if m:
        d = m.group(1).replace("-", "")
        return f"{d[:4]}-{d[4:6]}-{d[6:]}", m.group(2) or name
    m = re.match(r"^(\d{2})_(.*)$", name)
    if m:
        return "", f"{m.group(1)} · {m.group(2)}"
    return "", name


def video_status(p: Path) -> str:
    if artifacts.films(p)[0]:
        return "已出片"
    if artifacts.covers(p):
        return "做封面"
    if (p / "preview.html").exists():
        return "动效中"
    if any((p / x).is_file() for x in ("storyboard.html", "boards/storyboard.html", "pages/storyboard.html")):
        return "分镜"
    if (p / "styles").is_dir():
        return "定风格"
    if (p / "script.md").is_file():
        return "写稿中"
    if (p / "materials/timing.json").is_file():
        try:
            if json.loads(read(p / "materials/timing.json", 8_000_000)).get("lines"):
                return "写稿中"
        except (ValueError, AttributeError):
            return "待检查"
    return "找材料"


def looks_like_video(p: Path) -> bool:
    return any((p / n).exists() for n in ("index.html", "script.md", "BRIEF.md", "materials", "preview.html"))


def scan(cfg):
    works = []
    names = cfg.get("series_names", {})
    for root in cfg.get("video_roots", []):
        base = Path(root["path"]).expanduser().resolve()
        if not base.is_dir():
            continue
        if root.get("layout") == "episodes":
            for series in sorted(base.iterdir()):
                if not series.is_dir() or series.is_symlink() or (series.name.startswith((".", "_")) and series.name != "_wip"):
                    continue
                for ep in sorted(series.iterdir()):
                    if ep.is_dir() and not ep.is_symlink() and not ep.name.startswith(("_", ".")) and looks_like_video(ep):
                        date, title = split_date(ep.name)
                        works.append(dict(kind="video", group=names.get(series.name, series.name), path=ep,
                                          title=title, date=date, series_done=not series.name.startswith("_")))
        else:
            for ep in sorted(base.iterdir()):
                if ep.is_dir() and not ep.is_symlink() and not ep.name.startswith(("_", ".")) and (root.get("legacy") or looks_like_video(ep)):
                    works.append(dict(kind="video", group=root.get("group", base.name), path=ep,
                                      title=ep.name, date="", legacy=root.get("legacy", False)))
    for root in cfg.get("tuwen_roots", []):
        base = Path(root["path"]).expanduser().resolve()
        if not base.is_dir():
            continue
        for pj in base.rglob("post.json"):  # tw 工作台的项目
            p = pj.parent
            try:
                topic = json.loads(pj.read_text("utf-8")).get("topic") or p.name
            except Exception:
                topic = p.name
            date, _ = split_date(p.name)
            works.append(dict(kind="tuwen", group="图文 · 正在做", path=p, title=topic, date=date, status="写稿中"))
        sent = base / "已发送"
        if sent.is_dir():
            for week in sent.iterdir():
                if not week.is_dir():
                    continue
                for post in week.iterdir():
                    if post.is_dir() and not (post / "post.json").exists():
                        date, title = split_date(post.name)
                        works.append(dict(kind="tuwen", group="图文 · 已发布", path=post, title=title.strip(),
                                          date=date, status="已发布"))
    out = []
    for w in works:
        p = w["path"]
        w.setdefault("status", video_status(p) if w["kind"] == "video" else "")
        if w["kind"] == "video" and w.get("series_done"):
            w["status"] = "已归档"  # 移到系列目录不表示已发布
        elif w["kind"] == "video" and w.get("legacy") and w["status"] != "已出片":
            w["status"] = "旧项目"
        out.append(dict(id=wid(p), kind=w["kind"], group=w["group"], title=w["title"], date=w["date"],
                        status=w["status"], mtime=mtime(p)))
    out.sort(key=lambda w: -w["mtime"])
    return list({w["id"]: w for w in out}.values())


# ------------------------------------------------------------------ 读作品
def read(p: Path, limit=400_000):
    try:
        with p.open(encoding="utf-8") as stream:
            return stream.read(limit)
    except Exception:
        return ""


def list_files(base: Path, sub: str, depth=3):
    """materials/ 这类目录下的素材文件，按类型分好。"""
    root = base / sub
    out = []
    if not root.is_dir():
        return out
    for dp, dns, fns in os.walk(root):
        rel_depth = Path(dp).relative_to(root).parts
        dns[:] = [d for d in dns if d not in SKIP_DIRS and not d.startswith(".") and len(rel_depth) < depth]
        for f in sorted(fns):
            ext = Path(f).suffix.lower()
            if f.startswith(".") or re.search(r"(_bak\d*|\.part)$", Path(f).stem + ext):
                continue
            kind = ("video" if ext in VIDEO_EXT else "audio" if ext in AUDIO_EXT else "image" if ext in IMAGE_EXT
                    else "pdf" if ext in DOC_EXT else "text" if ext in TEXT_EXT else None)
            if not kind or (kind == "text" and ext == ".json"):
                continue
            q = Path(dp) / f
            if not q.is_file() or q.is_symlink():
                continue
            out.append(dict(path=str(q.relative_to(base)), name=f, kind=kind, size=q.stat().st_size))
    return out


def parse_facts(md: str):
    rows = []
    for line in md.splitlines():
        if not line.startswith("|") or re.match(r"^\|\s*-", line):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if cells and (cells[0].isdigit() or cells[0] == "#"):
            cells = cells[1:]
        if len(cells) < 2 or not cells[0] or cells[0] in ("稿子说法", "说法", "事实", "说法 / 数字", "内容", "主张"):
            continue
        rows.append(dict(claim=cells[0], source=" | ".join(x for x in cells[1:] if x)))
    return rows


parse_script_md = vsync.parse_script_md


def script_from_timing(t: dict):
    names = {s["id"]: s.get("name", s["id"]) for s in t.get("scenes", [])}
    scenes, cur = [], None
    for ln in t.get("lines", []):
        if not cur or cur["id"] != ln.get("scene"):
            cur = dict(id=ln.get("scene"), name=names.get(ln.get("scene"), ln.get("scene")), lines=[])
            scenes.append(cur)
        cur["lines"].append(dict(text=ln["text"], shots=[s for s in [ln.get("shot")] if s]))
    return dict(title="", intro=[], scenes=scenes)


def parse_upload(md: str):
    """上传版.md：第一行标题，末尾 # 开头的一行是话题，中间是正文。"""
    lines = [l.rstrip() for l in md.strip().splitlines()]
    if not lines:
        return {}
    title = lines[0].lstrip("# ").strip()
    tags = ""
    body = lines[1:]
    while body and not body[-1].strip():
        body.pop()
    if body and re.match(r"^#\S", body[-1].strip()):
        tags = body.pop().strip()
    return dict(title=title, body="\n".join(body).strip(), tags=tags)


def voice_lines(p: Path, timing: dict):
    """每句的配音文件和它后面的停顿。配音文件按 assets/voice/<幕>_<序号>.mp3 找。"""
    vdir = p / "assets/voice"
    lines = timing.get("lines", [])
    out, idx = [], {}
    for i, ln in enumerate(lines):
        sc = ln.get("scene", "")
        k = idx.get(sc, 0)
        idx[sc] = k + 1
        f = vdir / f"{sc}_{k}.mp3"
        if not f.is_file():
            f = f.with_suffix(".wav")
        nxt = lines[i + 1].get("t") if i + 1 < len(lines) else None
        out.append(dict(i=i, scene=sc, text=ln["text"], t=ln.get("t"), end=ln.get("end"),
                        gap=round(nxt - ln["end"], 2) if nxt is not None and ln.get("end") is not None else None,
                        audio=str(f.relative_to(p)) if f.exists() else None))
    return out


def detail(p: Path, kind=None):
    st = read(p / "studio.json")
    state = json.loads(st) if st else {}
    if (p / "post.json").exists():
        return dict(kind="tuwen", path=str(p), name=p.name, tw=json.loads(read(p / "post.json") or "{}"),
                    facts=parse_facts(read(p / "facts.md")), state=state,
                    files=list_files(p, ".", 2))
    if kind == "tuwen" or p.parent.parent.name == "已发送":
        imgs = [f for f in list_files(p, ".", 2) if f["kind"] == "image"]
        src = next((q for pat in ("上传版.md", "*上传版.md", "线上正文.md", "发布信息.md", "*.md") for q in sorted(p.glob(pat))
                    if "OCR" not in q.name and "页面说明" not in q.name), None)
        return dict(kind="tuwen", path=str(p), name=p.name, upload=parse_upload(read(src)) if src else {},
                    upload_src=src.name if src else None,
                    info=read(p / "发布信息.md"), draft=[f for f in list_files(p, "Draft", 1) if f["kind"] == "text"],
                    images=imgs, state=state)
    timing = json.loads(read(p / "materials/timing.json", 8_000_000) or "{}")
    md, changes = None, []
    if (p / "script.md").exists():
        md = parse_script_md(read(p / "script.md"))
        script, script_src = md, "script.md"
        if timing.get("lines"):
            flat = [l for sc in md["scenes"] for l in sc["lines"]]
            segs, changes = vsync.diff_lines([l["text"] for l in flat], [l["text"] for l in vsync.spoken(timing)])
            newer = (p / "materials/timing.json").stat().st_mtime > (p / "script.md").stat().st_mtime
            for k in changes:
                flat[k]["segs"] = segs[k]
                flat[k]["by"] = "timing" if newer else "script"
            if changes:
                script_src = "script.md，叠上 timing.json 里的改动" if newer else "script.md（比 timing.json 新）"
    elif timing.get("lines"):
        script, script_src = script_from_timing(timing), "materials/timing.json"
    else:
        script, script_src = dict(title="", intro=[], scenes=[]), None
    mats = list_files(p, "materials") + [f for f in list_files(p, "assets/figures", 1)]
    for extra in ("BRIEF.md", "SPEC.md", "STORYBOARD.md", "REVIEW.md", "项目状态.md"):
        if (p / extra).exists():
            mats.append(dict(path=extra, name=extra, kind="text", size=(p / extra).stat().st_size))
    boards = []
    for d in ("pages/frames", "boards/stills", "storyboard"):
        boards += [f for f in list_files(p, d, 1) if f["kind"] == "image"]
    individual = [item for item in boards if "contact-sheet" not in item["name"]]
    if individual:
        boards = individual
    for item in boards:
        at = re.search(r"-at-([0-9.]+)s[.]", item["name"])
        if at and re.fullmatch(r"\d+(?:\.\d+)?", at[1]):
            sec = float(at[1])
            item["at"] = sec
            item["caption"] = next((ln["text"] for ln in timing.get("lines", [])
                                    if ln.get("t", 0) <= sec < ln.get("end", 0)), "")
    board_page = next((f for f in ("storyboard.html", "boards/storyboard.html", "pages/storyboard.html")
                       if (p / f).is_file()), None)
    styles = []
    for d in ("styles", "variants", "pages/frames-styles"):
        if (p / d).is_dir():
            for v in sorted((p / d).iterdir()):
                if v.is_dir() and not v.is_symlink() and not any(it["name"] == v.name for it in styles):
                    shots = [f for f in list_files(p, "pages/frames-styles/" + v.name, 1) if f["kind"] == "image"][:6]
                    if not shots:
                        shots = [f for f in list_files(p, f"{d}/{v.name}", 1) if f["kind"] == "image"][:6]
                    meta = json.loads(read(v / "STYLE.json") or "{}")
                    styles.append(dict(name=v.name, label=meta.get("name", v.name), desc=meta.get("desc", ""),
                                       shots=shots, preview=f"{d}/{v.name}/preview.html" if (v / "preview.html").exists() else None))
    def media(path):
        return dict(path=path.relative_to(p).as_posix(), name=path.name, size=path.stat().st_size)
    final, other = artifacts.films(p)
    deliver, drafts = [media(q) for q in final], [media(q) for q in other]
    covers = [media(q) for q in artifacts.covers(p)]
    copy = artifacts.caption(p)
    return dict(kind="video", path=str(p), name=p.name, facts=parse_facts(read(p / "materials/facts.md")),
                materials=mats, script=script, script_src=script_src, timing_total=timing.get("total"),
                scenes=timing.get("scenes", []), boards=boards, styles=styles,
                preview="preview.html" if (p / "preview.html").exists() else None,
                voice=voice_lines(p, timing) if timing.get("lines") else [],
                videos=deliver, drafts=drafts, board_page=board_page,
                brief=read(p / "BRIEF.md", 600),
                overview=next((f for f in ("overview.html", "pages/overview.html") if (p / f).is_file()), None),
                covers=covers, upload=parse_upload(read(copy)) if copy else {},
                state=state, sync=vsync.status(p), script_changes=changes)


# ------------------------------------------------------------------ HTTP
class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body: bytes, ctype="application/json; charset=utf-8", extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj, ensure_ascii=False).encode())

    def do_POST(self):
        # 浏览器只能给本机工作台提交 JSON。作品页面和附件不给写入能力。
        host = self.headers.get("Host")
        port = self.server.server_port
        if host not in {f"127.0.0.1:{port}", f"localhost:{port}"} or self.headers.get("Origin") != f"http://{host}" or self.headers.get("X-EVG-Studio") != "1":
            return self._json({"error": "只允许本机工作台提交"}, 403)
        if self.headers.get_content_type() != "application/json":
            return self._json({"error": "需要 JSON"}, 415)
        try:
            n = int(self.headers.get("Content-Length", 0))
            if not 0 < n <= 1024 * 1024:
                return self._json({"error": "内容过大或为空"}, 413)
            data = json.loads(self.rfile.read(n))
            if not isinstance(data, dict):
                raise ValueError("需要 JSON 对象")
            if self.path == "/api/new":
                key = create_work(data)
                WORKS.update(list=scan(load_config()), at=time.time())
                return self._json({"id": key}, 201)
            if self.path.startswith("/api/send/"):
                key = self.path.split("/")[-1]
                work = next((w for w in WORKS["list"] if w["id"] == key), None)
                if not work or work["kind"] != "video":
                    return self._json({"error": "请选择视频项目"}, 404)
                if data.get("stage") not in ("mat", "doc", "sty", "sb", "mv", "cover", "pub") or data.get("target") not in ("claude", MODEL):
                    raise ValueError("请指定工序和目标助手")
                data.update(vk="studio-feedback", project=work["title"])
                sent = enqueue(unwid(key), data)
                sent["command"] = shlex.join([sys.executable, str(SCRIPTS / "vk"), "inbox",
                                              str(unwid(key)), "--id", sent["id"]])
                return self._json(sent, 201)
        except (ValueError, TypeError) as exc:
            return self._json({"error": str(exc)}, 400)
        except (OSError, subprocess.SubprocessError):
            return self._json({"error": "操作失败，请检查目录权限与本地工具。"}, 500)
        return self._json({"error": "未知请求"}, 404)

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        u = urlparse(self.path)
        if self.headers.get("Host") not in {f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"}:
            return self._json({"error": "仅限本机"}, 403)
        if u.path in ("/video.js", "/video.css"):
            return self.file(HERE / u.path[1:])
        if u.path == "/api/info":
            return self._json({"model": MODEL, "can_create": bool(draft_root()), "version": 2})
        if u.path.startswith("/api/receipt/"):
            bits = u.path.split("/")
            if len(bits) != 5 or not any(w["id"] == bits[3] for w in WORKS["list"]):
                return self._json({"error": "未知作品"}, 404)
            return self._json(receipt(unwid(bits[3]), bits[4]))
        if u.path in ("/", "/index.html"):
            return self._send(200, (HERE / "studio.html").read_bytes(), "text/html; charset=utf-8")
        if u.path == "/api/works":
            if time.time() - WORKS["at"] > 10 or "fresh" in u.query:
                WORKS.update(list=scan(load_config()), at=time.time())
            return self._json(WORKS["list"])
        if u.path.startswith("/api/work/"):
            key = u.path.split("/")[3]
            work = next((w for w in WORKS["list"] if w["id"] == key), None)
            if not work:
                return self._json({"error": "没有这个作品"}, 404)
            try:
                return self._json(detail(unwid(key), work["kind"]))
            except (ValueError, KeyError, OSError, TypeError, AttributeError, IndexError) as exc:
                return self._json({"error": f"作品文件暂时无法读取，请核对稿件与时间轴。{type(exc).__name__}"}, 422)
        if u.path.startswith("/f/"):
            parts = u.path.split("/", 3)
            if len(parts) != 4 or not any(w["id"] == parts[2] for w in WORKS["list"]):
                return self._send(404, b"no")
            base = unwid(parts[2]).resolve()
            rel = Path(unquote(parts[3]))
            f = (base / rel).resolve()
            if (not f.is_relative_to(base) or any(k.startswith(".") for k in rel.parts)
                    or "inbox" in f.relative_to(base).parts or not f.is_file()
                    or f.suffix.lower() not in VIDEO_EXT | IMAGE_EXT | AUDIO_EXT | TEXT_EXT | DOC_EXT |
                    {".js", ".css", ".ttf", ".woff", ".woff2", ".otf", ".mjs"}):
                return self._send(404, b"not found", "text/plain")
            return self.file(f)
        self._send(404, b"not found", "text/plain")

    def file(self, f: Path):
        ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
        if ctype.startswith("text/") or f.suffix in (".md",):
            ctype = ("text/plain" if f.suffix == ".md" else ctype) + "; charset=utf-8"
        st = f.stat()
        size = st.st_size
        etag = f'"{st.st_mtime_ns:x}-{size:x}"'
        # 素材文件允许浏览器缓存，改过（mtime 变了）就重新拿
        head = {"Accept-Ranges": "bytes", "ETag": etag, "Cache-Control": "no-cache"}
        if self.headers.get("If-None-Match") == etag:
            self.send_response(304)
            for k, v in head.items():
                self.send_header(k, v)
            return self.end_headers()
        rng = self.headers.get("Range")
        a, b, code = 0, size - 1, 200
        if rng and (m := re.match(r"bytes=(\d*)-(\d*)", rng)):
            a = int(m.group(1)) if m.group(1) else max(0, size - int(m.group(2) or 0))
            # 视频缩略图会发 bytes=0-，每次最多给 2 MB，别把整段视频读进内存
            b = min(int(m.group(2)) if m.group(2) else a + CHUNK - 1, size - 1)
            if not m.group(1):
                b = size - 1
            if a >= size or a > b:
                return self._send(416, b"", extra={"Content-Range": f"bytes */{size}"})
            code = 206
            head["Content-Range"] = f"bytes {a}-{b}/{size}"
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(b - a + 1))
        for k, v in head.items():
            self.send_header(k, v)
        self.end_headers()
        if self.command == "HEAD":
            return
        with f.open("rb") as fh:
            fh.seek(a)
            left = b - a + 1
            try:
                while left > 0 and (buf := fh.read(min(1 << 20, left))):
                    self.wfile.write(buf)
                    left -= len(buf)
            except (BrokenPipeError, ConnectionResetError):
                pass


CHUNK = 2 << 20
WORKS = {"list": [], "at": 0}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    global ROOT
    ap.add_argument("--root", type=Path, help="只看这个目录下的作品。省略时读本机 config.json")
    ap.add_argument("--port", type=int, default=8760)
    sp = ap.add_subparsers(dest="cmd")
    a1 = sp.add_parser("serve", help="起工作台（默认）")
    a1.add_argument("--port", type=int, default=argparse.SUPPRESS)
    a2 = sp.add_parser("check", help="看一个作品哪一步落后于上游（有落后的退出码 1）")
    a2.add_argument("work")
    a3 = sp.add_parser("sync", help="一处改、处处改：script.md ↔ timing.json 谁新以谁为准，再刷新字幕和速览")
    a3.add_argument("work")
    a = ap.parse_args()
    if a.cmd in ("check", "sync"):  # 和 vk status / vk sync 是同一套
        sys.argv = ["sync.py", "status" if a.cmd == "check" else "sync", a.work]
        return vsync.main()
    if a.root:
        ROOT = a.root.expanduser().resolve()
        if not ROOT.is_dir():
            ap.error("--root 需要一个已有的作品目录")
    port = getattr(a, "port", 8760)
    WORKS.update(list=scan(load_config()), at=time.time())
    print(f"创作工作台：http://127.0.0.1:{port}/  （{len(WORKS['list'])} 个作品）", flush=True)
    ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()


if __name__ == "__main__":
    sys.exit(main())
