#!/usr/bin/env python3
"""真人出镜对口型：按「出镜计划」逐句生成口型视频，并把它们挂进画面。

    vk lipsync [项目目录] --init                      写一份出镜计划样板（materials/avatar-plan.json）
    vk lipsync [项目目录] --placeholder               不调 API，用没对口型的底片片段占位（草稿预览用，免费）
    vk lipsync [项目目录] --only hook --yes           只跑 id 为 hook 的那一处，先看效果
    vk lipsync [项目目录] --yes                       跑全部（收费；开跑前先打印估价）
    选项：--driver 底片.mp4   --no-place（只出片段和 avatar.json，不改 index.html）   --extra '{"sync_mode":"cut_off"}'

出镜计划 materials/avatar-plan.json（谁露脸、全屏还是圆窗）：
    {
      "driver": "assets/camera/me.mp4",          // 自己录的出镜底片；也可在 series.json 写 "avatar_driver"，或用 --driver
      "driver_start": 0,                          // 默认从底片第几秒开始截（每处可单独写 start）
      "pip": {"size": 280, "pos": "br"},          // 圆窗默认：直径、位置 tl|tr|bl|br
      "clips": [
        {"id": "hook",  "lines": ["hook_0"], "mode": "full"},
        {"id": "turn",  "scene": "how",       "mode": "pip", "pos": "br", "size": 300}
      ]
    }
  句子用 "<幕id>_<幕内第几句>"（和 assets/voice/ 里的文件名一致）；"scene" 表示该幕全部句子。
  每处的时间 = 这几句的起止（前留 0.1 秒、后留 0.2 秒），所以对口型要在 vk voice 重排 timing 之后跑。

做什么：
  1. 读 timing.json 和计划，算出每处的起止；拼出这几句的配音（按 timing 摆好句间空隙）；
  2. 从底片按每处时长截一段驱动片段（去声、限制尺寸）；
  3. 对口型：fal 端点 fal-ai/sync-lipsync/v3（sync-3），key 只读环境变量 FAL_KEY；
  4. 结果放 assets/avatar/<id>.mp4，写 assets/avatar/avatar.json（每处的文件、起止、样式），
     再把 <video> 写进 index.html 的 AVATAR 区块（全屏 / 圆窗的样式在 assets/evg-avatar.css）。

省钱：缓存键 = 去掉首尾静音的配音样本 + 驱动片段（底片内容、起点、时长），命中就不再计费，缓存在 .evg/lipsync_cache/。
      估价约 $0.13 / 秒（以 fal 官网当前报价为准），收费的处数和秒数先打印，要 --yes 才真的提交。
      提交后立刻记下请求号：中途断了再跑会接着取结果，不会重复提交。
PLACEHOLDER 的结果在 avatar.json 里标 "placeholder": true；它的嘴型对不上，不能当成片。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import safe_area  # noqa: E402
from common import TEMPLATES, find_project, load_env, load_series, probe, read_audio  # noqa: E402

ENDPOINT = "fal-ai/sync-lipsync/v3"
USD_PER_SEC = 0.13          # 粗估，以 fal 官网当前报价为准
PAD_BEFORE, PAD_AFTER = 0.1, 0.2
DRIVER_EXTRA = 0.3          # 驱动片段比音频略长，免得结尾被截
TRACK = 25                  # 出镜 <video> 的轨道号（片尾 30、字幕 31 之下）
BLOCK_RE = re.compile(r"[ \t]*<!-- AVATAR:BEGIN[^>]*-->\n[\s\S]*?[ \t]*<!-- AVATAR:END -->\n?")

PLAN_EXAMPLE = {
    "_说明": "每处 = 一个 id + 几句（lines: 幕id_第几句，或 scene: 整幕）+ 样式 full 全屏 / pip 图旁圆窗。只在必要的句子露脸，约占全片两成。",
    "driver": "assets/camera/driver.mp4",
    "driver_start": 0,
    "pip": {"size": 280, "pos": "br"},
    "clips": [{"id": "hook", "lines": ["hook_0"], "mode": "full"}],
}


def die(msg):
    sys.exit(f"vk lipsync：{msg}")


# ---------------------------------------------------------------- 计划与时间
def line_keys(timing):
    """每句的键 <幕id>_<幕内第几句>，和 assets/voice/ 里的文件名一致。"""
    cnt, out = {}, []
    for l in timing["lines"]:
        i = cnt[l["scene"]] = cnt.get(l["scene"], -1) + 1
        out.append((f"{l['scene']}_{i}", l))
    return out


def resolve_clips(plan, timing, defaults):
    keyed = dict(line_keys(timing))
    clips, seen = [], set()
    for c in plan.get("clips", []):
        cid = c.get("id")
        if not cid or not re.fullmatch(r"[A-Za-z0-9_-]+", cid):
            die(f"出镜计划里每处要有 id（字母数字 - _）：{c}")
        if cid in seen:
            die(f"id 重复：{cid}")
        seen.add(cid)
        if c.get("mode", "pip") not in ("full", "pip"):
            die(f"{cid}：mode 只能是 full 或 pip")
        keys = list(c.get("lines") or [])
        if c.get("scene"):
            keys += [k for k, l in line_keys(timing) if l["scene"] == c["scene"]]
        if not keys:
            die(f"{cid}：要写 lines 或 scene")
        for k in keys:
            if k not in keyed:
                die(f"{cid}：timing.json 里没有句子 {k}（键是 幕id_第几句，如 hook_0）")
        ls = [keyed[k] for k in keys]
        t0 = max(0.0, min(l["t"] for l in ls) - PAD_BEFORE)
        t1 = max(l["end"] for l in ls) + PAD_AFTER
        clips.append({"id": cid, "keys": keys, "mode": c.get("mode", "pip"), "t0": round(t0, 3), "t1": round(t1, 3),
                      "start": float(c.get("start", plan.get("driver_start", 0))),
                      "pos": c.get("pos", defaults.get("pos", "br")), "size": int(c.get("size", defaults.get("size", 280))),
                      "x": c.get("x"), "y": c.get("y"), "focus": c.get("focus", defaults.get("focus", "50% 30%"))})
    clips.sort(key=lambda c: c["t0"])
    for a, b in zip(clips, clips[1:]):
        if b["t0"] < a["t1"] - 1e-6:
            die(f"{a['id']} 和 {b['id']} 时间重叠（{a['t0']}–{a['t1']} / {b['t0']}–{b['t1']}）；一处露脸只用一段底片，拆开或合并")
    return clips


# ---------------------------------------------------------------- 底片与音频
def sha_file(p):
    h = hashlib.sha1()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def cut_driver(driver, c, out, placeholder):
    d = c["t1"] - c["t0"] + DRIVER_EXTRA
    dd = probe(driver).get("duration", 0)
    if c["start"] + d > dd + 1e-3:
        die(f"{c['id']}：底片只有 {dd:.1f} 秒，从 {c['start']} 秒起要 {d:.1f} 秒；换一段更长的底片，或这处写 start 取靠前的位置")
    scale = "scale=-2:480" if placeholder else "scale='min(1080,iw)':-2"
    r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", str(c["start"]), "-t", f"{d:.3f}", "-i", str(driver), "-an",
                        "-vf", scale + ",fps=30", "-c:v", "libx264", "-crf", "17", "-preset", "medium", "-pix_fmt", "yuv420p", str(out)],
                       capture_output=True, text=True)
    if r.returncode:
        die(f"截底片失败：{r.stderr[-300:]}")
    return d


def build_audio(proj, timing, c, out):
    keyed = dict(line_keys(timing))
    ins, flt = [], []
    for i, k in enumerate(c["keys"]):
        f = proj / f"assets/voice/{k}.mp3"
        if not f.exists():
            die(f"缺配音 {f}：先 vk voice")
        ins += ["-i", str(f)]
        ms = max(0, round((keyed[k]["t"] - c["t0"]) * 1000))
        flt.append(f"[{i}:a]aresample=44100,aformat=channel_layouts=mono,adelay={ms}|{ms}[a{i}]")
    n = len(c["keys"])
    mix = "".join(f"[a{i}]" for i in range(n)) + f"amix=inputs={n}:normalize=0:duration=longest[o]"
    r = subprocess.run(["ffmpeg", "-v", "error", "-y", *ins, "-filter_complex", ";".join(flt) + ";" + mix, "-map", "[o]",
                        "-t", f"{c['t1'] - c['t0']:.3f}", "-ar", "44100", "-ac", "1", str(out)], capture_output=True, text=True)
    if r.returncode:
        die(f"拼配音失败：{r.stderr[-300:]}")


def speech_bytes(wav):
    """去掉首尾静音后的配音样本（16 kHz 单声道）。时间整体平移一两个采样不该换来一次计费。"""
    import numpy as np
    a = (read_audio(wav, 16000) * 32768).astype("int16")
    a = a.astype(np.int16)
    nz = (abs(a) > 30).nonzero()[0]
    return a[nz[0]: nz[-1] + 1].tobytes() if len(nz) else a.tobytes()


# ---------------------------------------------------------------- fal
def _http(req, timeout=300):
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def fal_upload(path, key):
    ctype = "video/mp4" if str(path).endswith(".mp4") else "audio/wav"
    init = json.loads(_http(urllib.request.Request(
        "https://rest.alpha.fal.ai/storage/upload/initiate?storage_type=fal-cdn-v3",
        data=json.dumps({"content_type": ctype, "file_name": Path(path).name}).encode(),
        headers={"Authorization": f"Key {key}", "Content-Type": "application/json"})))
    _http(urllib.request.Request(init["upload_url"], data=Path(path).read_bytes(), method="PUT", headers={"Content-Type": ctype}))
    return init["file_url"]


def fal_lipsync(driver_mp4, audio_wav, key, extra, reqfile, tag):
    """提交（只提交一次，请求号落盘）→ 轮询 → 返回结果视频 URL。"""
    H = {"Authorization": f"Key {key}", "Content-Type": "application/json"}
    if reqfile.exists():
        sub = json.loads(reqfile.read_text(encoding="utf-8"))
        print(f"  {tag}：接着取上次提交的结果（不重复计费）")
    else:
        payload = {"video_url": fal_upload(driver_mp4, key), "audio_url": fal_upload(audio_wav, key), **extra}
        sub = json.loads(_http(urllib.request.Request(f"https://queue.fal.run/{ENDPOINT}", data=json.dumps(payload).encode(), headers=H)))
    reqfile.write_text(json.dumps(sub), encoding="utf-8")
    status_url = sub.get("status_url") or f"https://queue.fal.run/{ENDPOINT}/requests/{sub['request_id']}/status"
    resp_url = sub.get("response_url") or f"https://queue.fal.run/{ENDPOINT}/requests/{sub['request_id']}"
    t0 = time.time()
    while True:
        st = json.loads(_http(urllib.request.Request(status_url, headers=H)))
        if st.get("status") == "COMPLETED":
            break
        if st.get("status") in ("FAILED", "ERROR") or time.time() - t0 > 3600:
            reqfile.unlink(missing_ok=True)
            die(f"{tag}：fal 返回 {st}")
        time.sleep(8)
    out = json.loads(_http(urllib.request.Request(resp_url, headers=H)))
    url = (out.get("video") or {}).get("url")
    if not url:
        reqfile.unlink(missing_ok=True)
        die(f"{tag}：结果里没有 video.url：{str(out)[:300]}")
    return url


def download(url, dest):
    req = urllib.request.Request(url, headers={"User-Agent": "vk-lipsync"})
    dest.write_bytes(_http(req, 900))


# ---------------------------------------------------------------- 画面：把 <video> 写进 index.html
def place(proj, clips, canvas, crop, safe):
    W, H = canvas
    x0, y0, x1, y1 = crop
    sx0, _, sx1, _ = safe_area.area(W, H, safe)
    lines = []
    for i, c in enumerate(clips):
        rel = f"assets/avatar/{c['id']}.mp4"
        common = (f'id="av-{c["id"]}" class="clip evg-avatar evg-avatar-{c["mode"]}" src="{rel}" '
                  f'data-start="{c["t0"]:g}" data-duration="{c["t1"] - c["t0"]:.3f}" data-track-index="{TRACK}" muted playsinline')
        if c["mode"] == "full":
            lines.append(f'      <video {common} style="z-index:20;object-position:{c["focus"]}"></video>')
            continue
        s = c["size"]
        cx = {"l": sx0 + 8, "r": sx1 - s - 8}[c["pos"][1]] if c["x"] is None else c["x"]
        cy = (round(y0 * H) if c["pos"][0] == "t" else round(y1 * H) - s) if c["y"] is None else c["y"]
        lines.append(f'      <video {common} style="z-index:21;width:{s}px;height:{s}px;left:{cx}px;top:{cy}px;object-position:{c["focus"]}"></video>')
    block = "      <!-- AVATAR:BEGIN (generated by vk lipsync：全屏 / 圆窗出镜；样式在 assets/evg-avatar.css) -->\n" + "\n".join(lines) + ("\n" if lines else "") + "      <!-- AVATAR:END -->\n"
    idx = proj / "index.html"
    html = idx.read_text(encoding="utf-8")
    if BLOCK_RE.search(html):
        html = BLOCK_RE.sub(lambda m: block, html, count=1)
    elif "<!-- VOICE:END -->" in html:
        html = html.replace("<!-- VOICE:END -->\n", "<!-- VOICE:END -->\n" + block, 1)
    else:
        die("index.html 里找不到 VOICE:END 标记，没法自动挂出镜；把 avatar.json 里的片段按 templates/avatar.example.html 手工挂上")
    if "evg-avatar.css" not in html:
        html = html.replace('<link rel="stylesheet" href="assets/fonts.css" />', '<link rel="stylesheet" href="assets/fonts.css" />\n    <link rel="stylesheet" href="assets/evg-avatar.css" />', 1)
    idx.write_text(html, encoding="utf-8")
    css = proj / "assets/evg-avatar.css"
    if not css.exists():
        shutil.copy(TEMPLATES / "series/default/assets/evg-avatar.css", css)


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("project", nargs="?", default=".")
    ap.add_argument("--init", action="store_true", help="写一份出镜计划样板")
    ap.add_argument("--driver", help="出镜底片（你自己录的视频）；默认取计划里的 driver 或 series.json 的 avatar_driver")
    ap.add_argument("--only", help="只跑这些处（逗号分隔的 id），先看效果")
    ap.add_argument("--placeholder", action="store_true", help="不调 API，用没对口型的底片片段占位（草稿预览）")
    ap.add_argument("--yes", action="store_true", help="确认收费")
    ap.add_argument("--no-place", action="store_true", help="不改 index.html")
    ap.add_argument("--extra", default="{}", help="额外的请求参数（JSON），如 '{\"sync_mode\":\"cut_off\"}'；参数名以 fal 官网为准")
    a = ap.parse_args()
    load_env()
    proj = find_project(a.project)
    if not proj:
        die(f"{a.project} 里找不到画面项目（要有 materials/timing.json 和 index.html）")
    planf = proj / "materials/avatar-plan.json"
    if a.init:
        if planf.exists():
            die(f"{planf} 已存在")
        planf.write_text(json.dumps(PLAN_EXAMPLE, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"-> {planf}\n改好 driver 和 clips 后：vk lipsync {proj} --placeholder（草稿）/ --only <id> --yes（先跑一处）")
        return
    if not planf.exists():
        die(f"没有出镜计划：先 vk lipsync {proj} --init")
    plan = json.loads(planf.read_text(encoding="utf-8"))
    cfg = load_series(proj)
    timing = json.loads((proj / "materials/timing.json").read_text(encoding="utf-8"))
    clips = resolve_clips(plan, timing, plan.get("pip", {}))
    if not clips:
        die("计划里没有 clips")
    dv = a.driver or plan.get("driver") or cfg.get("avatar_driver")
    if not dv:
        die("没有底片：用 --driver，或在计划里写 driver，或 series.json 写 avatar_driver")
    driver = Path(dv) if Path(dv).is_absolute() else (Path(dv) if Path(dv).exists() and a.driver else proj / dv)
    if not driver.exists():
        die(f"找不到底片 {driver}")
    try:
        extra = json.loads(a.extra)
    except ValueError:
        die("--extra 要是 JSON")
    only = set(a.only.split(",")) if a.only else None
    if only and only - {c["id"] for c in clips}:
        die(f"--only 里有计划里没有的 id：{sorted(only - {c['id'] for c in clips})}")
    todo = [c for c in clips if only is None or c["id"] in only]

    work, cache, outd = proj / ".evg/lipsync_work", proj / ".evg/lipsync_cache", proj / "assets/avatar"
    for d in (work, cache, outd):
        d.mkdir(parents=True, exist_ok=True)
    dsha = None if a.placeholder else sha_file(driver)

    # 先算缓存键，报价
    jobs, total_sec = [], 0.0
    for c in todo:
        drv, wav = work / f"{c['id']}_driver.mp4", work / f"{c['id']}.wav"
        c["_dur"] = cut_driver(driver, c, drv, a.placeholder)
        if a.placeholder:
            continue
        build_audio(proj, timing, c, wav)
        c["_key"] = hashlib.sha1(speech_bytes(wav) + f"|{dsha}|{c['start']}|{c['_dur']:.2f}|{ENDPOINT}|{json.dumps(extra, sort_keys=True)}".encode()).hexdigest()[:16]
        c["_cache"] = cache / f"{c['id']}_{c['_key']}.mp4"
        if not c["_cache"].exists():
            jobs.append(c)
            total_sec += c["_dur"]
    if not a.placeholder:
        hit = len(todo) - len(jobs)
        print(f"{len(todo)} 处出镜，缓存命中 {hit} 处，需要新对口型 {len(jobs)} 处（共约 {total_sec:.1f} 秒）")
        if jobs:
            print(f"估价 ≈ ${total_sec * USD_PER_SEC:.2f}（${USD_PER_SEC}/秒 × 驱动片段秒数，粗估，以官网报价为准；{ENDPOINT}）")
            if not a.yes:
                sys.exit("收费：确认后加 --yes 再跑（建议先 --only <id> 跑一处看效果）")
            key = os.environ.get("FAL_KEY")
            if not key:
                die("要环境变量 FAL_KEY（见 .env.example）")
            for c in jobs:
                url = fal_lipsync(work / f"{c['id']}_driver.mp4", work / f"{c['id']}.wav", key, extra, cache / f"{c['id']}_{c['_key']}.req.json", c["id"])
                download(url, c["_cache"])
                (cache / f"{c['id']}_{c['_key']}.req.json").unlink(missing_ok=True)
                print(f"  ✓ {c['id']}")

    # 写出片段和 avatar.json（--only 时保留上次别处的记录）
    avf = outd / "avatar.json"
    old = json.loads(avf.read_text(encoding="utf-8")) if avf.exists() else {"clips": {}}
    for c in todo:
        src = work / f"{c['id']}_driver.mp4" if a.placeholder else c["_cache"]
        shutil.copy(src, outd / f"{c['id']}.mp4")
    rec = {c["id"]: {"src": f"assets/avatar/{c['id']}.mp4", "t0": c["t0"], "t1": c["t1"], "mode": c["mode"], "lines": c["keys"],
                     "placeholder": bool(a.placeholder) if c in todo else old["clips"].get(c["id"], {}).get("placeholder", True)}
           for c in clips if c in todo or (outd / f"{c['id']}.mp4").exists()}
    avf.write_text(json.dumps({"clips": rec}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    placed = [c for c in clips if c["id"] in rec]
    if not a.no_place:
        place(proj, placed, cfg["canvas"], cfg["content_crop"], cfg["safe_area"])
    ph = [k for k, v in rec.items() if v["placeholder"]]
    print(f"-> {avf}（{len(rec)} 处出镜" + ("，已挂进 index.html" if not a.no_place else "") + "）")
    if ph:
        print(f"△ {', '.join(ph)} 是占位片段（没对口型），只供草稿预览；出片前去掉 --placeholder 重跑")
    print("下一步：vk render（出镜在 preview.html 里不显示，以渲染为准），截几帧确认不压字、不压主图")


if __name__ == "__main__":
    main()
