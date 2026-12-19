#!/usr/bin/env python3
"""音色目录、试听与项目默认声线。

    vk voices [项目]                      列出预置候选和当前项目声线
    vk voices . --engine volcengine --voice <ID> --audition --yes
    vk voices . --engine volcengine --voice <ID> --set

列出候选本身不花钱；试听收费引擎要加 --yes（先打印估算）。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import terms  # noqa: E402
import voice  # noqa: E402
from common import DEFAULT_SERIES, find_project, load_env, load_series, load_timing  # noqa: E402


PRESETS = [
    {"engine": "edge", "voice_id": "zh-CN-YunxiNeural", "label": "云希·男声", "model": "", "note": "免费默认，要联网"},
    {"engine": "edge", "voice_id": "zh-CN-YunjianNeural", "label": "云健·男声", "model": "", "note": "免费，要联网"},
    {"engine": "edge", "voice_id": "zh-CN-YunyangNeural", "label": "云扬·男声", "model": "", "note": "免费，要联网"},
    {"engine": "edge", "voice_id": "zh-CN-XiaoxiaoNeural", "label": "晓晓·女声", "model": "", "note": "免费，要联网"},
    {"engine": "deepseek", "voice_id": "stella", "label": "星野·女声", "model": "", "note": "收费，按字计费"},
    {"engine": "deepseek", "voice_id": "tide", "label": "潮汐·男声", "model": "", "note": "收费，按字计费"},
    {"engine": "minimax", "voice_id": "Wise_Woman", "label": "Wise Woman", "model": "", "note": "收费，需 FAL_KEY"},
    {"engine": "volcengine", "voice_id": "multi_male_m191_v3_uranus_bigtts", "label": "云舟 3.0·男声", "model": voice.VOLC_DEFAULT_MODEL, "note": "收费，3.0 预置"},
    {"engine": "volcengine", "voice_id": "multi_male_taocheng_v3_uranus_bigtts", "label": "小天 3.0·男声", "model": voice.VOLC_DEFAULT_MODEL, "note": "收费，3.0 预置"},
    {"engine": "seed-audio", "voice_id": "multi_male_m191_v3_uranus_bigtts", "label": "云舟 3.0·参考音色", "model": voice.SEED_AUDIO_DEFAULT_MODEL, "note": "收费，Seed Audio 1.5"},
    {"engine": "seed-audio", "voice_id": "zh_male_m191_uranus_bigtts", "label": "云舟 2.0·参考音色", "model": voice.SEED_AUDIO_DEFAULT_MODEL, "note": "收费，Seed Audio 1.5"},
]


def _squash(value):
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", str(value))[:80] or "voice"


def normalize_engine(value):
    raw = (value or "").strip()
    engine = voice.ENGINE_ALIASES.get(raw, raw)
    if engine not in voice.ENGINE_NAMES:
        raise ValueError(f"不认识的引擎：{raw}（可选 {' / '.join(voice.ENGINE_NAMES)}）")
    return engine


def find_preset(engine, voice_id):
    for p in PRESETS:
        if p["engine"] == engine and p["voice_id"] == voice_id:
            return p
    return None


def default_voice_id(engine):
    if engine == "edge":
        return "zh-CN-YunxiNeural"
    if engine == "minimax":
        return os.environ.get("EVG_MINIMAX_VOICE", "Wise_Woman")
    if engine == "deepseek":
        return os.environ.get("EVG_DEEPSEEK_VOICE", "stella")
    if engine == "volcengine":
        return os.environ.get("EVG_VOLC_VOICE", voice.VOLC_DEFAULT_VOICE)
    if engine == "seed-audio":
        return os.environ.get("EVG_SEED_AUDIO_VOICE", voice.SEED_AUDIO_DEFAULT_VOICE)
    return ""


def infer_engine(voice_id, cfg):
    current = voice.ENGINE_ALIASES.get((cfg.get("voice") or {}).get("engine") or os.environ.get("EVG_DEFAULT_ENGINE") or "edge", "edge")
    if find_preset(current, voice_id):
        return current
    matches = sorted({p["engine"] for p in PRESETS if p["voice_id"] == voice_id})
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        raise ValueError(f"音色 {voice_id} 在多个引擎里都有，请加 --engine（{' / '.join(matches)}）")
    return current


def effective_voice(engine, voice_id, cfg, model=""):
    """返回 (engine, display_voice_id, model)。"""
    vcfg = cfg.get("voice") or {}
    cfg_engine = voice.ENGINE_ALIASES.get(vcfg.get("engine"), vcfg.get("engine")) if vcfg.get("engine") else None
    use_cfg = cfg_engine == engine
    vid = voice_id or (vcfg.get("voice_id") if use_cfg else None) or default_voice_id(engine)
    preset = find_preset(engine, vid)
    md = model or (preset["model"] if preset else "")
    if not md and use_cfg:
        md = vcfg.get("model") or ""
    if engine == "volcengine" and not str(md).startswith("doubao-seed-tts"):
        md = voice.VOLC_DEFAULT_MODEL
    if engine == "seed-audio" and "seed-audio" not in str(md):
        md = voice.SEED_AUDIO_DEFAULT_MODEL
    return engine, vid, md


def project_summary(project):
    cfg = load_series(project)
    vcfg = cfg.get("voice") or {}
    engine = voice.default_engine(None, cfg)
    engine, vid, md = effective_voice(engine, None, cfg)
    info = {
        "project": str(project),
        "engine": engine,
        "voice_id": vid,
        "model": md,
        "params": {k: vcfg[k] for k in ("speed", "instructions", "continuous", "similarity_boost") if k in vcfg},
    }
    return info


def estimate_text(engine, text):
    if engine == "minimax":
        return f"估算 ≈ ${len(text) / 1000 * voice.USD_PER_1K_CHARS:.2f}（约 {len(text)} 字，粗估）"
    if engine == "deepseek":
        chars = voice.deepseek_billed_chars(text)
        return f"估算 ≈ ¥{chars / 10000 * voice.DEEPSEEK_CNY_PER_10K:.2f}（{chars} 计费字符，粗估）"
    if engine == "volcengine":
        return f"估算 ≈ ¥{len(text) / 10000 * voice.VOLC_CNY_PER_10K:.2f}（{len(text)} 字，粗估）"
    if engine == "seed-audio":
        secs = voice.plausible(text)
        return f"估算 ≈ ¥{secs / 60 * voice.SEED_AUDIO_CNY_PER_MIN:.2f}（按生成约 {secs:.0f} 秒，粗估）"
    return ""


def audition_text(project, forced=""):
    if forced:
        return terms.apply(forced, terms.table())
    timing = load_timing(project) if project else None
    lines = (timing or {}).get("lines") or []
    if lines:
        text = terms.apply(lines[0].get("text", ""), terms.table())
        if text:
            return text
    return "这是一段试听，听听这个音色的语气和节奏。"


def synthesize_candidate(engine, voice_id, model, text, cfg):
    vcfg = cfg.get("voice") or {}
    if engine == "edge":
        return asyncio.run(voice.edge_one(text, voice_id, "+12%")), ".mp3"
    if engine == "minimax":
        return voice.minimax_one(text, voice_id, 1.12), ".mp3"
    if engine == "deepseek":
        return voice.deepseek_one(text, voice_id), ".wav"
    if engine == "volcengine":
        speed = voice.volc_speed(None, vcfg, True, os.environ.get("EVG_VOLC_SPEED"))
        instructions = voice.volc_instructions(vcfg, True, os.environ.get("EVG_VOLC_INSTRUCTIONS"))
        similarity = voice.volc_bool(vcfg, "similarity_boost", True, os.environ.get("EVG_VOLC_SIMILARITY_BOOST"))
        language = vcfg.get("language") or os.environ.get("EVG_VOLC_LANGUAGE", "zh")
        return voice.volcengine_one(text, voice_id, speed=speed, model=model, language=language,
                                    instructions=instructions, similarity_boost=similarity), ".mp3"
    if engine == "seed-audio":
        return voice.seed_audio_one(text, voice_id, model=model or voice.SEED_AUDIO_DEFAULT_MODEL), ".mp3"
    raise ValueError(f"不支持的引擎：{engine}")


def write_project_voice(project, engine, voice_id, model=""):
    path = Path(project) / "series.json"
    if not path.exists():
        raise FileNotFoundError(f"找不到 {path}")
    raw = json.loads(path.read_text(encoding="utf-8"))
    v = raw.get("voice") if isinstance(raw.get("voice"), dict) else {}
    engine = normalize_engine(engine)
    preset = find_preset(engine, voice_id)
    v["engine"] = engine
    v["voice_id"] = voice_id
    if model:
        v["model"] = model
    elif preset and preset.get("model"):
        v["model"] = preset["model"]
    elif engine == "volcengine":
        if not str(v.get("model", "")).startswith("doubao-seed-tts"):
            v["model"] = voice.VOLC_DEFAULT_MODEL
    elif engine == "seed-audio":
        if "seed-audio" not in str(v.get("model", "")):
            v["model"] = voice.SEED_AUDIO_DEFAULT_MODEL
    else:
        v.pop("model", None)
    if engine != "volcengine":
        v["continuous"] = False
    raw["voice"] = v
    path.write_text(json.dumps(raw, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return v


def update_env_file(path, changes):
    """只替换/追加给定键，保留其他行；不打印值。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    wanted = dict(changes)
    out = []
    seen = set()
    for line in lines:
        m = re.match(r"(\s*(?:export\s+)?)([A-Za-z_][A-Za-z0-9_]*)(\s*=).*$", line)
        if m and m.group(2) in wanted:
            key = m.group(2)
            if key in seen:
                continue
            out.append(f"{key}={wanted[key]}")
            seen.add(key)
        else:
            out.append(line)
    for key, value in wanted.items():
        if key not in seen:
            out.append(f"{key}={value}")
    path.write_text("\n".join(out) + ("\n" if out else ""), encoding="utf-8")


def render_list(project, engine_filter=""):
    data = {"presets": [p for p in PRESETS if not engine_filter or p["engine"] == engine_filter], "project": None}
    if project:
        data["project"] = project_summary(project)
    data["default_engine"] = voice.default_engine(None, {})
    return data


def print_list(project, engine_filter=""):
    data = render_list(project, engine_filter)
    print("预置音色（可用 --engine / --voice 选，其他 ID 可直接传 --voice）")
    current = data.get("project")
    for p in data["presets"]:
        mark = ""
        if current and current["engine"] == p["engine"] and current["voice_id"] == p["voice_id"]:
            mark = "  ← 当前"
        print(f"  {p['engine']:11} {p['voice_id']:46} {p['label']}（{p['note']}）{mark}")
    if current:
        params = current.get("params") or {}
        extra = []
        if "speed" in params:
            extra.append(f"speed={params['speed']}")
        if "continuous" in params:
            extra.append(f"continuous={params['continuous']}")
        if "similarity_boost" in params:
            extra.append(f"similarity_boost={params['similarity_boost']}")
        print(f"\n当前项目：{current['engine']} / {current['voice_id']} / {current['model']}" + (f"（{'，'.join(extra)}）" if extra else ""))
    else:
        print("\n当前目录不是画面项目；只显示候选和本机默认。")
    print(f"本机默认引擎：{data['default_engine']}")
    print("试听：vk voices <项目> --engine <引擎> --voice <ID> --audition   （收费引擎加 --yes）")
    print("采用：vk voices <项目> --engine <引擎> --voice <ID> --set")
    print("复刻自己的音色：vk voice-clone <录音> --set-project")


def main():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("project", nargs="?", default=".")
    ap.add_argument("--engine", help="edge / minimax / deepseek / volcengine / seed-audio（别名 volc、seedaudio）")
    ap.add_argument("--voice", help="音色 ID；不传时用当前项目或该引擎的默认音色")
    ap.add_argument("--model", default="", help="可选：显式指定模型 ID")
    ap.add_argument("--audition", action="store_true", help="生成一条短试听")
    ap.add_argument("--set", dest="set_voice", action="store_true", help="写入项目 series.json 的 voice")
    ap.add_argument("--text", default="", help="试听文本（默认取项目第一句）")
    ap.add_argument("--out", help="试听音频输出路径")
    ap.add_argument("--yes", action="store_true", help="确认收费试听")
    ap.add_argument("--json", action="store_true", help="以 JSON 输出列表")
    a = ap.parse_args()

    project = find_project(a.project)
    if project:
        load_env(project / ".env")
    load_env()
    cfg = load_series(project) if project else dict(DEFAULT_SERIES)

    if not a.audition and not a.set_voice:
        try:
            engine_filter = normalize_engine(a.engine) if a.engine else ""
        except ValueError as exc:
            sys.exit(str(exc))
        data = render_list(project, engine_filter)
        if a.json:
            print(json.dumps(data, ensure_ascii=False, indent=2))
        else:
            print_list(project, engine_filter)
        return

    if not project:
        sys.exit(f"找不到画面项目（要有 materials/timing.json 和 index.html）：{a.project}")

    if a.set_voice and not (a.engine or a.voice):
        sys.exit("--set 需要同时用 --engine 或 --voice 指定音色")
    try:
        if a.engine:
            engine = normalize_engine(a.engine)
        elif a.voice:
            engine = infer_engine(a.voice, cfg)
        else:
            engine = voice.default_engine(None, cfg)
    except ValueError as exc:
        sys.exit(str(exc))
    vcfg = cfg.get("voice") or {}
    engine, voice_id, model = effective_voice(engine, a.voice, cfg, a.model)
    if not voice_id:
        sys.exit("没有可用的音色 ID；请传 --voice 或先写项目默认")

    if a.audition:
        text = audition_text(project, a.text)
        if engine != "edge":
            print(f"{engine} 试听：{estimate_text(engine, text)}")
            if not a.yes:
                sys.exit("收费引擎：确认后加 --yes 再跑")
        ext = ".wav" if engine == "deepseek" else ".mp3"
        out = Path(a.out) if a.out else (Path(project) / "materials" / "voice_auditions" / f"{engine}_{_squash(voice_id)}{ext}")
        out.parent.mkdir(parents=True, exist_ok=True)
        try:
            audio, actual_ext = synthesize_candidate(engine, voice_id, model, text, cfg)
        except Exception as exc:  # noqa: BLE001
            sys.exit(f"试听失败：{exc}")
        # 实际编码扩展名以引擎为准；--out 未指定扩展名时补上
        if not out.suffix:
            out = out.with_suffix(actual_ext)
        out.write_bytes(audio)
        print(f"试听文件：{out}")
        print(f"文本：{text}")

    if a.set_voice:
        try:
            v = write_project_voice(project, engine, voice_id, model)
        except Exception as exc:  # noqa: BLE001
            sys.exit(f"写入项目音色失败：{exc}")
        print(f"项目音色已写入：{Path(project) / 'series.json'}（{engine} / {voice_id} / {v.get('model', '')}）")


if __name__ == "__main__":
    main()
