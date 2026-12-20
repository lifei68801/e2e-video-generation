"""vk 各脚本共用的小工具：外部命令、探测、项目发现、系列配置、报告输出。只依赖标准库 + numpy。"""
from __future__ import annotations

from contextlib import contextmanager
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np

SKILL = Path(__file__).resolve().parent.parent          # skills/e2e-video-generation
SCRIPTS = SKILL / "scripts"
TEMPLATES = SKILL / "templates"
STYLES = SKILL / "styles"
REPO = SKILL.parent.parent


VOICE_PROFILE = SKILL / "voice-profile.json"


def load_voice_profile() -> dict:
    """读取 skill 级固定配音配置。文件不存在时返回空字典，保持旧的 edge 默认。"""
    if not VOICE_PROFILE.exists():
        return {}
    try:
        data = json.loads(VOICE_PROFILE.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as exc:
        sys.exit(f"读不了 {VOICE_PROFILE}：{exc}")
    if not isinstance(data, dict):
        sys.exit(f"{VOICE_PROFILE} 必须是 JSON 对象")
    return data


def update_voice_profile(changes) -> dict:
    """更新本机 voice-profile.json；保留 prompt、语速等其余字段。"""
    data = load_voice_profile()
    data.update(changes)
    VOICE_PROFILE.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return data

# Windows 控制台默认编码可能是 cp1252/cp936，统一按 UTF-8 输出，避免中文/符号报错
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            pass

# 项目里 series.json 的默认值；vk new 会把它写成项目里的 series.json，改那份即可
DEFAULT_SERIES = {
    "name": "Your Series",                 # 系列名（片尾卡左上小字）
    "episode": "01",
    "handle": "@your_handle",              # 署名（片尾卡）
    "tagline": "your tagline here",        # 片尾卡署名下一行
    "signature": "我是 your_handle，欢迎关注。",   # 片尾签名句：配音念它，字幕显示它
    "avatar": "",                          # 头像图片相对路径（如 assets/figures/avatar.png）；空 = 用首字母圆
    "host": {},                            # 头像主持人：{"img": "assets/host.png", "keys": [...]}；空 = 不出现，见 references/09-真人出镜.md 第 7 节
    "outro": True,                         # 是否自动补片尾关注卡幕
    "canvas": [1080, 1440],                # 画幅（宽, 高）
    "fps": 30,
    "scene_overlap": 0.0,                  # 幕间交叠秒数（0 = 硬切，0.3–0.5 更顺）；只延长非末幕的挂载时长，不改总长
    "duration_range": [90, 600],           # 成片时长允许区间（秒），06 A32；短 demo 自己改小
    "voice": load_voice_profile(),          # 配音：先取 skill 根目录 voice-profile.json；项目 series.json 的 voice 非空时整体覆盖；都没有才沿用 EVG_DEFAULT_ENGINE，未设置则 edge。engine/voice_id/model/instructions/speed/continuous/similarity_boost，以及 target_rate / comma_pause / sent_pause / scene_pause，见 voice.py
    "voice_qa": {},                        # 配音合格线：rate / cv / small_per_min / end_pause / comma_pause，见 voice_qa.py；空 = 默认；vk voice-qa ref 可从参考主播生成
    "safe_area": None,                     # [x0, y0, x1, y1]（像素，按 canvas）；空 = 按画幅给默认值
    "content_crop": [0.04, 0.17, 0.96, 0.75],   # 运动/空屏检查看的内容区（占画面的比例 x0,y0,x1,y1），排除顶栏和字幕带
    "intro_phrases": ["大家好", "欢迎来到", "欢迎收看", "我是", "今天来讲"],   # 前 15 秒不许出现（06 A03）
    "lock_pack": True,                     # 字幕条/片尾卡/配色变量被改动就在 gate 里报 ✗
    "bgm": "",                             # 配乐文件路径（相对项目或绝对）；空 = 出片时不配乐
    "lufs": -16,                           # 出片响度目标（06 A38：约 -16 ±1）
    "follow_text": "＋ 关注",              # 片尾卡按钮文字（点击前 / 后）
    "followed_text": "✓ 已关注",
    "outro_cue": "关注",                   # 签名句里念到这个词时，光标点下按钮
    "font_file": "",                       # 可选：中文字体文件（.otf/.ttf），tools/subset-fonts.mjs 子集化后随项目走
}


class Report:
    """✓ / △ / ✗ 三档。✗ 影响退出码，△ 只提醒。"""

    def __init__(self):
        self.items: list[tuple[str, str, str]] = []

    def ok(self, code, msg): self.items.append(("✓", code, msg))
    def warn(self, code, msg): self.items.append(("△", code, msg))
    def fail(self, code, msg): self.items.append(("✗", code, msg))

    def extend(self, other: "Report"): self.items.extend(other.items)

    @property
    def bad(self): return sum(1 for s, _, _ in self.items if s == "✗")

    def show(self, only_problems=False):
        for s, c, m in self.items:
            if only_problems and s == "✓":
                continue
            print(f"{s} {c} {m}".rstrip())
        n = {k: sum(1 for s, _, _ in self.items if s == k) for k in "✓△✗"}
        print(f"—— 通过 {n['✓']} · 提醒 {n['△']} · 不通过 {n['✗']}")

    def as_json(self):
        return [{"status": {"✓": "pass", "△": "warn", "✗": "fail"}[s], "id": c, "msg": m} for s, c, m in self.items]


def run(cmd, **kw):
    """跑外部命令，返回 CompletedProcess（文本模式）。"""
    kw.setdefault("capture_output", True)
    kw.setdefault("text", True)
    kw.setdefault("encoding", "utf-8")
    kw.setdefault("errors", "replace")
    return subprocess.run([str(c) for c in cmd], **kw)


def need(tool):
    p = shutil.which(tool)
    if not p:
        sys.exit(f"找不到 {tool}：先跑 vk doctor 看缺什么")
    return p


def probe(video) -> dict:
    """ffprobe 读成片：宽高、帧率、时长、音视频流有没有、编码。读不出返回 {'error': ...}。"""
    r = run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", video])
    if r.returncode != 0:
        return {"error": (r.stderr or "ffprobe 失败").strip()[:300]}
    j = json.loads(r.stdout)
    v = next((s for s in j["streams"] if s["codec_type"] == "video"), None)
    a = next((s for s in j["streams"] if s["codec_type"] == "audio"), None)
    out = {"has_video": bool(v), "has_audio": bool(a), "duration": float(j["format"].get("duration", 0) or 0)}
    if v:
        n, d = (v.get("avg_frame_rate") or "0/1").split("/")
        out.update(w=int(v["width"]), h=int(v["height"]), fps=float(n) / float(d or 1) if float(d or 1) else 0.0,
                   vcodec=v.get("codec_name"), pix_fmt=v.get("pix_fmt"), nb_frames=int(v.get("nb_frames") or 0))
    if a:
        out.update(acodec=a.get("codec_name"), sr=int(a.get("sample_rate") or 0), ch=a.get("channels"))
    return out


def decode_ok(video) -> str | None:
    """完整解码一遍，返回第一条错误；没有错误返回 None。"""
    r = run(["ffmpeg", "-v", "error", "-i", video, "-f", "null", "-"])
    err = (r.stderr or "").strip()
    return err[:300] if (r.returncode or err) else None


def read_audio(path, sr=16000, start=None, end=None) -> np.ndarray:
    """整条音轨读成单声道 float32；没有音轨返回空数组。"""
    cmd = ["ffmpeg", "-v", "error"]
    if start: cmd += ["-ss", str(start)]
    if end: cmd += ["-to", str(end)]
    cmd += ["-i", str(path), "-vn", "-ac", "1", "-ar", str(sr), "-f", "s16le", "-"]
    raw = subprocess.run(cmd, capture_output=True).stdout
    return np.frombuffer(raw, np.int16).astype(np.float32) / 32768 if raw else np.zeros(0, np.float32)


def gray_frames(video, w, h, fps, vf_pre="", t0=None, t1=None) -> np.ndarray:
    """按 fps 抽帧，缩成 w×h 灰度，返回 (N, h, w) float32。vf_pre 可放 crop=...。"""
    cmd = ["ffmpeg", "-v", "error"]
    if t0 is not None: cmd += ["-ss", str(t0)]
    if t1 is not None: cmd += ["-to", str(t1)]
    vf = (vf_pre + "," if vf_pre else "") + f"fps={fps},scale={w}:{h}:flags=area,format=gray"
    cmd += ["-i", str(video), "-an", "-vf", vf, "-f", "rawvideo", "-"]
    raw = subprocess.run(cmd, capture_output=True).stdout
    a = np.frombuffer(raw, np.uint8)
    n = len(a) // (w * h)
    return a[: n * w * h].reshape(n, h, w).astype(np.float32)


def find_project(start, need_index=True) -> Path | None:
    """从 start 往上找画面项目：有 materials/timing.json 和 index.html。"""
    p = Path(start).resolve()
    for d in [p, *p.parents]:
        if (d / "materials/timing.json").exists() and (not need_index or (d / "index.html").exists()):
            return d
    return None


def load_series(project) -> dict:
    cfg = dict(DEFAULT_SERIES)
    f = Path(project) / "series.json" if project else None
    if f and f.exists():
        data = json.loads(f.read_text(encoding="utf-8"))
        if not data.get("voice"):
            data.pop("voice", None)     # 空 voice = 继承 skill 的 voice-profile.json
        cfg.update(data)
    return cfg


def load_timing(project):
    f = Path(project) / "materials/timing.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else None


def load_env(path=None):
    """读 .env（KEY=VALUE，不覆盖已有环境变量）。找当前目录和仓库根的 .env。"""
    for f in ([Path(path)] if path else [Path.cwd() / ".env", REPO / ".env"]):
        if f.exists():
            for line in f.read_text(encoding="utf-8").splitlines():
                m = re.match(r"\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$", line)
                if m and not line.lstrip().startswith("#"):
                    os.environ.setdefault(m.group(1), m.group(2).strip("'\""))


def volc_key():
    """火山引擎豆包语音的 API Key；兼容 DSH 视频插件使用的 ARK_VOICE_API_KEY。"""
    for name in ("VOLCENGINE_API_KEY", "ARK_VOICE_API_KEY", "VOLC_TTS_API_KEY"):
        value = os.environ.get(name)
        if value:
            return value
    return None


def seed_audio_key():
    """火山方舟 Seed Audio 1.5 的 API Key（普通方舟 API Key）。

    也兼容 DSH 视频插件的 ARK_VIDEO_API_KEY。豆包语音控制台的
    VOLCENGINE_API_KEY / ARK_VOICE_API_KEY 不能代替普通方舟 Key。
    """
    for name in ("ARK_API_KEY", "ARK_VIDEO_API_KEY"):
        value = os.environ.get(name)
        if value:
            return value
    return None


def fmt_t(s):
    return f"{int(s // 60):02d}:{s % 60:04.1f}"


HF_VERSION = os.environ.get("EVG_HYPERFRAMES_VERSION", "0.10.49")      # 本仓库实测通过的版本；可用环境变量覆盖


def hf_cmd(project=None):
    """HyperFrames CLI 的启动命令。优先用项目 package.json 里钉的版本，其次环境变量，其次默认版本。"""
    ver = HF_VERSION
    if project and (Path(project) / "package.json").exists():
        m = re.search(r"hyperframes@([0-9][^\s\"']*)", (Path(project) / "package.json").read_text(encoding="utf-8"))
        if m and "EVG_HYPERFRAMES_VERSION" not in os.environ:
            ver = m.group(1)
    npx = shutil.which("npx") or "npx"
    return [npx, "--yes", f"hyperframes@{ver}"]


@contextmanager
def without_preview(project):
    """临时把根目录 preview.html 挪走；HyperFrames 会把它和 index.html 当成多个 root。"""
    proj = Path(project)
    preview = proj / "preview.html"
    hidden = proj / "preview.html.vk-hidden"
    if hidden.exists() and not preview.exists():
        hidden.replace(preview)             # 上次被中断：先把预览还回去
    if not preview.exists():
        yield
        return
    hidden.unlink(missing_ok=True)
    preview.replace(hidden)
    try:
        yield
    finally:
        if hidden.exists():
            hidden.replace(preview)


def require_local_gsap(project):
    """模板 index 若引用本地 GSAP，确认依赖已安装；缺了给出明确命令。"""
    proj = Path(project)
    index = proj / "index.html"
    if not index.is_file():
        return
    if "node_modules/gsap/dist/gsap.min.js" not in index.read_text(encoding="utf-8", errors="replace"):
        return
    gsap = proj / "node_modules/gsap/dist/gsap.min.js"
    if not gsap.is_file():
        sys.exit(f"缺少本地 GSAP：{gsap}\n先在项目目录运行 npm install（旧项目先执行 npm install --save-dev gsap@3.15.0），再继续。")
