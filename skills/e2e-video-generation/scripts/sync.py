#!/usr/bin/env python3
"""一处改、处处改：文案在哪一步改都全局生效，下游哪一步没跟上就标出来。

    vk sync [项目]            # 把最新改动推到所有文字面：script.md ↔ materials/timing.json（谁新以谁为准），
                              # 再刷新字幕挂载（tools/sync-timing.mjs）和速览（tools/build-preview.mjs）；都不花钱
    vk status [项目] [--json] # 每一步（文案 → 分镜 → 动效速览 → 配音 → 成片）是不是最新，落后的说原因和该跑什么

上下游：script.md（作者写的口播 + （画面：…））→ timing.json（拆成字幕行、带时间）→ 动效（compositions/）→
分镜截图 → 速览 preview.html → 配音（assets/voice/，逐句记账在 materials/voice_ledger.json）→ 成片。
文字比对一律逐字比：timing.json 会把一句拆成几行字幕，拆行、空格、标点不算改动。
片尾幕（id 为 outro，sync-timing 自动补的签名句）不参与比对，也不会被覆盖。

出片闸门：vk render 前要求文案、配音都是最新；vk deliver 前还要求输入的成片比动效、配音、时间轴都新。
"""
from __future__ import annotations

import argparse
import difflib
import json
import re
import subprocess
import sys
import time
from pathlib import Path

PUNCT = re.compile(r"[\s，。！？、；：,.!?;:“”\"'‘’（）()《》【】—…·\-]+")
NOTE_RE = re.compile(r"^[（(](.*)[)）]\s*$")
AUTO_SCENES = {"outro"}
LEDGER = "materials/voice_ledger.json"


def norm(t: str) -> str:
    return PUNCT.sub("", t or "").lower()


def read(p: Path) -> str:
    try:
        return p.read_text("utf-8")
    except Exception:
        return ""


def fmt_time(t: float) -> str:
    return time.strftime("%m-%d %H:%M", time.localtime(t)) if t else "—"


MOTION = ["compositions/*.html", "assets/*.js", "assets/*.css"]   # 动效源文件（index.html 会被 sync-timing 改写，不算）
GENERATED = {"timing.js"}   # sync-timing 按时间轴生成的文件，不算「动效改了」


def newest(p: Path, pats) -> tuple[float, str]:
    best, name = 0.0, ""
    for pat in pats:
        for q in p.glob(pat):
            if q.is_file() and "node_modules" not in q.parts and q.name not in GENERATED:
                m = q.stat().st_mtime
                if m > best:
                    best, name = m, str(q.relative_to(p))
    return best, name


# ------------------------------------------------------------------ script.md
def parse_script_md(md: str):
    """script.md：# 标题，## 分幕，一句口播一行；整行括号是画面要求（挂在上一句）。"""
    title, scenes, intro = "", [], []
    for row, raw in enumerate(md.splitlines()):
        line = raw.strip()
        if not line:
            continue
        if line.startswith("# "):
            title = line[2:].strip()
            continue
        if line.startswith("## "):
            scenes.append(dict(name=line[3:].strip(), lines=[]))
            continue
        if not scenes:
            intro.append(line)
            continue
        m = NOTE_RE.match(line)
        if m:
            note = re.sub(r"^画面[:：]\s*", "", m.group(1))
            if scenes[-1]["lines"]:
                scenes[-1]["lines"][-1]["shots"].append(note)
            else:
                scenes[-1].setdefault("shots", []).append(note)
            continue
        scenes[-1]["lines"].append(dict(text=line, shots=[], row=row))
    return dict(title=title, intro=intro, scenes=scenes)


def spoken(timing: dict):
    """参与比对的字幕行（去掉自动补的片尾幕）。"""
    return [l for l in timing.get("lines", []) if l.get("scene") not in AUTO_SCENES]


# ------------------------------------------------------------------ 逐字比对
def _owners(lines):
    owner, s = [], ""
    for k, ln in enumerate(lines):
        s += ln
        owner += [k] * len(ln)
    return s, owner


def diff_lines(a_lines, b_lines):
    """以 a 为底逐字比 b。返回 (a 每句的分段 [(eq|del|ins, 文本)], a 里改过的句子序号)。只差空格、标点的不算。"""
    a_str, owner = _owners(a_lines)
    b_str = "".join(b_lines)
    segs = [[] for _ in a_lines]
    changed = set()

    def put(k, kind, text):
        if text:
            if segs[k] and segs[k][-1][0] == kind:
                segs[k][-1] = (kind, segs[k][-1][1] + text)
            else:
                segs[k].append((kind, text))

    def emit(kind, i, j):
        x = i
        while x < j:
            k, y = owner[x], x
            while y < j and owner[y] == k:
                y += 1
            put(k, kind, a_str[x:y])
            if kind == "del":
                changed.add(k)
            x = y

    if not a_lines:
        return segs, []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a_str, b_str, autojunk=False).get_opcodes():
        old, new = a_str[i1:i2], b_str[j1:j2]
        if op == "equal" or (not norm(old) and not norm(new)):
            emit("eq", i1, i2)
            continue
        if old:
            emit("eq" if not norm(old) else "del", i1, i2)
        if new and norm(new):
            k = owner[i1] if i2 > i1 else owner[i1 - 1] if i1 > 0 else 0   # 替换算在原句；纯插入挂到前一个字所在的句子
            put(k, "ins", new)
            changed.add(k)
    return segs, sorted(changed)


def apply_to_timing(t_lines, md_lines):
    """把 script.md 的字推进 timing 的字幕行：行的切分尽量不动，改的字落到原来所在的那一行。"""
    t_str, owner = _owners(t_lines)
    md_str = "".join(md_lines)
    new = [""] * len(t_lines)
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, t_str, md_str, autojunk=False).get_opcodes():
        if op == "equal":
            for x in range(i2 - i1):
                new[owner[i1 + x]] += md_str[j1 + x]
        elif op in ("insert", "replace"):
            k = owner[i1] if op == "replace" else owner[i1 - 1] if i1 > 0 else 0
            new[k] += md_str[j1:j2]
    return [x.strip() for x in new]


# ------------------------------------------------------------------ 推送
def push(proj: Path, rebuild=True, quiet=False) -> int:
    """把最新的一边推到另一边。返回改了几句。"""
    sp, tp = proj / "script.md", proj / "materials/timing.json"
    if not (sp.exists() and tp.exists()):
        if not quiet:
            print("只有一份文案（script.md 或 timing.json），不用同步")
        return 0
    md = parse_script_md(read(sp))
    timing = json.loads(read(tp))
    flat = [l for sc in md["scenes"] for l in sc["lines"]]
    tl = spoken(timing)
    segs, changed = diff_lines([l["text"] for l in flat], [l["text"] for l in tl])
    if not changed:
        if not quiet:
            print("✓ script.md 和 timing.json 一致")
        if rebuild:
            refresh(proj, quiet)
        return 0
    stamp = time.strftime("%Y%m%d-%H%M%S")
    ver = proj / "versions"
    ver.mkdir(exist_ok=True)
    if tp.stat().st_mtime > sp.stat().st_mtime:   # 后面的步骤改了字 → 写回 script.md
        rows = read(sp).splitlines()
        for k in changed:
            new = "".join(t for kind, t in segs[k] if kind != "del").strip()
            print(f"  script.md 第 {k + 1} 句：{flat[k]['text']}\n      → {new}")
            rows[flat[k]["row"]] = new
        (ver / f"script_{stamp}.md").write_text(read(sp), "utf-8")
        sp.write_text("\n".join(rows) + "\n", "utf-8")
        print(f"已把 timing.json 的 {len(changed)} 处改动写回 script.md（旧版在 versions/）")
    else:                                          # 作者在 script.md 改了 → 推进 timing.json
        t_scenes = [s for s in timing.get("scenes", []) if s.get("id") not in AUTO_SCENES]
        if len(md["scenes"]) != len(t_scenes):
            sys.exit(f"✗ 分幕变了（script.md {len(md['scenes'])} 幕，timing.json {len(t_scenes)} 幕）："
                     "加删幕要同时建 / 删 composition，不能只推文字。请 Claude 按新分幕处理。")
        new_texts = apply_to_timing([l["text"] for l in tl], [l["text"] for l in flat])
        (ver / f"timing_{stamp}.json").write_text(read(tp), "utf-8")
        for l, txt in zip(tl, new_texts):
            if txt != l["text"]:
                print(f"  timing.json：{l['text']}\n      → {txt or '（删掉）'}")
                l["text"] = txt
        timing["lines"] = [l for l in timing["lines"] if l.get("text")]
        tp.write_text(json.dumps(timing, ensure_ascii=False, indent=1) + "\n", "utf-8")
        long = [l["text"] for l in tl if len(l["text"]) > 40]
        print(f"已把 script.md 的 {len(changed)} 处改动推进 timing.json（旧版在 versions/）"
              + (f"；有 {len(long)} 行字幕超过 40 字，配音后看要不要拆" if long else ""))
    if rebuild:
        refresh(proj, quiet)
    return len(changed)


def refresh(proj: Path, quiet=False):
    """不花钱的下游：字幕挂载、速览。"""
    for s in ("sync-timing.mjs", "build-preview.mjs"):
        if (proj / "tools" / s).exists():
            r = subprocess.run(["node", f"tools/{s}"], cwd=proj, capture_output=True, text=True)
            if r.returncode:
                print(f"⚠ tools/{s} 失败：{(r.stderr or r.stdout).strip()[-300:]}")
            elif not quiet:
                print(f"  ✓ tools/{s}")


# ------------------------------------------------------------------ 配音记账
def write_ledger(proj: Path, lines, tag: str, *, scene_mode: bool = False):
    """vk voice 配完调用：记下每句配的是什么字（key = 幕id_序号）。

    按幕连续合成时每句共用 assets/voice/scene_<幕id>.mp3，但账本仍逐句记录，
    这样改稿/查旧账的逻辑不变。
    """
    lp = proj / LEDGER
    old = json.loads(read(lp) or "{}").get("lines", {}) if lp.exists() else {}
    led = {"tag": tag, "at": time.strftime("%Y-%m-%d %H:%M:%S"), "lines": {}}
    for l in lines:
        name = f"scene_{l['scene']}" if scene_mode else l["_key"]
        f = proj / f"assets/voice/{name}.mp3"
        if f.exists() and l.get("_cache") and Path(l["_cache"]).exists():   # 这次真的有「当前文字」的配音
            led["lines"][l["_key"]] = {"text": l["text"], "say": l.get("_say", ""), "mtime": round(f.stat().st_mtime, 1)}
        elif l["_key"] in old:                                                 # 这次没配（--only 之外），保留旧账
            led["lines"][l["_key"]] = old[l["_key"]]
    (proj / LEDGER).write_text(json.dumps(led, ensure_ascii=False, indent=1) + "\n", "utf-8")


def stale_voice(proj: Path, timing: dict):
    """改过字、配音还是旧的句子（timing 里的序号）。有账按账比；没账的旧项目返回 None。"""
    lp = proj / LEDGER
    if not lp.exists():
        return None
    led = json.loads(read(lp)).get("lines", {})
    out, idx = [], {}
    for i, l in enumerate(timing.get("lines", [])):
        k = idx.get(l["scene"], 0)
        idx[l["scene"]] = k + 1
        rec = led.get(f"{l['scene']}_{k}")
        if rec is None or norm(rec["text"]) != norm(l["text"]):
            out.append(i)
    return out


# ------------------------------------------------------------------ 状态
def embedded_timing(html_path: Path):
    try:
        with html_path.open("r", encoding="utf-8", errors="ignore") as fh:
            head = fh.read(4_000_000)
        m = re.search(r"window\.EVG_TIMING\s*=\s*(\{.*?\});\s*</script>", head, re.S)
        return json.loads(m.group(1)) if m else None
    except Exception:
        return None


def status(p: Path):
    """每一步：s=ok|stale，msg 一句人话，fix 要做什么，cmd 跑什么。顺序：文案 → 分镜 → 动效速览 → 配音 → 成片；另挂一条 L2 rubric 状态。"""
    st = []
    tp = p / "materials/timing.json"
    timing = json.loads(read(tp) or "{}")
    t_lines = [l["text"] for l in spoken(timing)]
    tj = tp.stat().st_mtime if tp.exists() else 0
    sp = p / "script.md"
    if sp.exists() and t_lines:
        flat = [l for sc in parse_script_md(read(sp))["scenes"] for l in sc["lines"]]
        _, ch = diff_lines([l["text"] for l in flat], t_lines)
        if not ch:
            st.append(dict(k="doc", name="文案", s="ok", msg="script.md 和 timing.json 逐字一致"))
        elif tj > sp.stat().st_mtime:
            st.append(dict(k="doc", name="文案", s="stale", msg=f"后面的步骤改过 {len(ch)} 句的字，script.md 还是旧的",
                           fix="把改动写回 script.md（保留画面要求）", cmd="vk sync <作品>"))
        else:
            st.append(dict(k="doc", name="文案", s="stale", msg=f"script.md 改了 {len(ch)} 句，还没推进 timing.json，后面的步骤都没跟上",
                           fix="把改动推进 timing.json，再刷新字幕和速览", cmd="vk sync <作品>"))
    motion_t, motion_f = newest(p, MOTION)
    boards_t, _ = newest(p, ["pages/frames/*.png", "boards/stills/*.png", "boards/*.png", "pages/storyboard.html", "storyboard.html"])
    if boards_t:
        bad = motion_t > boards_t + 60
        st.append(dict(k="sb", name="分镜", s="stale" if bad else "ok",
                       msg=f"分镜截于 {fmt_time(boards_t)}，之后动效又改过（{motion_f}，{fmt_time(motion_t)}）" if bad else f"分镜截于 {fmt_time(boards_t)}，之后动效没再改",
                       fix="按现在的动效重截分镜" if bad else "", cmd="vk pages storyboard <作品>" if bad else ""))
    pv = p / "preview.html"
    if pv.exists():
        pv_t, why = pv.stat().st_mtime, []
        emb = embedded_timing(pv)
        if emb and t_lines:
            _, ch = diff_lines([l["text"] for l in spoken(emb)], t_lines)
            if ch:
                why.append(f"速览里有 {len(ch)} 句的字和现在的文案不一样")
            if abs((emb.get("total") or 0) - (timing.get("total") or 0)) > 0.05:
                why.append(f"速览时长 {emb.get('total')} 秒，现在的时间轴是 {timing.get('total')} 秒")
        if motion_t > pv_t + 5:
            why.append(f"动效在 {fmt_time(motion_t)} 又改过（{motion_f}），速览是 {fmt_time(pv_t)} 打的包")
        elif not emb and tj > pv_t + 5:
            why.append(f"时间轴在 {fmt_time(tj)} 改过，速览是 {fmt_time(pv_t)} 打的包")
        st.append(dict(k="mv", name="动效速览", s="stale" if why else "ok", msg="；".join(why) or f"速览 {fmt_time(pv_t)}，和文案、动效一致",
                       fix="重新打包速览" if why else "", cmd="vk preview <作品>" if why else ""))
    voice_t, _ = newest(p, ["assets/voice/*.mp3", "assets/voice/*.wav"])
    if voice_t and t_lines:
        sv = stale_voice(p, timing)
        if sv:
            st.append(dict(k="vo", name="配音", s="stale", lines=sv,
                           msg=f"第 {', '.join(str(i + 1) for i in sv[:8])}{' 等' if len(sv) > 8 else ''} 句改过字，配音还是旧的（共 {len(sv)} 句）",
                           fix=f"只重配这 {len(sv)} 句（没改的句子走缓存）", cmd="vk voice <作品>"))
        elif sv is None:
            st.append(dict(k="vo", name="配音", s="ok", msg=f"配音 {fmt_time(voice_t)}（这条片子配音时还没有逐句记账，只能按时间判断）"))
        else:
            st.append(dict(k="vo", name="配音", s="ok", msg="每句配音都对得上现在的文案"))
    import rubric
    rp = p / "materials/rubric.json"
    rr = rubric.check(p, require_file=False)
    hard = any(s == "✗" for s, _, _ in rr.items)
    pending = any(code == "L2-unknown" and s == "△" for s, code, _ in rr.items)
    if not rp.exists():
        st.append(dict(k="l2", name="L2 rubric", s="stale", msg="还没有 materials/rubric.json",
                       fix="生成这一期的逐期清单并逐条判定", cmd="vk rubric init <作品>"))
    elif hard or pending:
        st.append(dict(k="l2", name="L2 rubric", s="stale", msg="L2 rubric 有未通过项、缺证据或未判定的核心项",
                       fix="查看具体条目并修掉", cmd="vk rubric check <作品>"))
    else:
        st.append(dict(k="l2", name="L2 rubric", s="ok", msg="L2 rubric 存在，strict 通过"))
    import artifacts
    mp4s = artifacts.films(p)[0]
    if mp4s:
        mt = mp4s[0].stat().st_mtime
        up = max(motion_t, voice_t, tj)
        bad = up > mt + 60
        st.append(dict(k="pub", name="成片", s="stale" if bad else "ok",
                       msg=f"成片出于 {fmt_time(mt)}，之后又改过（最近 {fmt_time(up)}），不是最新版" if bad else f"成片出于 {fmt_time(mt)}，之后没再改",
                       fix="动效和配音都定了以后重新出片" if bad else "", cmd="vk render <作品>，再 vk deliver" if bad else ""))
    return st


def gate(proj: Path, video: Path | None = None):
    """出片闸门：返回不通过的原因列表（空 = 可以出片）。"""
    bad = [f"{x['name']}：{x['msg']}" for x in status(proj) if x["k"] in ("doc", "vo") and x["s"] == "stale"]
    if video is not None and video.exists():
        tj = (proj / "materials/timing.json").stat().st_mtime
        motion_t, motion_f = newest(proj, MOTION)
        voice_t, _ = newest(proj, ["assets/voice/*.mp3"])
        up = max(tj, motion_t, voice_t)
        if up > video.stat().st_mtime + 5:
            bad.append(f"成片 {video.name} 出于 {fmt_time(video.stat().st_mtime)}，之后动效 / 配音 / 时间轴又改过（{fmt_time(up)}），先重新 vk render")
    return bad


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    a1 = sp.add_parser("sync", help="把最新改动推到所有文字面，并刷新字幕和速览")
    a1.add_argument("project", nargs="?", default=".")
    a1.add_argument("--no-rebuild", action="store_true", help="只同步文字，不跑 sync-timing / build-preview")
    a2 = sp.add_parser("status", help="每一步是不是最新")
    a2.add_argument("project", nargs="?", default=".")
    a2.add_argument("--json", action="store_true")
    a = ap.parse_args()
    proj = Path(a.project).resolve()
    if a.cmd == "sync":
        push(proj, rebuild=not a.no_rebuild)
        return 0
    st = status(proj)
    if a.json:
        print(json.dumps(st, ensure_ascii=False, indent=1))
    else:
        for x in st:
            print(("✓ " if x["s"] == "ok" else "⚠ ") + f"{x['name']}：{x['msg']}"
                  + (f"\n    要做的：{x['fix']}（{x['cmd'].replace('<作品>', str(proj))}）" if x["s"] != "ok" else ""))
    return 1 if any(x["s"] != "ok" for x in st) else 0


if __name__ == "__main__":
    sys.exit(main())
