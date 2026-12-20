#!/usr/bin/env python3
"""整稿配音 + 按真实时长重排 materials/timing.json。

    vk voice [项目目录] [--engine edge|minimax|deepseek|volcengine|volc|seed-audio|seedaudio] [--voice 声音] [--rate +12%] [--only 幕id,幕id] [--force] [--yes]

做什么：
  1. 先跑 tools/sync-timing.mjs（series.json 里 outro 为 true 时会补上片尾幕和签名句）；
  2. 每句要念的话 = materials/say.json 里的覆盖（键 <幕id>_<第几句>）→ 句子自己的 say → text；再套发音表 terms.json；
  3. 合成到 assets/voice/<幕id>_<第几句>.mp3，按「引擎|声音|语速|文字」哈希缓存在 .evg/tts_cache/，没改的句子不重复合成；
  4. 逐句校准（默认开，--no-calibrate 关）：每句量「嘴上语速」（音节 ÷ 扣掉停顿的发声时长，见 voice_qa.py），
     本机保音高变速到目标（series.json 的 voice.target_rate，默认 6.2 音节/秒；单句系数一般限 0.75–1.3，Seed Audio 放宽到 0.75–2.0 且短句从 4 音节起校准，并补 0.12 秒尾静音）；
     再把句内 0.15–0.3 秒的停顿延长到 voice.comma_pause（默认 0.35 秒）。不重新合成、不花钱；
  5. 用真实时长重排 timing.json，按「说完到开口」排停顿：同一幕 voice.sent_pause（默认 0.7 秒），换幕 voice.scene_pause
     （默认 1.0 秒）；每句音频自带的首尾静音先量出来扣掉；第一幕第 0 秒开口，最后一句后留 2.5 秒；
  6. 再跑一次 sync-timing，让配音按新时间挂进 index.html。出片前 vk deliver 会按合格线验收（vk voice-qa）。

引擎：
  edge     没有 skill 的 voice-profile.json、项目也没指定引擎时的回退引擎。edge-tts（pip install edge-tts），微软 Edge 的在线朗读声音，免费、不要 key、要联网。
           男声 zh-CN-YunxiNeural（默认）、zh-CN-YunjianNeural、zh-CN-YunyangNeural；女声 zh-CN-XiaoxiaoNeural。
  minimax  经 fal 调 MiniMax speech-2.8-hd。要环境变量 FAL_KEY；EVG_MINIMAX_VOICE 指定 voice_id（默认 Wise_Woman）。
            收费（估算约 $0.1 / 千字），所以要加 --yes 才真的合成。克隆声音自己的 voice_id 填进 EVG_MINIMAX_VOICE。
            这个引擎我没有在本仓库里联调过，第一次用先只配一两句（--only）听效果。
  deepseek  DeepSeek 官方语音合成。要环境变量 DEEPSEEK_API_KEY；EVG_DEEPSEEK_VOICE 指定声音（默认 stella）。
            --voice 只支持 stella（女声）和 tide（男声）；服务端不支持语速、音调和情绪，语速由逐句校准统一。
            收费（约 ¥3 / 万计费字符，汉字按 2 个字符计），所以要加 --yes 才真的合成。
  volcengine 火山引擎豆包语音 3.0。要环境变量 VOLCENGINE_API_KEY（也接受 ARK_VOICE_API_KEY）；
             这个 key 要在豆包语音控制台创建，不是火山方舟视频/文本的 ARK_API_KEY。
            EVG_VOLC_VOICE 指定 3.0 音色 ID（默认云舟 3.0，multi_male_m191_v3_uranus_bigtts）；
            EVG_VOLC_MODEL 指定模型（默认 doubao-seed-tts-3.0），
            EVG_VOLC_INSTRUCTIONS 指定表达指令（分号分隔），EVG_VOLC_LANGUAGE 指定语种（默认 zh），
            EVG_VOLC_SPEED 指定语速倍率（0.5–2.0）。项目 series.json 的 voice 里还可用 speed、
            instructions、continuous、similarity_boost 设默认；--rate 优先于 voice.speed，项目
            instructions 优先于 EVG_VOLC_INSTRUCTIONS。continuous=true 时按幕连续合成并跳过逐句校准。
            收费（约 ¥1.5 / 万字符），所以要加 --yes 才真的合成。别名 --engine volc 可用。
  seed-audio 火山方舟 Seed Audio 1.5（音频生成，不是普通逐句 TTS）。要环境变量 ARK_API_KEY（也接受
            DSH 视频插件的 ARK_VIDEO_API_KEY）；这个 key 是普通方舟 API Key，不是豆包语音 key。
            EVG_SEED_AUDIO_VOICE 指定音色 ID（默认云舟 3.0，multi_male_m191_v3_uranus_bigtts；
            云舟 2.0 用 zh_male_m191_uranus_bigtts），EVG_SEED_AUDIO_MODEL 指定模型（默认
            doubao-seed-audio-1-5-261128）。不支持语速、音调和情绪参数，逐句校准仍会做。
            收费（参考音频生音频约 ¥6/分钟生成音频，粗估，以方舟控制台为准），所以要加 --yes
            才真的合成。别名 --engine seedaudio 可用。
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import hashlib
import http.client
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import terms  # noqa: E402
import voice_qa  # noqa: E402
from common import find_project, load_env, load_series, probe, seed_audio_key, volc_key  # noqa: E402

TAIL_LAST = 2.5
VOICE_DEFAULT = {"target_rate": 6.2, "comma_pause": 0.35, "sent_pause": 0.7, "scene_pause": 1.0}
USD_PER_1K_CHARS = 0.1   # minimax 粗估；以 fal 官网当前报价为准
DEEPSEEK_CNY_PER_10K = 3.0       # DeepSeek 刊例价，按计费字符；活动价以官网为准
VOLC_CNY_PER_10K = 1.5           # 火山豆包语音 3.0 后付费，按字符；资源包价以控制台为准
DEEPSEEK_VOICES = ("stella", "tide")
VOLC_DEFAULT_VOICE = "multi_male_m191_v3_uranus_bigtts"
VOLC_DEFAULT_MODEL = "doubao-seed-tts-3.0"
VOLC_EMOTIONS = {"calm": "语气平静", "happy": "语气开心", "surprised": "语气惊讶", "sad": "语气低沉"}
SEED_AUDIO_DEFAULT_VOICE = "multi_male_m191_v3_uranus_bigtts"
SEED_AUDIO_DEFAULT_MODEL = "doubao-seed-audio-1-5-261128"
SEED_AUDIO_CNY_PER_MIN = 6.0   # 参考音频生音频粗估，按生成音频分钟计；以方舟控制台为准
ENGINE_ALIASES = {"volc": "volcengine", "seedaudio": "seed-audio"}
ENGINE_NAMES = ("edge", "minimax", "deepseek", "volcengine", "seed-audio")


def default_engine(cli_engine, cfg):
    """命令行 --engine 优先，其次项目/skill voice.engine，再次 EVG_DEFAULT_ENGINE，最后 edge。"""
    raw = cli_engine or (cfg.get("voice") or {}).get("engine") or os.environ.get("EVG_DEFAULT_ENGINE") or "edge"
    engine = ENGINE_ALIASES.get(raw, raw)
    if engine not in ENGINE_NAMES:
        sys.exit(f"series.json 的 voice.engine 不认识：{raw}（可选 {'/'.join(ENGINE_NAMES)}）")
    return engine


def plausible(s):
    cjk, words = len(re.findall(r"[㐀-鿿]", s)), len(re.findall(r"[A-Za-z0-9.]+", s))
    return max(1.2, 0.6 + 0.17 * cjk + 0.3 * words)


async def edge_one(text, voice, rate):
    import edge_tts
    audio = bytearray()
    async for ch in edge_tts.Communicate(text, voice, rate=rate).stream():
        if ch["type"] == "audio":
            audio += ch["data"]
    if not audio:
        raise RuntimeError("没有返回音频")
    return bytes(audio)


def minimax_one(text, voice_id, speed, pitch=0, emotion=None):
    key = os.environ.get("FAL_KEY")
    if not key:
        sys.exit("minimax 引擎要环境变量 FAL_KEY（见 .env.example）")
    body = {"prompt": text, "output_format": "url", "language_boost": "Chinese",
            "voice_setting": {"voice_id": voice_id, "speed": speed, "vol": 1, "pitch": int(pitch), **({"emotion": emotion} if emotion else {})},
            "audio_setting": {"format": "mp3", "sample_rate": 44100, "bitrate": 256000, "channel": 1}}
    req = urllib.request.Request("https://fal.run/fal-ai/minimax/speech-2.8-hd", data=json.dumps(body).encode(),
                                 headers={"Authorization": f"Key {key}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=300) as r:
        url = json.loads(r.read())["audio"]["url"]
    with urllib.request.urlopen(url, timeout=300) as r:
        return r.read()


def _http_error(e):
    """把 HTTP 错误响应体里真正有用的 message 摘出来，避免只看到 HTTP Error 400。"""
    try:
        raw = e.read().decode("utf-8", "replace")
    except Exception:  # noqa: BLE001
        raw = ""
    msg = raw.strip()
    try:
        obj = json.loads(raw)
    except Exception:  # noqa: BLE001
        obj = None
    if isinstance(obj, dict):
        err = obj.get("error")
        if isinstance(err, dict):
            msg = err.get("message") or err.get("code") or msg
        elif err:
            msg = str(err)
        elif obj.get("message"):
            msg = obj["message"]
    return f"HTTP {e.code}: {(msg or e.reason)[:500]}"


def speed_from_rate(rate):
    """把 --rate 的 +12% 折成 1.12；不传或格式不对返回 None。"""
    if rate and re.fullmatch(r"[+-]?\d+%", rate):
        return round(1 + int(rate.strip("%+")) / 100, 2)
    return None


def deepseek_billed_chars(text):
    """DeepSeek 计费：汉字按 2 个字符，其他字符按 1 个。"""
    return sum(2 if re.match(r"[\u3400-\u9fff]", ch) else 1 for ch in text)


def parse_instructions(value):
    """series.voice.instructions 可为数组，也可用分号/换行/竖线分隔的字符串。"""
    if not value:
        return []
    if isinstance(value, str):
        value = re.split(r"[;；\n|]", value)
    elif not isinstance(value, (list, tuple)):
        value = [value]
    return [str(x).strip() for x in value if str(x).strip()]


def speed_from_config(value):
    """series.voice.speed 或 EVG_VOLC_SPEED：支持 1.12 与 +12% 两种写法。"""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return round(float(value), 2)
    if isinstance(value, str):
        text = value.strip()
        try:
            return round(float(text), 2)
        except ValueError:
            return speed_from_rate(text)
    return None


def volc_speed(rate, vcfg, use_cfg_voice, env_value=None):
    """--rate > 项目 voice.speed > EVG_VOLC_SPEED > 1.0。"""
    if rate is not None:
        speed = speed_from_rate(rate)
    elif use_cfg_voice and (vcfg or {}).get("speed") is not None:
        speed = speed_from_config(vcfg.get("speed"))
    elif env_value is not None:
        speed = speed_from_config(env_value)
    else:
        speed = None
    speed = 1.0 if speed is None else speed
    if not 0.5 <= speed <= 2.0:
        sys.exit("volcengine 的语速需在 0.5–2.0 倍之间（--rate、series.voice.speed 或 EVG_VOLC_SPEED）")
    return speed


def volc_instructions(vcfg, use_cfg_voice, env_value):
    """项目 voice.instructions 优先，其次 EVG_VOLC_INSTRUCTIONS。"""
    if use_cfg_voice:
        instructions = parse_instructions((vcfg or {}).get("instructions"))
        if instructions:
            return instructions
    return parse_instructions(env_value)


def volc_bool(vcfg, key, use_cfg_voice, env_value=None):
    """项目 voice.<key> 优先，其次环境变量；返回 bool。"""
    if use_cfg_voice and (vcfg or {}).get(key) is not None:
        value = (vcfg or {}).get(key)
    else:
        value = env_value
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in ("1", "true", "yes", "on")


def _compact_alignment_text(text):
    return re.sub(r"\s+", "", text or "")


def alignment_line_ranges(says, alignments):
    """把连续合成的 alignment 词时间映射回每句，返回每句 (start, end) 秒。

    对齐事件可能按句子分段；先把 text/words 的空白归一化，再按字符累加赋值。
    """
    words = []
    pos = 0
    full_parts = []
    for ev in alignments or []:
        event_text = _compact_alignment_text(ev.get("text") or "")
        event_words = ev.get("words") or []
        word_text = "".join(_compact_alignment_text(w.get("word") or "") for w in event_words)
        if event_text != word_text:
            raise RuntimeError("连续配音对齐失败：alignment.text 与 words 不一致")
        for w in event_words:
            wtext = _compact_alignment_text(w.get("word") or "")
            if not wtext:
                continue
            try:
                start = float(w["startTime"])
                end = float(w["endTime"])
            except (KeyError, TypeError, ValueError) as exc:
                raise RuntimeError("连续配音对齐失败：alignment 词缺少时间") from exc
            words.append((pos, pos + len(wtext), start, end))
            pos += len(wtext)
        full_parts.append(event_text)
    line_norms = [_compact_alignment_text(s) for s in says]
    if "".join(full_parts) != "".join(line_norms):
        raise RuntimeError("连续配音对齐失败：对齐文本和原句不一致")
    if not words:
        raise RuntimeError("连续配音对齐失败：没有返回 word 时间")
    ranges = []
    cursor = 0
    wi = 0
    for idx, line in enumerate(line_norms):
        line_end = cursor + len(line)
        while wi < len(words) and words[wi][1] <= cursor:
            wi += 1
        taken = []
        while wi < len(words) and words[wi][0] < line_end:
            taken.append(words[wi])
            wi += 1
        if not taken:
            raise RuntimeError(f"连续配音对齐失败：第 {idx + 1} 句没有对齐词")
        ranges.append((min(w[2] for w in taken), max(w[3] for w in taken)))
        cursor = line_end
    if wi != len(words):
        raise RuntimeError("连续配音对齐失败：最后一句之后仍有对齐词")
    return ranges


def deepseek_one(text, voice_id="stella"):
    """DeepSeek TTS 返回的是 wav 原始字节；没有语速/音调/情绪参数。"""
    key = os.environ.get("DEEPSEEK_API_KEY")
    if not key:
        sys.exit("deepseek 引擎要环境变量 DEEPSEEK_API_KEY（见 .env.example）")
    if voice_id not in DEEPSEEK_VOICES:
        sys.exit("deepseek 的 --voice 只支持 stella（女声）/ tide（男声）")
    body = {"text": text, "voice_id": voice_id, "format": "wav"}
    req = urllib.request.Request(
        "https://api.deepseek.com/v1/tools/tts",
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            raw = r.read()
            ctype = (r.headers.get("Content-Type") or "").lower()
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"DeepSeek 语音合成失败：{_http_error(e)}") from e
    except urllib.error.URLError as e:
        raise RuntimeError(f"DeepSeek 语音合成网络错误：{e.reason}") from e
    if raw[:4] != b"RIFF":
        detail = raw.decode("utf-8", "replace")[:300] if raw[:1] in (b"{", b"[") else f"Content-Type: {ctype}"
        raise RuntimeError(f"DeepSeek 没有返回 WAV：{detail}")
    return raw


def volcengine_stream(text, voice_id, speed=1.0, pitch=0, emotion=None, *,
                      model=VOLC_DEFAULT_MODEL, language="zh", instructions=None,
                      similarity_boost=False, enable_subtitle=False, session_id=None):
    """火山豆包语音 3.0 流式接口，返回 (audio, alignment events)。

    JSONL 里每个 audio 是独立 base64，拼起来才是整句；开启 enable_subtitle 后
    服务端通过 alignment 事件返回字词级字幕时间戳（秒）。
    """
    key = volc_key()
    if not key:
        sys.exit("volcengine 引擎要环境变量 VOLCENGINE_API_KEY 或 ARK_VOICE_API_KEY（见 .env.example）")
    if not 0.5 <= speed <= 2.0:
        sys.exit("volcengine 的 --rate 折算后需在 0.5–2.0 倍之间")
    ins = list(instructions or [])
    if emotion in VOLC_EMOTIONS:
        ins.append(VOLC_EMOTIONS[emotion])
    voice_settings = {"speed": speed}
    if int(pitch):
        voice_settings["pitch"] = int(pitch)
    if ins:
        voice_settings["instructions"] = ins
    if similarity_boost:
        voice_settings["similarity_boost"] = True
    body = {
        "text": text,
        "model_id": model,
        "language_code": language,
        "output_format": {"format": "mp3", "sample_rate": 24000, "bit_rate": 160000},
        "voice_settings": voice_settings,
    }
    if enable_subtitle:
        body["enable_subtitle"] = True
    if session_id:
        body["session_id"] = session_id
    url = ("https://voice.cn-beijing.volces.com/api/v3/text-to-speech/"
           f"{urllib.parse.quote(voice_id, safe='')}/streaming")
    req = urllib.request.Request(
        url,
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"X-Api-Key": key, "Content-Type": "application/json"},
    )
    audio = bytearray()
    alignments = []
    final = False
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            for raw in r:
                line = raw.decode("utf-8", "replace").strip() if isinstance(raw, bytes) else str(raw).strip()
                if not line:
                    continue
                try:
                    ev = json.loads(line)
                except json.JSONDecodeError as e:
                    raise RuntimeError(f"火山语音合成返回了无法解析的行：{line[:200]}") from e
                if not isinstance(ev, dict):
                    continue
                kind = ev.get("event")
                if kind == "audio":
                    chunk = ev.get("audio")
                    if not chunk:
                        raise RuntimeError("火山语音合成返回空的音频片段")
                    try:
                        audio.extend(base64.b64decode(chunk))
                    except Exception as e:  # noqa: BLE001
                        raise RuntimeError("火山语音合成的 audio 不是合法 base64") from e
                elif kind == "error":
                    err = ev.get("error") or {}
                    if isinstance(err, dict):
                        raise RuntimeError(f"火山语音合成错误：{err.get('code', '')} {err.get('message', '')}".strip())
                    raise RuntimeError(f"火山语音合成错误：{err}")
                elif kind == "alignment":
                    alignments.append(ev)
                elif kind == "final":
                    final = True
                    break
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"火山语音合成失败：{_http_error(e)}") from e
    except urllib.error.URLError as e:
        raise RuntimeError(f"火山语音合成网络错误：{e.reason}") from e
    if not final:
        raise RuntimeError("火山语音合成没有收到 final 事件，音频不完整")
    if not audio:
        raise RuntimeError("火山语音合成没有返回音频")
    return bytes(audio), alignments


def volcengine_one(text, voice_id, speed=1.0, pitch=0, emotion=None, *,
                   model=VOLC_DEFAULT_MODEL, language="zh", instructions=None,
                   similarity_boost=False):
    audio, _ = volcengine_stream(
        text, voice_id, speed, pitch, emotion, model=model, language=language,
        instructions=instructions, similarity_boost=similarity_boost,
    )
    return audio


def seed_audio_speaker(voice_id):
    """Seed Audio 的预置音色写成 speaker://<ID>；已经带前缀就不重复加。"""
    voice_id = (voice_id or "").strip()
    if not voice_id:
        sys.exit("seed-audio 的 --voice 需要音色 ID")
    return voice_id if voice_id.startswith("speaker://") else f"speaker://{voice_id}"


def _download_audio(url, *, timeout=600, attempts=4):
    """下载生成结果；SSL EOF/断连时只重试下载，不重新生成音频。"""
    last = None
    for attempt in range(attempts):
        try:
            with urllib.request.urlopen(url, timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            last = e
            if e.code in (408, 429, 500, 502, 503, 504) and attempt + 1 < attempts:
                time.sleep(2 ** attempt)
                continue
            raise
        except (urllib.error.URLError, OSError, http.client.HTTPException) as e:
            last = e
            if attempt + 1 < attempts:
                time.sleep(2 ** attempt)
                continue
            raise
    raise last


def seed_audio_one(text, voice_id, *, model=SEED_AUDIO_DEFAULT_MODEL):
    """火山方舟 Seed Audio 1.5：文本 + 参考音色，返回 mp3 原始字节。

    这条是方舟 Content Generation API，不是豆包语音的 /api/v3/tts 接口；key 也是普通 Ark Key。
    """
    key = seed_audio_key()
    if not key:
        sys.exit("seed-audio 引擎要环境变量 ARK_API_KEY 或 ARK_VIDEO_API_KEY（见 .env.example）")
    speaker = seed_audio_speaker(voice_id)
    body = {
        "model": model,
        "content": [
            {"type": "text", "text": text},
            {"type": "audio_url", "role": "reference_audio", "audio_url": {"url": speaker}},
        ],
        "output_format": "mp3",
        "audio_config": {"sample_rate": 24000},
        "watermark": False,
    }
    req = urllib.request.Request(
        "https://ark.cn-beijing.volces.com/api/v3/contents/generations",
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=600) as r:
            raw = r.read()
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"Seed Audio 合成失败：{_http_error(e)}") from e
    except urllib.error.URLError as e:
        raise RuntimeError(f"Seed Audio 合成网络错误：{e.reason}") from e
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise RuntimeError(f"Seed Audio 返回了无法解析的内容：{raw[:200]!r}") from e
    if isinstance(data, dict) and data.get("error"):
        err = data["error"]
        if isinstance(err, dict):
            raise RuntimeError(f"Seed Audio 合成错误：{err.get('code', '')} {err.get('message', '')}".strip())
        raise RuntimeError(f"Seed Audio 合成错误：{err}")
    content = data.get("content") if isinstance(data, dict) else None
    audios = content.get("audios") if isinstance(content, dict) else (content if isinstance(content, list) else None)
    if not isinstance(audios, list) or not audios:
        raise RuntimeError(f"Seed Audio 没有返回音频：{json.dumps(data, ensure_ascii=False)[:300]}")
    item = audios[0]
    url = item.get("url") if isinstance(item, dict) else None
    if not url:
        raise RuntimeError(f"Seed Audio 音频项没有 url：{json.dumps(item, ensure_ascii=False)[:300]}")
    try:
        audio = _download_audio(url)
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"Seed Audio 音频下载失败：{_http_error(e)}") from e
    except (urllib.error.URLError, OSError, http.client.HTTPException) as e:
        detail = e.reason if isinstance(e, urllib.error.URLError) else e
        raise RuntimeError(f"Seed Audio 音频下载网络错误：{detail}") from e
    if not audio:
        raise RuntimeError("Seed Audio 返回了空音频")
    return audio


def write_deepseek_mp3(raw, path):
    """DeepSeek 给 wav；先去首尾静音并转 mp3，再替换成缓存文件。"""
    src = path.with_suffix(".src.wav")
    src.write_bytes(raw)
    try:
        trim_silence(src)
        if not src.exists() or src.read_bytes()[:4] == b"RIFF":
            raise RuntimeError("WAV 转 mp3 失败，先确认 ffmpeg 可用")
        src.replace(path)
    finally:
        if src.exists():
            src.unlink()


def trim_silence(path, tail=0.12):
    """edge-tts 每句前有约 0.2 秒、后有约 0.8 秒的静音，会把句间停顿撑得很拖，也让第 0 秒开口晚了。
    去掉首尾静音（-45 dB 以下），结尾留 tail 秒的自然收音；重新编码成 mp3。"""
    tmp = Path(str(path) + ".trim.mp3")
    flt = ("silenceremove=start_periods=1:start_threshold=-45dB,areverse,"
           "silenceremove=start_periods=1:start_threshold=-45dB,areverse,"
           f"apad=pad_dur={tail}")
    r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(path), "-af", flt, "-c:a", "libmp3lame", "-b:a", "96k", str(tmp)],
                       capture_output=True, text=True)
    if r.returncode == 0 and tmp.exists() and tmp.stat().st_size > 0:
        tmp.replace(path)
    elif tmp.exists():
        tmp.unlink()


def mp3_seconds(path):
    return probe(path).get("duration", 0.0)


def calibrate(src, dst, text, target, comma_pause, *, max_step=1.3, min_c=8, tail_pad=0.0):
    """单句：变速到目标嘴上语速，再延长句内短停顿。返回 (原语速, 系数)。

    太短的句子默认只做停顿（< 8 音节）；Seed Audio 的原始朗读速度波动大，
    允许放宽 max_step 和 min_c，让短句也参与校准。
    """
    import numpy as np
    sr = 44100
    a = voice_qa.load(src, sr)
    c, v = voice_qa.count(text), voice_qa.voiced_seconds(a, sr)
    rate = c / v if v else 0.0
    k = min(max_step, max(0.75, target / rate)) if (c >= min_c and v >= 0.8) else 1.0
    if abs(k - 1) >= 0.01:
        raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(src), "-filter:a", f"atempo={k:.3f}", "-ac", "1", "-ar", str(sr),
                              "-f", "s16le", "-"], capture_output=True, check=True).stdout
        a = np.frombuffer(raw, np.int16).astype(float) / 32768
    a = voice_qa.stretch_pauses(a, sr, to=comma_pause)
    if tail_pad:
        idx = np.where(voice_qa.voiced_mask(a, sr))[0]
        if len(idx):
            current_tail = len(a) / sr - (idx[-1] + 1) / 100
            add = max(0.0, tail_pad - current_tail)
            if add:
                a = np.concatenate([a, np.zeros(int(add * sr))])
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "s16le", "-ar", str(sr), "-ac", "1", "-i", "-", "-c:a", "libmp3lame", "-b:a", "128k", str(dst)],
                   input=(np.clip(a, -1, 1) * 32767).astype(np.int16).tobytes(), check=True)
    return rate, k


def run_volc_continuous(proj, d, say_map, table, vcfg, *, voice, model, language, speed,
                        instructions, similarity_boost, tag, cache, voice_dir, tpath,
                        only, force, yes, run_sync):
    """按幕连续合成：同一幕所有句子一次请求，靠 alignment 回填每句起止时间。"""
    groups = []
    for s in d["scenes"]:
        lines = [l for l in d["lines"] if l["scene"] == s["id"]]
        if not lines:
            raise RuntimeError(f"连续配音要求每一幕都有台词，{s['id']} 没有句子")
        says = []
        for l in lines:
            text = terms.apply(say_map.get(l["_key"]) or l.get("say") or l["text"], table)
            l["_say"] = text
            says.append(text)
        scene_text = "".join(says)
        name = hashlib.sha1(f"{tag}|continuous|{scene_text}".encode("utf-8")).hexdigest()[:12] + ".mp3"
        cache_mp3 = cache / f"scene_{s['id']}_{name}"
        cache_json = cache_mp3.with_suffix(".json")
        groups.append({
            "scene": s,
            "lines": lines,
            "says": says,
            "text": scene_text,
            "cache_mp3": cache_mp3,
            "cache_json": cache_json,
        })
    jobs = []
    for g in groups:
        sid = g["scene"]["id"]
        need = force or not g["cache_mp3"].exists() or not g["cache_json"].exists()
        if (only is None or sid in only) and need:
            jobs.append(g)
    print(f"{len(groups)} 幕，需要新合成 {len(jobs)} 幕（{tag}）")
    if jobs:
        chars = sum(len(g["text"]) for g in jobs)
        print(f"volcengine 估算 ≈ ¥{chars / 10000 * VOLC_CNY_PER_10K:.2f}（{chars} 字，粗估，以控制台为准）")
        if not yes:
            sys.exit("收费引擎：确认后加 --yes 再跑")
        for g in jobs:
            sid = g["scene"]["id"]
            last_err = None
            for attempt in range(1, 4):
                try:
                    audio, aligns = volcengine_stream(
                        g["text"], voice, speed, 0, None, model=model, language=language,
                        instructions=instructions, similarity_boost=similarity_boost,
                        enable_subtitle=True,
                    )
                    if not aligns:
                        raise RuntimeError("没有返回 alignment 事件，无法按句对齐")
                    alignment_line_ranges(g["says"], aligns)
                    g["cache_mp3"].write_bytes(audio)
                    g["cache_json"].write_text(
                        json.dumps(aligns, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
                    print(f"  ✓ {sid:12} {len(aligns)} 句，{mp3_seconds(g['cache_mp3']):5.1f}s")
                    last_err = None
                    break
                except SystemExit:
                    raise
                except Exception as e:  # noqa: BLE001
                    last_err = e
                    print(f"  … {sid} 第 {attempt} 次合成失败：{e}", flush=True)
                    time.sleep(2 * attempt)
            if last_err is not None:
                sys.exit(f"volcengine 连续合成失败（{sid}）：{last_err}")
    missing = [g["scene"]["id"] for g in groups
               if not g["cache_mp3"].exists() or not g["cache_json"].exists()]
    if missing:
        sys.exit("连续配音缺少这些幕的缓存或对齐：" + "、".join(missing))

    for g in groups:
        aligns = json.loads(g["cache_json"].read_text(encoding="utf-8"))
        g["ranges"] = alignment_line_ranges(g["says"], aligns)
        g["dur"] = mp3_seconds(g["cache_mp3"])
        if g["dur"] <= 0.2:
            sys.exit(f"连续配音的 {g['scene']['id']} 音频为空")
        shutil.copy(g["cache_mp3"], voice_dir / f"scene_{g['scene']['id']}.mp3")
        for l in g["lines"]:
            l["_cache"] = g["cache_mp3"]

    vc = {**VOICE_DEFAULT, **(vcfg or {})}
    t_scene = 0.0
    prev_last = None
    for si, g in enumerate(groups):
        s = g["scene"]
        s["t0"] = round(t_scene, 2)
        ranges = g["ranges"]
        if si == 0:
            lead = 0.0
        else:
            gap = float(s.get("pause", vc["scene_pause"]))
            lead = max(0.0, prev_last + gap - (t_scene + ranges[0][0]))
        audio_start = round(t_scene + lead, 2)
        s["audio_start"] = audio_start
        s["audio_dur"] = round(g["dur"], 3)
        for j, l in enumerate(g["lines"]):
            start, end = ranges[j]
            l["t"] = round(audio_start + start, 2)
            l["end"] = round(audio_start + end, 2)
            if si == 0 and j == 0:
                l["t"] = 0.0
        prev_last = audio_start + ranges[-1][1]
        g["audio_end"] = round(audio_start + g["dur"], 2)
        t_scene = g["audio_end"]
    for si, g in enumerate(groups):
        s = g["scene"]
        if si == len(groups) - 1:
            s["dur"] = round(g["audio_end"] + TAIL_LAST - s["t0"], 2)
        else:
            s["dur"] = round(groups[si + 1]["scene"]["t0"] - s["t0"], 2)
    d["total"] = round(groups[-1]["scene"]["t0"] + groups[-1]["scene"]["dur"], 2)
    d["voice_mode"] = "continuous"

    import sync as ledger
    ledger.write_ledger(proj, d["lines"], tag, scene_mode=True)
    for l in d["lines"]:
        for k in ("_key", "_cache", "_say"):
            l.pop(k, None)
    tpath.write_text(json.dumps(d, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"timing.json 已按连续配音重排：总长 {d['total']} 秒")
    run_sync()
    if (proj / "tools/build-preview.mjs").exists():
        subprocess.run(["node", "tools/build-preview.mjs"], cwd=proj, capture_output=True)
    print(f"✓ 连续配音在 {voice_dir}/scene_<幕>.mp3；下一步：npx hyperframes check，再 vk render")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("project", nargs="?", default=".")
    ap.add_argument("--engine", choices=["edge", "minimax", "deepseek", "volcengine", "volc", "seed-audio", "seedaudio"], default=None,
                    help="默认取 series.json / skill voice-profile 的 voice.engine，其次 EVG_DEFAULT_ENGINE，没有则 edge")
    ap.add_argument("--voice", help="edge：声音名；minimax：voice_id；deepseek：stella/tide；volcengine：3.0 音色 ID；seed-audio：音色 ID（云舟 3.0/2.0 等）；不传时取 series.json 的 voice.voice_id / 环境变量 / 内置默认")
    ap.add_argument("--rate", default=None,
                    help="edge 语速，如 +0%%、+12%%、-10%%（默认 +12%%）；minimax 按 1+rate 折成倍速（默认 +12%%）；volcengine 默认 1.0（可用 series.voice.speed / EVG_VOLC_SPEED）；deepseek、seed-audio 忽略")
    ap.add_argument("--only", help="只重配这些幕（逗号分隔的幕 id）")
    ap.add_argument("--force", action="store_true", help="忽略缓存全部重配")
    ap.add_argument("--yes", action="store_true", help="收费引擎确认")
    ap.add_argument("--no-sync", action="store_true", help="不跑 sync-timing（排查用）")
    ap.add_argument("--no-calibrate", action="store_true", help="不做逐句校准和句内停顿延长（只重排时间）")
    a = ap.parse_args()
    load_env()
    proj = find_project(a.project)
    if not proj:
        sys.exit(f"{a.project} 里找不到画面项目（要有 materials/timing.json 和 index.html）")
    cfg = load_series(proj)
    vcfg = cfg.get("voice") or {}
    cfg_engine_raw = vcfg.get("engine")
    cfg_engine = ENGINE_ALIASES.get(cfg_engine_raw, cfg_engine_raw) if cfg_engine_raw else None
    if cfg_engine and cfg_engine not in ENGINE_NAMES:
        sys.exit(f"series.json 的 voice.engine 不认识：{cfg_engine_raw}（可选 {'/'.join(ENGINE_NAMES)}）")
    engine = default_engine(a.engine, cfg)
    use_cfg_voice = cfg_engine is None or cfg_engine == engine
    voice_id = a.voice or (vcfg.get("voice_id") if use_cfg_voice else None)
    sync = proj / "tools/sync-timing.mjs"

    def run_sync():
        if not a.no_sync and sync.exists():
            r = subprocess.run(["node", str(sync)], cwd=proj, capture_output=True, text=True,
                               encoding="utf-8", errors="replace")
            if r.returncode:
                sys.exit(f"sync-timing 失败：\n{r.stdout}{r.stderr}")
            if r.stdout.strip():
                print(r.stdout.strip())

    run_sync()
    tpath = proj / "materials/timing.json"
    d = json.loads(tpath.read_text(encoding="utf-8"))
    say_map = {}
    sf = proj / "materials/say.json"
    if sf.exists():
        say_map = {k: v for k, v in json.loads(sf.read_text(encoding="utf-8")).items() if not k.startswith("_")}
    table = terms.table()
    count = {}
    for l in d["lines"]:
        i = count[l["scene"]] = count.get(l["scene"], -1) + 1
        l["_key"] = f"{l['scene']}_{i}"
    voice_dir = proj / "assets/voice"
    voice_dir.mkdir(parents=True, exist_ok=True)
    cache = proj / ".evg/tts_cache"
    cache.mkdir(parents=True, exist_ok=True)
    only = set(a.only.split(",")) if a.only else None

    if engine == "edge":
        rate = a.rate or "+12%"
        voice = voice_id or "zh-CN-YunxiNeural"
        tag = f"edge|{voice}|{rate}"
    elif engine == "minimax":
        speed = speed_from_rate(a.rate or "+12%")  # 保留 minimax 原先默认 1.12 倍速
        voice = voice_id or os.environ.get("EVG_MINIMAX_VOICE", "Wise_Woman")
        tag = f"minimax|{voice}|{speed}"
    elif engine == "deepseek":
        voice = voice_id or os.environ.get("EVG_DEEPSEEK_VOICE", "stella")
        if voice not in DEEPSEEK_VOICES:
            sys.exit("deepseek 的 --voice 只支持 stella（女声）/ tide（男声）")
        tag = f"deepseek|{voice}"
    elif engine == "seed-audio":
        voice = seed_audio_speaker(voice_id or os.environ.get("EVG_SEED_AUDIO_VOICE", SEED_AUDIO_DEFAULT_VOICE))
        model = (vcfg.get("model") if use_cfg_voice else None) or os.environ.get("EVG_SEED_AUDIO_MODEL", SEED_AUDIO_DEFAULT_MODEL)
        tag = f"seed-audio|{voice}|{model}"
    else:
        speed = volc_speed(a.rate, vcfg, use_cfg_voice, os.environ.get("EVG_VOLC_SPEED"))
        voice = voice_id or os.environ.get("EVG_VOLC_VOICE", VOLC_DEFAULT_VOICE)
        model = (vcfg.get("model") if use_cfg_voice else None) or os.environ.get("EVG_VOLC_MODEL", VOLC_DEFAULT_MODEL)
        language = os.environ.get("EVG_VOLC_LANGUAGE", "zh")
        instructions = volc_instructions(vcfg, use_cfg_voice, os.environ.get("EVG_VOLC_INSTRUCTIONS"))
        similarity_boost = volc_bool(vcfg, "similarity_boost", use_cfg_voice,
                                     os.environ.get("EVG_VOLC_SIMILARITY_BOOST"))
        continuous = volc_bool(vcfg, "continuous", use_cfg_voice,
                               os.environ.get("EVG_VOLC_CONTINUOUS"))
        flag_tag = ("|sim1" if similarity_boost else "") + ("|continuous" if continuous else "")
        tag = f"volcengine|{voice}|{model}|{language}|{speed}|{';'.join(instructions)}{flag_tag}"
        if continuous:
            run_volc_continuous(
                proj, d, say_map, table, vcfg, voice=voice, model=model, language=language,
                speed=speed, instructions=instructions, similarity_boost=similarity_boost,
                tag=tag, cache=cache, voice_dir=voice_dir, tpath=tpath, only=only,
                force=a.force, yes=a.yes, run_sync=run_sync,
            )
            return

    jobs = []
    for l in d["lines"]:
        text = terms.apply(say_map.get(l["_key"]) or l.get("say") or l["text"], table)
        if engine in ("edge", "deepseek", "seed-audio"):
            text = re.sub(r"<#[\d.]+#>", "", text)
        vs = l.get("voice") or {}          # 工作台「配音」tab 写的逐句设置：tempo / pitch / emotion / pause
        extra = ""
        if engine in ("minimax", "volcengine"):  # 音调、情绪影响要重新合成；默认值不进哈希，旧缓存照用
            extra = (f"|p{int(vs['pitch'])}" if vs.get("pitch") else "") + (f"|e{vs['emotion']}" if vs.get("emotion") else "")
        name = hashlib.sha1(f"{tag}|{text}{extra}".encode()).hexdigest()[:12] + ".mp3"
        l["_cache"] = cache / f"{l['_key']}_{name}"
        if not l["_cache"].exists():   # 句子挪了位置（前面加删了句）：同样的字之前配过就直接拿，不重新花钱
            same = next(iter(sorted(cache.glob(f"*_{name}"))), None)
            if same:
                shutil.copy(same, l["_cache"])
        l["_say"] = text
        if (only is None or l["scene"] in only) and (a.force or not l["_cache"].exists()):
            jobs.append(l)
    print(f"{len(d['lines'])} 句，需要新合成 {len(jobs)} 句（{tag}）")
    if jobs and engine == "minimax":
        chars = sum(len(l["_say"]) for l in jobs)
        print(f"minimax 估算 ≈ ${chars / 1000 * USD_PER_1K_CHARS:.2f}（{chars} 字，粗估，以官网报价为准）")
        if not a.yes:
            sys.exit("收费引擎：确认后加 --yes 再跑")
    elif jobs and engine == "deepseek":
        billed = sum(deepseek_billed_chars(l["_say"]) for l in jobs)
        print(f"deepseek 估算 ≈ ¥{billed / 10000 * DEEPSEEK_CNY_PER_10K:.2f}（{billed} 个计费字符，粗估，以官网为准）")
        if not a.yes:
            sys.exit("收费引擎：确认后加 --yes 再跑")
    elif jobs and engine == "volcengine":
        chars = sum(len(l["_say"]) for l in jobs)
        print(f"volcengine 估算 ≈ ¥{chars / 10000 * VOLC_CNY_PER_10K:.2f}（{chars} 字，粗估，以控制台为准）")
        if not a.yes:
            sys.exit("收费引擎：确认后加 --yes 再跑")
    elif jobs and engine == "seed-audio":
        secs = sum(plausible(l["_say"]) for l in jobs)
        print(f"seed-audio 估算 ≈ ¥{secs / 60 * SEED_AUDIO_CNY_PER_MIN:.2f}（按生成约 {secs:.0f} 秒、¥{SEED_AUDIO_CNY_PER_MIN:g}/分钟粗估，以方舟控制台为准）")
        if not a.yes:
            sys.exit("收费引擎：确认后加 --yes 再跑")

    if jobs and engine == "edge":
        try:
            import edge_tts  # noqa: F401
        except ImportError:
            sys.exit("没装 edge-tts：pip install edge-tts")

        async def one(sem, l):
            async with sem:
                for k in range(4):
                    try:
                        audio = await edge_one(l["_say"], voice, rate)
                        l["_cache"].write_bytes(audio)
                        trim_silence(l["_cache"])
                        if mp3_seconds(l["_cache"]) < 0.3 * plausible(l["_say"]):    # 服务偶尔只回前几个音节
                            l["_cache"].unlink()
                            raise RuntimeError("音频被截断")
                        print(f"  ✓ {l['_key']:12} {mp3_seconds(l['_cache']):5.1f}s  {l['_say'][:24]}")
                        return
                    except Exception as e:
                        if k == 3:
                            sys.exit(f"edge-tts 失败：{e}\n  先 pip install -U edge-tts（微软改接口后旧版会 403），再检查网络")
                        await asyncio.sleep(2 * (k + 1))

        async def go():
            sem = asyncio.Semaphore(4)
            await asyncio.gather(*(one(sem, l) for l in jobs))
        asyncio.run(go())
    elif jobs and engine == "minimax":
        for l in jobs:
            vs = l.get("voice") or {}
            l["_cache"].write_bytes(minimax_one(l["_say"], voice, speed, vs.get("pitch", 0), vs.get("emotion")))
            print(f"  ✓ {l['_key']:12} {mp3_seconds(l['_cache']):5.1f}s  {l['_say'][:24]}")
    elif jobs and engine == "deepseek":
        for l in jobs:
            try:
                raw = deepseek_one(l["_say"], voice)
                write_deepseek_mp3(raw, l["_cache"])
                if mp3_seconds(l["_cache"]) < 0.3 * plausible(l["_say"]):
                    l["_cache"].unlink()
                    raise RuntimeError("音频被截断")
            except Exception as e:  # noqa: BLE001
                sys.exit(f"deepseek 失败：{e}")
            print(f"  ✓ {l['_key']:12} {mp3_seconds(l['_cache']):5.1f}s  {l['_say'][:24]}")
    elif jobs and engine == "seed-audio":
        for l in jobs:
            try:
                audio = seed_audio_one(l["_say"], voice, model=model)
                l["_cache"].write_bytes(audio)
                trim_silence(l["_cache"])
                if mp3_seconds(l["_cache"]) < 0.3 * plausible(l["_say"]):
                    l["_cache"].unlink()
                    raise RuntimeError("音频被截断")
            except Exception as e:  # noqa: BLE001
                sys.exit(f"seed-audio 失败：{e}")
            print(f"  ✓ {l['_key']:12} {mp3_seconds(l['_cache']):5.1f}s  {l['_say'][:24]}")
    elif jobs:  # volcengine
        for l in jobs:
            vs = l.get("voice") or {}
            try:
                audio = volcengine_one(l["_say"], voice, speed, vs.get("pitch", 0), vs.get("emotion"),
                                       model=model, language=language, instructions=instructions,
                                       similarity_boost=similarity_boost)
                l["_cache"].write_bytes(audio)
                trim_silence(l["_cache"])
                if mp3_seconds(l["_cache"]) < 0.3 * plausible(l["_say"]):
                    l["_cache"].unlink()
                    raise RuntimeError("音频被截断")
            except Exception as e:  # noqa: BLE001
                sys.exit(f"volcengine 失败：{e}")
            print(f"  ✓ {l['_key']:12} {mp3_seconds(l['_cache']):5.1f}s  {l['_say'][:24]}")

    vc = {**VOICE_DEFAULT, **(cfg.get("voice") or {})}
    seed_cal = engine == "seed-audio"
    max_step = 2.0 if seed_cal else 1.3
    min_c = 4 if seed_cal else 8
    for l in d["lines"]:
        if l["_cache"].exists():
            if a.no_calibrate:
                shutil.copy(l["_cache"], voice_dir / f"{l['_key']}.mp3")
                continue
            cal = l["_cache"].with_name(l["_cache"].stem + f"_cal{vc['target_rate']}_{vc['comma_pause']}.mp3")
            if a.force or not cal.exists():
                rate, k = calibrate(l["_cache"], cal, l["text"], vc["target_rate"], vc["comma_pause"],
                                     max_step=max_step, min_c=min_c, tail_pad=0.12 if seed_cal else 0.0)
                if k <= 0.75 or k >= max_step:
                    print(f"  ⚠ {l['_key']} 嘴上 {rate:.1f} 音节/秒，变速到边界 {k}；这句考虑改稿（太碎或太长）")
            shutil.copy(cal, voice_dir / f"{l['_key']}.mp3")
        elif (only is None or l["scene"] in only):
            sys.exit(f"缺少 {l['_key']} 的配音")
    for l in d["lines"]:   # 工作台「配音」tab 设的逐句倍速：在校准后的配音上再快/慢一点（本机变速、不变调、不花钱）
        tp = float((l.get("voice") or {}).get("tempo") or 1)
        out = voice_dir / f"{l['_key']}.mp3"
        if abs(tp - 1) >= 0.005 and out.exists() and l["_cache"].exists():
            tmp = out.with_suffix(".tmp.mp3")
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(out), "-filter:a", f"atempo={tp:.3f}", "-c:a", "libmp3lame", "-b:a", "128k", str(tmp)], check=True)
            tmp.replace(out)

    # 有配音的句子用真实时长，没有的保持原长；停顿按「上一句最后发声 → 这一句开口」排
    t, spoke, after, prev_end = 0.0, None, None, 0.0   # after：上一句设的「到下一句停」（文件末尾 → 下一句文件开头，秒）
    d.pop("voice_mode", None)
    for s in d["scenes"]:
        s.pop("audio_start", None)
        s.pop("audio_dur", None)
    for si, s in enumerate(d["scenes"]):
        s["t0"] = round(t, 2)
        ls = [l for l in d["lines"] if l["scene"] == s["id"]]
        for j, l in enumerate(ls):
            f = voice_dir / f"{l['_key']}.mp3"
            length = mp3_seconds(f) if f.exists() else (l["end"] - l["t"])
            head, tail = voice_qa.edges(f) if f.exists() else (0.0, 0.0)
            if spoke is None:
                start = 0.0                                   # 第一幕第 0 秒就开口
            else:
                gap = (s.get("pause", vc["scene_pause"]) if j == 0 else vc["sent_pause"])   # 大章节转折的幕可在 timing.json 写 "pause"
                start = max(t if j == 0 else 0.0, prev_end + after if after is not None else spoke + gap - head)
            l["t"], l["end"] = round(start, 2), round(start + length, 2)
            spoke = start + length - tail
            after, prev_end = (l.get("voice") or {}).get("pause"), start + length
        end = (ls[-1]["end"] if ls else t) + (TAIL_LAST if si == len(d["scenes"]) - 1 else 0)
        s["dur"] = round(end - t, 2)
        t = end
    d["total"] = round(t, 2)
    import sync as ledger   # 逐句记账：这句配的是什么字，以后改了哪句只标哪句
    ledger.write_ledger(proj, d["lines"], tag)
    for l in d["lines"]:
        for k in ("_key", "_cache", "_say"):
            l.pop(k, None)
    tpath.write_text(json.dumps(d, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"timing.json 已按真实时长重排：总长 {d['total']} 秒")
    run_sync()
    if (proj / "tools/build-preview.mjs").exists():   # 时间轴变了，速览跟着重打包（不花钱），免得速览和配音对不上
        subprocess.run(["node", "tools/build-preview.mjs"], cwd=proj, capture_output=True)
    print(f"✓ 配音在 {voice_dir}/；下一步：npx hyperframes check，再 vk render")


if __name__ == "__main__":
    main()
