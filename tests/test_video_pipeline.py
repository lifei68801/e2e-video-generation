"""本机离线回归。只使用临时作品，不调用模型、渲染器或社交平台。"""
from __future__ import annotations

import http.client
import json
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "skills/e2e-video-generation/scripts"
sys.path[:0] = [str(ROOT / "studio"), str(SCRIPTS)]
import studio
import serve
import artifacts
import codex_viewer


class Pipeline(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.old_root = studio.ROOT
        self.old_works = dict(studio.WORKS)
        studio.ROOT = self.root
        self.addCleanup(setattr, studio, "ROOT", self.old_root)
        self.addCleanup(studio.WORKS.update, self.old_works)
        self.server = studio.ThreadingHTTPServer(("127.0.0.1", 0), studio.H)
        t = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        t.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def request(self, path, data=None, status=200, origin=True):
        port = self.server.server_port
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=8)
        headers = {"Content-Type": "application/json", "X-EVG-Studio": "1"}
        if origin:
            headers["Origin"] = f"http://127.0.0.1:{port}"
        body = json.dumps(data) if data is not None else None
        conn.request("POST" if data is not None else "GET", path, body=body, headers=headers)
        resp = conn.getresponse()
        raw = resp.read()
        conn.close()
        self.assertEqual(resp.status, status, raw[:120])
        if "application/json" in resp.headers.get("Content-Type", ""):
            return json.loads(raw)
        return raw

    def vk(self, *args):
        return subprocess.check_output(
            [sys.executable, str(SCRIPTS / "vk"), *map(str, args)],
            text=True, encoding="utf-8", errors="replace",
        )

    def test_explicit_create_and_scoped_inbox(self):
        self.request("/api/new", {"title": "../other"}, 400)
        self.request("/api/new", {"title": "one"}, 403, origin=False)
        title = "测试视频 一"
        key = self.request("/api/new", {"title":title, "direction":"机器人为什么要转弯"}, 201)["id"]
        project = self.root / title
        self.request("/api/new", {"title":title}, 400)
        detail = self.request("/api/work/"+key)
        self.assertIn("机器人为什么要转弯", detail["brief"])
        self.assertEqual(detail["facts"], [])
        self.assertEqual(detail["script"]["scenes"], [])
        self.assertFalse((project / "node_modules").exists())
        timing = project / "materials/timing.json"
        before = timing.read_bytes()
        data = {"stage":"sb","target":codex_viewer.MODEL, "notes":{"sb":"第二镜标出方向"}}
        self.request("/api/send/"+key, dict(data, stage="other"), 400)
        self.request("/api/send/"+key, data, 403, origin=False)
        a,b = [self.request("/api/send/"+key, data, 201)["id"] for _ in range(2)]
        self.assertNotEqual(a,b)
        self.assertEqual(self.request(f"/api/receipt/{key}/{a}")["status"],"queued")
        self.assertIn(codex_viewer.MODEL,self.vk("inbox",project,"--peek"))
        self.assertIn("第二镜",self.vk("inbox",project,"--id",a))
        self.assertEqual(self.request(f"/api/receipt/{key}/{a}")["status"],"read")
        self.vk("inbox",project,"--id",a,"--reply","已标出方向")
        self.assertEqual(self.request(f"/api/receipt/{key}/{a}")["text"],"已标出方向")
        self.assertEqual(self.request(f"/api/receipt/{key}/{b}")["status"],"queued")
        self.request(f"/f/{key}/pages/inbox/{b}.json", status=404)
        self.assertEqual(before, timing.read_bytes())

    def test_existing_projects_and_outputs(self):
        p=self.root/"_wip"/"demo"
        for folder in ["materials","cover","boards/stills","pages/frames-styles/A","renders"]:
            (p/folder).mkdir(parents=True)
        (p/"materials/timing.json").write_text(json.dumps({"lines":[{"scene":"A","text":"这是第二句","t":2,"end":3}]}), encoding="utf-8")
        (p/"materials/facts.md").write_text("| # | 说法 / 数字 | 出处 |\n| --- | --- | --- |\n| 1 | 数字 | 原文 |", encoding="utf-8")
        (p/"boards/stills/contact-sheet-1.jpg").touch()
        (p/"boards/stills/frame-03-at-2.5s.png").touch()
        (p/"pages/frames-styles/A/001.png").touch()
        (p/"cover/封面_3x4.png").touch()
        (p/"renders/master.mp4").touch()
        (p/"上传版.md").write_text("标题\n正文\n#话题", encoding="utf-8")
        d=studio.detail(p,"video")
        self.assertEqual(d["kind"],"video")
        self.assertEqual(d["facts"],[{"claim":"数字","source":"原文"}])
        self.assertEqual([b["caption"] for b in d["boards"]],["这是第二句"])
        self.assertEqual(d["styles"][0]["shots"][0]["name"],"001.png")
        self.assertEqual(len(d["covers"]),1)
        self.assertFalse(d["videos"])
        (p/"renders/master_final.mp4").touch()
        self.assertEqual(artifacts.films(p)[0][0].name,"master_final.mp4")
        self.assertEqual(studio.video_status(p),"已出片")
        (self.root/"_素材/raw/materials").mkdir(parents=True)
        (self.root/"系列/01_一期/materials").mkdir(parents=True)
        works=studio.scan({"video_roots":[dict(path=self.root,layout="episodes")]})
        self.assertEqual({x["status"] for x in works},{"已归档","已出片"})

    def test_codex_review_is_opt_in_and_ephemeral(self):
        example = SCRIPTS.parent/"templates/timing.example.json"
        self.assertIn("未调 API",self.vk("viewer","script",example,"--codex","--dry-run"))
        image=self.root/"frame.png"
        image.touch()
        def run(cmd,**kw):
            self.assertEqual(cmd[cmd.index("-m")+1],"gpt-6.3-astra")
            self.assertEqual(cmd[cmd.index("--sandbox")+1],"read-only")
            self.assertIn("--ephemeral",cmd)
            self.assertIn("测试稿",kw["input"])
            self.assertEqual(Path(cmd[cmd.index("--image")+1]).parent,Path(kw["cwd"]))
            Path(cmd[cmd.index("--output-last-message")+1]).write_text("回执", encoding="utf-8")
            return subprocess.CompletedProcess(cmd,0)
        with mock.patch("codex_viewer.shutil.which",return_value="codex"), mock.patch("codex_viewer.subprocess.run",side_effect=run):
            self.assertEqual(codex_viewer.review("测试","测试稿",[image]),"回执")

    def test_empty_projects_and_numbered_feedback(self):
        self.vk("new","newwork","--dir",self.root,"--local","--no-outro")
        folder=self.root/"newwork"
        self.vk("pages","workbench",folder)
        self.assertTrue((folder/"workbench.html").is_file())
        key=serve.enqueue(folder,{"vk":"studio-feedback"})["id"]
        self.vk("inbox",folder,"--id",key)
        self.vk("inbox",folder,"--reply","确认")
        self.assertEqual(serve.receipt(folder,key)["text"],"确认")


if __name__ == "__main__":
    unittest.main()
