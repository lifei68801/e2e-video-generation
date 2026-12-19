"""离线测试 DeepSeek / 火山引擎配音：不联网、不花钱。"""
from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "skills/e2e-video-generation/scripts"
sys.path[:0] = [str(SCRIPTS)]
import common  # noqa: E402
import voice  # noqa: E402


class FakeResponse:
    def __init__(self, body=b"", lines=None, headers=None):
        self._body = body
        self._lines = lines or []
        self.headers = headers or {}

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return self._body

    def __iter__(self):
        return iter(self._lines)


class DeepSeekTests(unittest.TestCase):
    def test_request_and_wav_response(self):
        captured = {}

        def fake_urlopen(req, timeout=None):
            captured["req"] = req
            captured["timeout"] = timeout
            return FakeResponse(body=b"RIFF\x24\x00\x00\x00WAVEfmt ", headers={"Content-Type": "audio/wav"})

        with mock.patch.dict(os.environ, {"DEEPSEEK_API_KEY": "sk-test"}, clear=False), \
                mock.patch.object(voice.urllib.request, "urlopen", side_effect=fake_urlopen):
            raw = voice.deepseek_one("你好，AI。", "stella")
        self.assertEqual(raw[:4], b"RIFF")
        req = captured["req"]
        self.assertEqual(req.full_url, "https://api.deepseek.com/v1/tools/tts")
        self.assertEqual(req.get_method(), "POST")
        self.assertEqual(req.get_header("Authorization"), "Bearer sk-test")
        self.assertEqual(json.loads(req.data), {"text": "你好，AI。", "voice_id": "stella", "format": "wav"})

    def test_invalid_voice_fails_before_network(self):
        with mock.patch.dict(os.environ, {"DEEPSEEK_API_KEY": "sk-test"}, clear=False), \
                mock.patch.object(voice.urllib.request, "urlopen") as urlopen:
            with self.assertRaises(SystemExit) as ctx:
                voice.deepseek_one("hi", "nope")
        urlopen.assert_not_called()
        self.assertIn("stella", str(ctx.exception))

    def test_non_wav_response_is_reported(self):
        with mock.patch.dict(os.environ, {"DEEPSEEK_API_KEY": "sk-test"}, clear=False), \
                mock.patch.object(voice.urllib.request, "urlopen",
                                  return_value=FakeResponse(body=b'{"error":"x"}', headers={"Content-Type": "application/json"})):
            with self.assertRaises(RuntimeError) as ctx:
                voice.deepseek_one("hi", "stella")
        self.assertIn("没有返回 WAV", str(ctx.exception))

    def test_billed_chars_counts_chinese_as_two(self):
        self.assertEqual(voice.deepseek_billed_chars("AI 智能体"), 9)
        self.assertEqual(voice.deepseek_billed_chars("hello"), 5)


class VolcanoTests(unittest.TestCase):
    def test_default_voice_is_yunzhou_3(self):
        self.assertEqual(voice.VOLC_DEFAULT_VOICE, "multi_male_m191_v3_uranus_bigtts")

    def test_streaming_audio_chunks(self):
        chunks = [
            base64.b64encode(b"ab").decode("ascii"),
            base64.b64encode(b"cd").decode("ascii"),
        ]
        lines = [
            json.dumps({"event": "ready"}).encode("utf-8"),
            json.dumps({"event": "audio", "audio": chunks[0]}).encode("utf-8"),
            json.dumps({"event": "audio", "audio": chunks[1]}).encode("utf-8"),
            json.dumps({"event": "final"}).encode("utf-8"),
        ]
        captured = {}

        def fake_urlopen(req, timeout=None):
            captured["req"] = req
            captured["timeout"] = timeout
            return FakeResponse(lines=lines)

        with mock.patch.dict(os.environ, {"VOLCENGINE_API_KEY": "volc-test"}, clear=False), \
                mock.patch.object(voice.urllib.request, "urlopen", side_effect=fake_urlopen):
            raw = voice.volcengine_one("你好", "multi_x", 1.1, pitch=2, emotion="happy",
                                       model="doubao-seed-tts-3.0", language="zh",
                                       instructions=["语气温暖"])
        self.assertEqual(raw, b"abcd")
        req = captured["req"]
        self.assertEqual(req.full_url, "https://voice.cn-beijing.volces.com/api/v3/text-to-speech/multi_x/streaming")
        self.assertEqual(req.get_method(), "POST")
        self.assertEqual(req.get_header("X-api-key"), "volc-test")
        body = json.loads(req.data)
        self.assertEqual(body["model_id"], "doubao-seed-tts-3.0")
        self.assertEqual(body["language_code"], "zh")
        self.assertEqual(body["output_format"], {"format": "mp3", "sample_rate": 24000, "bit_rate": 160000})
        self.assertEqual(body["voice_settings"], {"speed": 1.1, "pitch": 2, "instructions": ["语气温暖", "语气开心"]})

    def test_streaming_alignment_and_clone_flags(self):
        chunks = [base64.b64encode(b"ab").decode("ascii")]
        alignment = {
            "event": "alignment",
            "text": "你好 world",
            "words": [
                {"word": "你", "startTime": 0.1, "endTime": 0.2},
                {"word": "好", "startTime": 0.2, "endTime": 0.3},
                {"word": "world", "startTime": 0.4, "endTime": 0.7},
            ],
        }
        lines = [
            json.dumps({"event": "ready"}).encode("utf-8"),
            json.dumps({"event": "audio", "audio": chunks[0]}).encode("utf-8"),
            json.dumps(alignment).encode("utf-8"),
            json.dumps({"event": "final"}).encode("utf-8"),
        ]
        captured = {}

        def fake_urlopen(req, timeout=None):
            captured["req"] = req
            return FakeResponse(lines=lines)

        with mock.patch.dict(os.environ, {"VOLCENGINE_API_KEY": "volc-test"}, clear=False), \
                mock.patch.object(voice.urllib.request, "urlopen", side_effect=fake_urlopen):
            raw, aligns = voice.volcengine_stream(
                "你好 world", "multi_x", 1.0, model="doubao-seed-tts-3.0", language="zh",
                instructions=["自然口语"], similarity_boost=True, enable_subtitle=True,
                session_id="session-1",
            )
        self.assertEqual(raw, b"ab")
        self.assertEqual(len(aligns), 1)
        self.assertEqual(aligns[0]["text"], "你好 world")
        body = json.loads(captured["req"].data)
        self.assertIs(body["enable_subtitle"], True)
        self.assertEqual(body["session_id"], "session-1")
        self.assertIs(body["voice_settings"]["similarity_boost"], True)
        self.assertEqual(body["voice_settings"]["instructions"], ["自然口语"])

    def test_alignment_line_ranges(self):
        says = ["你好 world。", "再见。"]
        aligns = [
            {"event": "alignment", "text": "你好 world。", "words": [
                {"word": "你", "startTime": 0.1, "endTime": 0.2},
                {"word": "好", "startTime": 0.2, "endTime": 0.4},
                {"word": "world", "startTime": 0.5, "endTime": 0.8},
                {"word": "。", "startTime": 0.8, "endTime": 0.8},
            ]},
            {"event": "alignment", "text": "再见。", "words": [
                {"word": "再", "startTime": 1.0, "endTime": 1.2},
                {"word": "见。", "startTime": 1.2, "endTime": 1.5},
            ]},
        ]
        self.assertEqual(voice.alignment_line_ranges(says, aligns), [(0.1, 0.8), (1.0, 1.5)])
        bad = [dict(aligns[0], text="你好"), aligns[1]]
        with self.assertRaises(RuntimeError):
            voice.alignment_line_ranges(says, bad)

    def test_error_event_raises(self):
        lines = [json.dumps({"event": "error", "error": {"code": "rate_limit", "message": "slow down"}}).encode("utf-8")]
        with mock.patch.dict(os.environ, {"VOLCENGINE_API_KEY": "volc-test"}, clear=False), \
                mock.patch.object(voice.urllib.request, "urlopen", return_value=FakeResponse(lines=lines)):
            with self.assertRaises(RuntimeError) as ctx:
                voice.volcengine_one("你好", "multi_x")
        self.assertIn("rate_limit", str(ctx.exception))

    def test_missing_final_event_is_an_error(self):
        lines = [json.dumps({"event": "audio", "audio": "YQ=="}).encode("utf-8")]
        with mock.patch.dict(os.environ, {"VOLCENGINE_API_KEY": "volc-test"}, clear=False), \
                mock.patch.object(voice.urllib.request, "urlopen", return_value=FakeResponse(lines=lines)):
            with self.assertRaises(RuntimeError) as ctx:
                voice.volcengine_one("你好", "multi_x")
        self.assertIn("final", str(ctx.exception))

    def test_key_aliases(self):
        with mock.patch.dict(os.environ, {"VOLCENGINE_API_KEY": "a", "ARK_VOICE_API_KEY": "b"}, clear=True):
            self.assertEqual(common.volc_key(), "a")
        with mock.patch.dict(os.environ, {"ARK_VOICE_API_KEY": "b"}, clear=True):
            self.assertEqual(common.volc_key(), "b")
        with mock.patch.dict(os.environ, {"ARK_VIDEO_API_KEY": "video-only"}, clear=True):
            self.assertIsNone(common.volc_key())
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertIsNone(common.volc_key())


class SeedAudioTests(unittest.TestCase):
    def test_default_voice_is_yunzhou_3(self):
        self.assertEqual(voice.SEED_AUDIO_DEFAULT_VOICE, "multi_male_m191_v3_uranus_bigtts")
        self.assertEqual(voice.SEED_AUDIO_DEFAULT_MODEL, "doubao-seed-audio-1-5-261128")

    def test_request_then_download(self):
        calls = []

        def fake_urlopen(req, timeout=None):
            calls.append(req)
            if len(calls) == 1:
                body = json.dumps({"content": {"audios": [{"url": "https://example.com/voice.mp3"}]}})
                return FakeResponse(body=body.encode("utf-8"), headers={"Content-Type": "application/json"})
            return FakeResponse(body=b"ID3mp3-data", headers={"Content-Type": "audio/mpeg"})

        with mock.patch.dict(os.environ, {"ARK_API_KEY": "ark-test"}, clear=True), \
                mock.patch.object(voice.urllib.request, "urlopen", side_effect=fake_urlopen):
            raw = voice.seed_audio_one("你好", "multi_x")

        self.assertEqual(raw, b"ID3mp3-data")
        self.assertEqual(len(calls), 2)
        req = calls[0]
        self.assertEqual(req.full_url, "https://ark.cn-beijing.volces.com/api/v3/contents/generations")
        self.assertEqual(req.get_method(), "POST")
        self.assertEqual(req.get_header("Authorization"), "Bearer ark-test")
        body = json.loads(req.data)
        self.assertEqual(body["model"], "doubao-seed-audio-1-5-261128")
        self.assertEqual(body["content"][0], {"type": "text", "text": "你好"})
        self.assertEqual(
            body["content"][1],
            {"type": "audio_url", "role": "reference_audio", "audio_url": {"url": "speaker://multi_x"}},
        )
        self.assertEqual(body["output_format"], "mp3")
        self.assertEqual(body["audio_config"], {"sample_rate": 24000})
        self.assertFalse(body["watermark"])
        self.assertEqual(calls[1], "https://example.com/voice.mp3")

    def test_download_retries_after_network_error(self):
        calls = []

        def fake_urlopen(req, timeout=None):
            calls.append(req)
            if len(calls) == 1:
                body = json.dumps({"content": {"audios": [{"url": "https://example.com/voice.mp3"}]}})
                return FakeResponse(body=body.encode("utf-8"), headers={"Content-Type": "application/json"})
            if len(calls) == 2:
                raise voice.urllib.error.URLError("transient EOF")
            return FakeResponse(body=b"ID3mp3-data", headers={"Content-Type": "audio/mpeg"})

        with mock.patch.dict(os.environ, {"ARK_API_KEY": "ark-test"}, clear=True), \
                mock.patch.object(voice.urllib.request, "urlopen", side_effect=fake_urlopen), \
                mock.patch.object(voice.time, "sleep") as sleep:
            raw = voice.seed_audio_one("你好", "multi_x")

        self.assertEqual(raw, b"ID3mp3-data")
        self.assertEqual(len(calls), 3)
        sleep.assert_called_once_with(1)

    def test_speaker_prefix_is_idempotent(self):
        self.assertEqual(voice.seed_audio_speaker("multi_x"), "speaker://multi_x")
        self.assertEqual(voice.seed_audio_speaker("speaker://multi_x"), "speaker://multi_x")

    def test_key_aliases(self):
        with mock.patch.dict(os.environ, {"ARK_API_KEY": "a", "ARK_VIDEO_API_KEY": "b"}, clear=True):
            self.assertEqual(common.seed_audio_key(), "a")
        with mock.patch.dict(os.environ, {"ARK_VIDEO_API_KEY": "b"}, clear=True):
            self.assertEqual(common.seed_audio_key(), "b")
        with mock.patch.dict(os.environ, {"VOLCENGINE_API_KEY": "speech-only", "ARK_VOICE_API_KEY": "speech-only2"}, clear=True):
            self.assertIsNone(common.seed_audio_key())
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertIsNone(common.seed_audio_key())

    def test_missing_key_fails_before_network(self):
        with mock.patch.dict(os.environ, {}, clear=True), \
                mock.patch.object(voice.urllib.request, "urlopen") as urlopen:
            with self.assertRaises(SystemExit) as ctx:
                voice.seed_audio_one("你好", "multi_x")
        urlopen.assert_not_called()
        self.assertIn("ARK_API_KEY", str(ctx.exception))

    def test_error_object_raises(self):
        body = json.dumps({"error": {"code": "InvalidParameter", "message": "bad request"}}).encode("utf-8")
        with mock.patch.dict(os.environ, {"ARK_API_KEY": "ark-test"}, clear=True), \
                mock.patch.object(voice.urllib.request, "urlopen", return_value=FakeResponse(body=body)):
            with self.assertRaises(RuntimeError) as ctx:
                voice.seed_audio_one("你好", "multi_x")
        self.assertIn("InvalidParameter", str(ctx.exception))
        self.assertIn("bad request", str(ctx.exception))


class CliTests(unittest.TestCase):
    def test_voice_help_lists_new_engines(self):
        env = {**os.environ, "PYTHONUTF8": "1"}
        result = subprocess.run([sys.executable, str(SCRIPTS / "vk"), "voice", "-h"],
                                capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("deepseek", result.stdout)
        self.assertIn("volcengine", result.stdout)
        self.assertIn("seed-audio", result.stdout)

    def test_rate_conversion(self):
        self.assertEqual(voice.speed_from_rate(None), None)
        self.assertEqual(voice.speed_from_rate("+12%"), 1.12)
        self.assertEqual(voice.speed_from_rate("-10%"), 0.9)
        self.assertEqual(voice.speed_from_rate("bad"), None)

    def test_project_voice_style(self):
        cfg = {"speed": 1.12, "instructions": ["语气温暖", "像朋友聊天"]}
        self.assertEqual(voice.speed_from_config(1.12), 1.12)
        self.assertEqual(voice.speed_from_config("+12%"), 1.12)
        self.assertEqual(voice.speed_from_config("1.05"), 1.05)
        self.assertIsNone(voice.speed_from_config("bad"))
        self.assertEqual(voice.volc_speed(None, cfg, True), 1.12)
        self.assertEqual(voice.volc_speed("+5%", cfg, True), 1.05)
        self.assertEqual(voice.volc_speed(None, cfg, True, "1.06"), 1.12)
        self.assertEqual(voice.volc_speed(None, cfg, False, "1.06"), 1.06)
        self.assertEqual(voice.volc_speed(None, cfg, False), 1.0)
        self.assertEqual(voice.volc_instructions(cfg, True, "环境"), ["语气温暖", "像朋友聊天"])
        self.assertEqual(voice.volc_instructions({}, True, "甲；乙"), ["甲", "乙"])
        self.assertEqual(voice.volc_instructions(cfg, False, "环境"), ["环境"])
        with self.assertRaises(SystemExit) as ctx:
            voice.volc_speed(None, {"speed": 0.4}, True)
        self.assertIn("0.5–2.0", str(ctx.exception))

    def test_volc_bool_flags(self):
        self.assertTrue(voice.volc_bool({"continuous": True}, "continuous", True))
        self.assertTrue(voice.volc_bool({}, "continuous", True, "1"))
        self.assertTrue(voice.volc_bool({"continuous": "yes"}, "continuous", True, "0"))
        self.assertFalse(voice.volc_bool({"continuous": False}, "continuous", True, "1"))
        self.assertFalse(voice.volc_bool({}, "continuous", True, "0"))

    def test_engine_from_series(self):
        self.assertEqual(voice.default_engine(None, {}), "edge")
        self.assertEqual(voice.default_engine(None, {"voice": {"engine": "seed-audio"}}), "seed-audio")
        self.assertEqual(voice.default_engine(None, {"voice": {"engine": "seedaudio"}}), "seed-audio")
        self.assertEqual(voice.default_engine("edge", {"voice": {"engine": "seed-audio"}}), "edge")
        with self.assertRaises(SystemExit) as ctx:
            voice.default_engine(None, {"voice": {"engine": "unknown"}})
        self.assertIn("不认识", str(ctx.exception))

    def test_default_engine_from_env(self):
        with mock.patch.dict(os.environ, {"EVG_DEFAULT_ENGINE": "volcengine"}, clear=True):
            self.assertEqual(voice.default_engine(None, {}), "volcengine")
            self.assertEqual(voice.default_engine("edge", {}), "edge")
            self.assertEqual(voice.default_engine(None, {"voice": {"engine": "seed-audio"}}), "seed-audio")


if __name__ == "__main__":
    unittest.main()
