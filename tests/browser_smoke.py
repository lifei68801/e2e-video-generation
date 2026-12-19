"""可选。需 Playwright Chromium。只用临时作品验证网页提交、刷新、回执和跨工序增量。"""
import json
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "studio"))
import studio


def check(page, url):
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.goto(url)
    page.click("#new")
    page.fill('input[name="title"]', "试片")
    page.fill('textarea[name="direction"]', "为什么会有回声")
    page.click("#confirmCreate")
    page.wait_for_selector(".step")
    assert page.locator(".tab").all_text_contents() == [
        "01收集素材", "02写文案", "03定风格", "04分镜", "05动效", "06封面", "07渲染"
    ]
    for key in ["mat", "sty", "sb", "mv", "cover", "pub", "doc"]:
        page.click(f'.tab[data-k="{key}"]')
        assert page.locator(".step strong").inner_text() in page.locator(".tab.on").inner_text()
    page.fill("#draftText", "试着拍一下手。")
    page.fill("#stageNote", "补上时间差")
    page.click("#send")
    page.wait_for_selector("#receipt:not([hidden])")
    folder = studio.ROOT / "试片"
    msg, = (folder / "pages/inbox").glob("*.json")
    obj = json.loads(msg.read_text("utf-8"))
    assert obj["target"] == "gpt-6.3-astra" and obj["notes"]["doc"] == "补上时间差"
    cmd = [sys.executable, str(studio.SCRIPTS / "vk"), "inbox", str(folder), "--id", msg.stem]
    subprocess.check_output(cmd)
    subprocess.check_output(cmd + ["--reply", "已经核对"])
    page.reload()
    page.wait_for_function("document.querySelector('#reply').textContent.includes('已经核对')")
    assert page.input_value("#draftText") == "试着拍一下手。"
    page.click('.tab[data-k="sty"]')
    page.fill("#stageNote", "用白底")
    page.click("#send")
    page.wait_for_function("document.querySelector('#reply').textContent.includes('已入箱')")
    second, = (folder / "pages/inbox").glob("*.json")
    change = json.loads(second.read_text("utf-8"))
    assert change["notes"] == {"sty": "用白底"} and "proposed_script" not in change
    assert not errors, errors


def main():
    with tempfile.TemporaryDirectory() as work:
        studio.ROOT = Path(work).resolve()
        with studio.ThreadingHTTPServer(("127.0.0.1", 0), studio.H) as server:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                with sync_playwright() as pw:
                    browser = pw.chromium.launch(headless=True)
                    try:
                        check(browser.new_page(), f"http://127.0.0.1:{server.server_port}")
                    finally:
                        browser.close()
            finally:
                server.shutdown()
    print("七步、草稿、收件箱、回执和增量提交通过")


if __name__ == "__main__":
    main()
