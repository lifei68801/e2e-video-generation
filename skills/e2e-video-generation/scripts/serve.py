#!/usr/bin/env python3
"""工作台的本地服务和收件箱：作者在网页里点「提交意见」，agent 不用回终端粘贴就能收到。

    vk serve [项目] [--port 8765]      # 只监听 127.0.0.1；用 http://127.0.0.1:端口/workbench.html 打开工作台
    vk inbox [项目] --wait [--timeout 秒] [--apply]   # 阻塞到有新的未读消息，打印内容并标记已读
    vk inbox [项目] --reply "一句话回执"               # 处理完告诉页面（pages/inbox/reply.json）

流程：工作台「提交意见」→ POST /api/send → 服务把这次导出（和「复制意见」同格式的 JSON）写到
pages/inbox/<时间戳>.json → `vk inbox --wait` 返回并把它移到 pages/inbox/done/ → agent 处理 → `vk inbox --reply …`
→ 页面轮询 /api/reply，显示「助手：…」和刷新按钮。

接口（都只在本机）：
  GET  /api/ping    服务在不在（页面据此决定按钮是「提交意见」还是退回「复制意见」）
  POST /api/send    收一次导出，写进 pages/inbox/
  GET  /api/reply   读 pages/inbox/reply.json
  POST /api/rebuild 跑 vk preview（顺带刷新工作台），改完稿子后重建预览用
  其他 GET          只读项目目录里的文件（workbench.html、pages/、preview.html、renders/ …），不列目录

--apply：消息里的口播、画面描述、备注和 timing.json 对不上时，自动走 `vk pages script --apply` 的逻辑写回；
风格选择、分镜意见、动效备注原样打印给 agent，不自动处理。
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import re
import uuid
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import find_project  # noqa: E402

HERE = Path(__file__).resolve().parent
MAX_BODY = 8 * 1024 * 1024


def inbox_dir(proj):
    return proj / "pages/inbox"


def unread(proj):
    d = inbox_dir(proj)
    return sorted(f for f in d.glob("*.json") if f.name != "reply.json") if d.exists() else []


def write_json(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name("." + uuid.uuid4().hex + ".tmp")
    try:
        tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def enqueue(proj, data):
    if not isinstance(data, dict):
        raise ValueError("消息格式不正确")
    d = inbox_dir(proj)
    if d.resolve() != proj.resolve() / "pages/inbox":
        raise ValueError("收件箱必须放在本项目内")
    now = time.time()
    sid = time.strftime("%Y%m%d-%H%M%S", time.localtime(now)) + f"-{int(now * 1000) % 1000:03d}-{uuid.uuid4().hex[:8]}"
    write_json(d / f"{sid}.json", data)
    return {"ok": True, "id": sid, "at": now}


def receipt(proj, sid):
    if not re.fullmatch(r"[0-9a-f-]{8,60}", sid):
        return {"status": "unknown"}
    d = inbox_dir(proj)
    result = d / "replies" / f"{sid}.json"
    if result.is_file():
        return dict(status="replied", **json.loads(result.read_text("utf-8")))
    if (d / "done" / f"{sid}.json").is_file():
        return {"status": "read"}
    return {"status": "queued" if (d / f"{sid}.json").is_file() else "unknown"}


def make_handler(proj):
    class H(SimpleHTTPRequestHandler):
        def __init__(self, *a, **k):
            super().__init__(*a, directory=str(proj), **k)

        def log_message(self, *a):
            pass

        def _json(self, obj, code=200):
            b = json.dumps(obj, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def end_headers(self):
            if self.path.endswith((".html", "/")) or "?" in self.path:
                self.send_header("Cache-Control", "no-store")
            super().end_headers()

        def list_directory(self, path):
            self.send_error(404)
            return None

        def guess_type(self, path):
            t = super().guess_type(path)
            return t + "; charset=utf-8" if t in ("text/html", "text/plain", "text/css", "application/javascript", "text/javascript") else t

        def do_GET(self):
            p = self.path.split("?")[0]
            if p == "/api/ping":
                return self._json({"ok": True, "project": proj.name})
            if p.startswith("/api/reply/"):
                return self._json(receipt(proj, p.split("/")[-1]))
            if p == "/api/reply":
                f = inbox_dir(proj) / "reply.json"
                return self._json(json.loads(f.read_text(encoding="utf-8")) if f.exists() else {})
            f = Path(self.translate_path(self.path)).resolve()
            if not f.is_relative_to(proj.resolve()):
                return self.send_error(404)
            parts = f.relative_to(proj.resolve()).parts
            if any(k.startswith(".") for k in parts) or parts[:2] == ("pages", "inbox"):
                return self.send_error(404)
            rng = self.headers.get("Range", "")
            if rng.startswith("bytes=") and f.is_file():
                return self._range(f, rng)
            return super().do_GET()

        def _range(self, f, rng):
            # 视频要能拖到中间：浏览器按 Range 取片段，不支持的话 currentTime 一设就回到 0
            size = f.stat().st_size
            a, _, b = rng[6:].split(",")[0].partition("-")
            try:
                start = int(a) if a else max(0, size - int(b))
                end = min(int(b), size - 1) if (a and b) else size - 1
            except ValueError:
                return super().do_GET()
            if start >= size or start > end:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.end_headers()
                return
            self.send_response(206)
            self.send_header("Content-Type", self.guess_type(str(f)))
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.send_header("Content-Length", str(end - start + 1))
            self.end_headers()
            with open(f, "rb") as fh:
                fh.seek(start)
                left = end - start + 1
                while left > 0:
                    chunk = fh.read(min(left, 1 << 16))
                    if not chunk:
                        break
                    try:
                        self.wfile.write(chunk)
                    except (BrokenPipeError, ConnectionResetError):
                        return
                    left -= len(chunk)

        def do_POST(self):
            p = self.path.split("?")[0]
            host = self.headers.get("Host")
            if host not in {f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"} or self.headers.get("Origin") != f"http://{host}":
                return self._json({"ok": False, "error": "仅允许本机工作台提交"}, 403)
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                return self._json({"ok": False, "error": "错误的内容长度"}, 400)
            if not 0 <= n <= MAX_BODY:
                return self._json({"ok": False, "error": "too large"}, 413)
            body = self.rfile.read(n) if n else b""
            if p == "/api/send":
                try:
                    data = json.loads(body.decode("utf-8"))
                except Exception:
                    return self._json({"ok": False, "error": "不是 JSON"}, 400)
                try:
                    return self._json(enqueue(proj, data))
                except ValueError as exc:
                    return self._json({"ok": False, "error": str(exc)}, 400)
            if p == "/api/rebuild":
                r = subprocess.run([sys.executable, str(HERE / "vk"), "preview", str(proj)], capture_output=True, text=True, timeout=600)
                return self._json({"ok": r.returncode == 0, "tail": (r.stdout + r.stderr)[-400:]})
            self.send_error(404)
    return H


def serve(a):
    proj = find_project(a.project, need_index=False)
    if not proj:
        sys.exit(f"{a.project} 不是画面项目（要有 materials/timing.json）")
    try:
        srv = ThreadingHTTPServer(("127.0.0.1", a.port), make_handler(proj))
    except OSError as e:
        sys.exit(f"端口 {a.port} 起不来（{e.strerror}）：换一个 --port，或者已经有一个 vk serve 在跑了")
    print(f"工作台：http://127.0.0.1:{a.port}/workbench.html（只监听本机；Ctrl-C 停）", flush=True)
    print(f"收件箱：{inbox_dir(proj)}；agent 用 vk inbox --wait 等消息", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


def lines_differ(proj, data):
    cur = json.loads((proj / "materials/timing.json").read_text(encoding="utf-8"))
    body = [l for l in cur["lines"] if l.get("scene") != "outro"]
    a = [(l.get("scene"), l["text"], l.get("shot", ""), l.get("note", "")) for l in body]
    b = [(x["scene"], x["text"], x.get("shot", ""), x.get("note", "")) for x in data.get("lines", [])]
    return a != b


def show(proj, f, apply):
    try:
        txt = f.read_text(encoding="utf-8")
    except FileNotFoundError:
        return
    done = inbox_dir(proj) / "done"
    done.mkdir(exist_ok=True)
    try:
        f.rename(done / f.name)
    except FileNotFoundError:
        return
    print(f"=== 新消息 {f.name} ===")
    print(txt.rstrip())
    if apply:
        try:
            data = json.loads(txt)
        except Exception:
            data = {}
        if data.get("vk") == "script-desk" and isinstance(data.get("lines"), list) and (lines_differ(proj, data) or data.get("voice_adjust")):   # 配音 tab 的调整也要写回
            import script_desk
            script_desk.apply(proj, str(done / f.name))
        else:
            print("（文案没变，不用写回 timing.json）")
    sys.stdout.flush()


def inbox(a):
    folder = Path(a.project).resolve()
    proj = folder if (folder / "pages/inbox").is_dir() else find_project(a.project, need_index=False)
    if not proj:
        sys.exit(f"{a.project} 不是画面项目或还没有收件箱")
    if inbox_dir(proj).resolve() != proj.resolve() / "pages/inbox":
        sys.exit("收件箱必须在本项目内")
    if a.reply is not None:
        d = inbox_dir(proj)
        d.mkdir(parents=True, exist_ok=True)
        reply = {"text": a.reply, "at": time.time()}
        if a.id:
            if receipt(proj, a.id)["status"] != "read":
                sys.exit("请先读取该消息，再按消息编号回复。")
            reply["id"] = a.id
            write_json(d / "replies" / f"{a.id}.json", reply)
        else:
            # 只有一条已读未回时，旧命令也能准确关联编号。
            pending = [f.stem for f in (d / "done").glob("*.json") if receipt(proj, f.stem)["status"] == "read"]
            if len(pending) == 1:
                reply["id"] = pending[0]
                write_json(d / "replies" / f"{pending[0]}.json", reply)
            elif len(pending) > 1:
                sys.exit("有多条已读消息，请用 --id 指定回复对象。")
            write_json(d / "reply.json", reply)
        print(f"已回执 {a.id or '旧版工作台'}")
        return
    end = time.time() + a.timeout if a.wait else 0
    while True:
        fs = [f for f in unread(proj) if not a.id or f.stem == a.id]
        if a.id and not fs and not a.wait and not a.peek:
            sys.exit("这条消息不存在或已读取，请核对消息编号。")
        if a.peek:
            for f in fs:
                print(f.stem, json.loads(f.read_text("utf-8")).get("target", "助手"))
            return
        if fs:
            for f in fs:
                show(proj, f, a.apply)
            return
        if not a.wait:
            print("没有未读消息")
            return
        if a.timeout and time.time() > end:
            print(f"等了 {a.timeout:g} 秒，没有新消息")
            sys.exit(3)
        time.sleep(1)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    p = sp.add_parser("serve")
    p.add_argument("project", nargs="?", default=".")
    p.add_argument("--port", type=int, default=8765)
    p.set_defaults(f=serve)
    p = sp.add_parser("inbox")
    p.add_argument("project", nargs="?", default=".")
    p.add_argument("--wait", action="store_true", help="没有未读消息就一直等")
    p.add_argument("--timeout", type=float, default=0, help="--wait 最多等几秒（默认一直等；超时退出码 3）")
    p.add_argument("--apply", action="store_true", help="文案有改动就写回 timing.json（同 vk pages script --apply）")
    p.add_argument("--id", help="只读或回复指定编号的消息")
    p.add_argument("--peek", action="store_true", help="只列出未读消息编号和目标，不标记已读")
    p.add_argument("--reply", metavar="文字", help="不读消息，写一句回执给页面显示")
    p.set_defaults(f=inbox)
    a = ap.parse_args()
    a.f(a)


if __name__ == "__main__":
    main()
