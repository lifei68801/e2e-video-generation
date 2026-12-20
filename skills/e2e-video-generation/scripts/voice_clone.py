#!/usr/bin/env python3
"""声音复刻：检查录音、注册音色、查询状态、取回 demo。

    vk voice-clone <录音> --yes [--set-project] [--set-default]
    vk voice-clone --status <speaker_id> [--official]

注册会调用火山豆包语音 3.0 的 voice_clone，可能产生音色训练/音色服务费用；
请先确认账号资源，再加 --yes。密钥只从环境变量 / .env 读取。
"""
from __future__ import annotations

import argparse
import base64
import json
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import voice  # noqa: E402
from common import REPO, VOICE_PROFILE, find_project, load_env, update_voice_profile, volc_key  # noqa: E402
from voices import update_env_file, write_project_voice  # noqa: E402

BASE = "https://voice.cn-beijing.volces.com/api/v3"
CLONE_URL = BASE + "/tts/voice_clone"
STATUS_URL = BASE + "/tts/get_voice"
STATUS_NAMES = {0: "未提交", 1: "训练中", 2: "成功", 3: "失败", 4: "已激活"}
DEFAULT_DEMO_TEXT = "这是一段音色试听，用来确认复刻后的声音效果。"
MIN_SECONDS = 10.0
MAX_SECONDS = 60.0
MAX_BYTES = 10 * 1024 * 1024


def _stdout_utf8():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def _safe_name(value):
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", str(value))[:80] or "voice"


def valid_speaker_id(value):
    """官方约束：8–256 位，字母开头，只含字母数字下划线连字符，字母数字结尾。"""
    return bool(re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{6,254}[A-Za-z0-9]", value or ""))


def new_speaker_id():
    return "evgclone" + uuid.uuid4().hex[:6]


def _http_error(exc):
    try:
        detail = exc.read().decode("utf-8", "replace")[:1000]
    except Exception:
        detail = ""
    return f"HTTP {exc.code}: {detail or exc.reason}"


def _request(url, body, key, *, timeout=600):
    headers = {
        "X-Api-Key": key,
        "X-Api-Request-Id": str(uuid.uuid4()),
        "Content-Type": "application/json",
    }
    req = urllib.request.Request(url, data=json.dumps(body, ensure_ascii=False).encode("utf-8"), headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"Volcengine 请求失败：{_http_error(exc)}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Volcengine 网络错误：{exc.reason}") from exc
    try:
        return json.loads(raw.decode("utf-8"))
    except ValueError as exc:
        raise RuntimeError(f"Volcengine 返回不是 JSON：{raw[:300]!r}") from exc


def status_payload(speaker, official=False):
    if official:
        return {"speaker_id": speaker}
    return {"speaker_id": "custom_speaker_id", "custom_speaker_id": speaker}


def clone_payload(custom, audio_bytes, demo_text, *, language=0, prompt_text="",
                  prosody_boost=False, enable_audio_denoise=False,
                  disable_volume_normalization=False):
    extra = {"demo_text": demo_text}
    if prompt_text:
        extra["prompt_text"] = prompt_text
    if prosody_boost:
        extra["prosody_boost"] = True
    if enable_audio_denoise:
        extra["enable_audio_denoise"] = True
    if disable_volume_normalization:
        extra["disable_volume_normalization"] = True
    return {
        "speaker_id": "custom_speaker_id",
        "custom_speaker_id": custom,
        "audio": {"data": base64.b64encode(audio_bytes).decode("ascii"), "format": "wav"},
        "language": language,
        "extra_params": extra,
    }


def prepare_audio(path):
    """校验并转成接口偏好的 24kHz 单声道 PCM WAV；返回 (临时 wav, 秒数)。"""
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(f"找不到录音：{p}")
    if not shutil.which("ffprobe") or not shutil.which("ffmpeg"):
        raise RuntimeError("需要 ffprobe 和 ffmpeg 来检查/转换录音")
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(p)],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if r.returncode:
        raise RuntimeError(f"ffprobe 读不了录音：{r.stderr.strip()[:300]}")
    try:
        seconds = float(r.stdout.strip())
    except ValueError as exc:
        raise RuntimeError(f"无法识别录音时长：{r.stdout.strip()[:100]}") from exc
    if seconds < MIN_SECONDS or seconds > MAX_SECONDS:
        raise RuntimeError(
            f"录音时长 {seconds:.2f} 秒，不在 {MIN_SECONDS:.0f}–{MAX_SECONDS:.0f} 秒要求内"
        )
    td = Path(tempfile.mkdtemp(prefix="evg_clone_"))
    wav = td / "sample.wav"
    try:
        r = subprocess.run(
            ["ffmpeg", "-v", "error", "-y", "-i", str(p), "-ac", "1", "-ar", "24000", "-c:a", "pcm_s16le", str(wav)],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        if r.returncode:
            raise RuntimeError(f"录音转 WAV 失败：{r.stderr.strip()[:300]}")
        size = wav.stat().st_size
        if size > MAX_BYTES:
            raise RuntimeError(f"转换后的 WAV 有 {size / 1024 / 1024:.1f} MB，超过 10 MB 要求")
    except Exception:
        shutil.rmtree(td, ignore_errors=True)
        raise
    return wav, seconds


def demo_url(data):
    if data.get("demo_audio"):
        return data["demo_audio"]
    for item in data.get("speaker_status") or []:
        if item.get("demo_audio"):
            return item["demo_audio"]
    return ""


def speaker_status(data):
    raw = data.get("status")
    if raw is not None:
        try:
            return int(raw)
        except (TypeError, ValueError):
            pass
    for item in data.get("speaker_status") or []:
        try:
            return int(item.get("status"))
        except (TypeError, ValueError):
            continue
    return None


def save_result(data, outdir, speaker):
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    result_path = outdir / f"clone_result_{_safe_name(speaker)}.json"
    result_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    demo_path = outdir / f"clone_demo_{_safe_name(speaker)}.mp3"
    url = demo_url(data)
    downloaded = False
    if url:
        try:
            with urllib.request.urlopen(url, timeout=120) as r:
                demo_path.write_bytes(r.read())
            downloaded = True
        except Exception as exc:  # noqa: BLE001
            print(f"demo 下载失败：{exc}", file=sys.stderr)
    return result_path, (demo_path if downloaded else None), url


def print_status(data, prefix="复刻"):
    status = speaker_status(data)
    name = STATUS_NAMES.get(status, "未知")
    print(f"{prefix}状态：{status if status is not None else '?'}（{name}）")
    if data.get("speaker_id"):
        print(f"speaker_id：{data['speaker_id']}")
    if data.get("available_training_times") is not None:
        print(f"剩余训练次数：{data['available_training_times']}")
    if data.get("icl_speaker_id"):
        print(f"icl_speaker_id：{data['icl_speaker_id']}")
    if data.get("_log_id"):
        print(f"log_id：{data['_log_id']}")


def apply_result(data, args, project, requested_id, *, ready_only=True):
    status = speaker_status(data)
    ready = status in (2, 4)
    if ready_only and not ready:
        if args.set_project or args.set_default:
            sys.exit(f"音色状态为 {status}，还没到可合成状态；稍后用 --status {requested_id} 再试")
        return
    speaker = data.get("speaker_id") or requested_id
    if args.set_project:
        if not project:
            sys.exit("--set-project 需要画面项目目录")
        write_project_voice(project, "volcengine", speaker, voice.VOLC_DEFAULT_MODEL)
        print(f"已写入项目音色：{Path(project) / 'series.json'}")
    if args.set_default:
        changes = {
            "engine": "volcengine",
            "voice_id": speaker,
            "model": voice.VOLC_DEFAULT_MODEL,
        }
        update_env_file(REPO / ".env", {
            "EVG_DEFAULT_ENGINE": changes["engine"],
            "EVG_VOLC_VOICE": changes["voice_id"],
            "EVG_VOLC_MODEL": changes["model"],
        })
        update_voice_profile(changes)
        print(f"已写入本机默认：{REPO / '.env'}、{VOICE_PROFILE}")


def cmd_register(args, key, project):
    custom = args.speaker_id or new_speaker_id()
    custom = custom.strip()
    if not valid_speaker_id(custom):
        sys.exit(
            "speaker_id 不合规：需 8–256 位，字母开头，只含字母数字下划线连字符，字母或数字结尾；"
            "不能占用官方预置音色的前缀/后缀"
        )
    if not (4 <= len(args.demo_text) <= 300):
        sys.exit("--demo-text 必须 4–300 字")
    wav, seconds = prepare_audio(args.audio)
    try:
        payload = clone_payload(
            custom, wav.read_bytes(), args.demo_text, language=args.language,
            prompt_text=args.prompt_text, prosody_boost=args.prosody_boost,
            enable_audio_denoise=args.denoise, disable_volume_normalization=args.no_normalize,
        )
        print(f"录音检查通过：{seconds:.1f} 秒，提交给 voice_clone（speaker_id={custom}）")
        data = _request(CLONE_URL, payload, key)
        print_status(data, "复刻")
        speaker = data.get("speaker_id") or custom
        outdir = Path(args.out) if args.out else ((Path(project) / "materials" / "voice_clone") if project else (Path.cwd() / "voice_clone"))
        result_path, demo_path, url = save_result(data, outdir, speaker)
        print(f"结果已保存：{result_path}")
        if demo_path:
            print(f"试听 demo：{demo_path}")
        elif url:
            print("demo 未下载成功；URL（约 1 小时内有效）：")
            print(url)
        if speaker_status(data) not in (2, 4):
            print(f"音色尚未就绪；稍后运行：vk voice-clone --status {speaker}")
        apply_result(data, args, project, custom)
    finally:
        shutil.rmtree(wav.parent, ignore_errors=True)


def cmd_status(args, key, project):
    payload = status_payload(args.status, args.official)
    data = _request(STATUS_URL, payload, key)
    print_status(data, "复刻")
    outdir = Path(args.out) if args.out else ((Path(project) / "materials" / "voice_clone") if project else (Path.cwd() / "voice_clone"))
    result_path, demo_path, url = save_result(data, outdir, data.get("speaker_id") or args.status)
    print(f"结果已保存：{result_path}")
    if demo_path:
        print(f"试听 demo：{demo_path}")
    elif url:
        print("demo 未下载成功；URL（约 1 小时内有效）：")
        print(url)
    apply_result(data, args, project, args.status)


def main():
    _stdout_utf8()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("audio", nargs="?", help="录音文件：10–60 秒，≤10MB，mp3/m4a/wav/ogg/aac/pcm")
    ap.add_argument("--status", metavar="ID", help="查询已有音色状态（默认按自定义音色查询）")
    ap.add_argument("--official", action="store_true", help="配合 --status：查询官方预置音色")
    ap.add_argument("--project", help="画面项目目录（写项目/查找默认样式用）")
    ap.add_argument("--speaker-id", help="新音色 ID（默认自动生成；字母开头，8–256 位）")
    ap.add_argument("--demo-text", default=DEFAULT_DEMO_TEXT, help="复刻试听文本（4–300 字）")
    ap.add_argument("--prompt-text", default="", help="可选：复刻时的参考 prompt")
    ap.add_argument("--language", type=int, default=0, help="语种，默认 0")
    ap.add_argument("--denoise", action="store_true", help="启用录音降噪")
    ap.add_argument("--no-normalize", action="store_true", help="关闭音量归一化")
    ap.add_argument("--prosody-boost", action="store_true", help="启用韵律增强")
    ap.add_argument("--set-project", action="store_true", help="把完成的音色写入项目 series.json")
    ap.add_argument("--set-default", action="store_true", help="把完成的音色写成本机 skill 默认")
    ap.add_argument("--out", help="结果 JSON/demo 输出目录")
    ap.add_argument("--yes", action="store_true", help="确认复刻会产生的音色服务/训练费用")
    a = ap.parse_args()
    if not a.audio and not a.status:
        ap.error("给一个录音文件，或用 --status 查询已有音色")
    if a.audio and a.status:
        ap.error("录音注册和 --status 只能选一个")
    if a.audio and not a.yes:
        sys.exit("声音复刻可能产生音色训练/音色服务费用；确认后加 --yes 再跑")

    project = find_project(a.project or ".")
    # 允许在项目外克隆音色；只有 --set-project 才需要项目
    if a.set_project:
        if not project:
            sys.exit("--set-project 需要画面项目目录（带 materials/timing.json 和 index.html）")
        if not (Path(project) / "series.json").is_file():
            sys.exit(f"--set-project 需要 {Path(project) / 'series.json'}，请先 vk new 或补上 series.json")
    if project:
        load_env(project / ".env")
    load_env()
    key = volc_key()
    if not key:
        sys.exit("缺少火山豆包语音 key：在项目 .env 或环境变量里放 VOLCENGINE_API_KEY")
    try:
        if a.status:
            cmd_status(a, key, project)
        else:
            cmd_register(a, key, project)
    except Exception as exc:  # noqa: BLE001
        sys.exit(f"voice-clone 失败：{exc}")


if __name__ == "__main__":
    main()
