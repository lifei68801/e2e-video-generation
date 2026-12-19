"""离线测试音色目录与声音复刻：不联网、不花钱。"""
from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "skills/e2e-video-generation/scripts"
sys.path[:0] = [str(SCRIPTS)]
import voice  # noqa: E402
import voice_clone  # noqa: E402
import voices  # noqa: E402


class FakeResponse:
    def __init__(self, body=b""):
        self._body = body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return self._body


class CatalogTests(unittest.TestCase):
    def test_presets_are_known_unique_engines_and_voices(self):
        pairs = [(p["engine"], p["voice_id"]) for p in voices.PRESETS]
        self.assertEqual(len(pairs), len(set(pairs)))
        for engine, voice_id in pairs:
            self.assertIn(engine, voice.ENGINE_NAMES)
            self.assertTrue(voice_id)
        self.assertTrue({p["engine"] for p in voices.PRESETS} >= set(voice.ENGINE_NAMES))

    def test_write_project_voice_preserves_style_and_clears_inapplicable_fields(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "series.json"
            p.write_text(json.dumps({
                "name": "x",
                "voice": {
                    "engine": "seed-audio",
                    "voice_id": "old",
                    "model": "doubao-seed-audio-1-5-261128",
                    "speed": 1.12,
                    "continuous": True,
                    "instructions": ["像朋友聊天"],
                },
            }), encoding="utf-8")
            v = voices.write_project_voice(Path(td), "volcengine", "clone_demo123")
            self.assertEqual(v["engine"], "volcengine")
            self.assertEqual(v["voice_id"], "clone_demo123")
            self.assertEqual(v["model"], voice.VOLC_DEFAULT_MODEL)
            self.assertEqual(v["speed"], 1.12)
            self.assertTrue(v["continuous"])
            self.assertEqual(v["instructions"], ["像朋友聊天"])
            v = voices.write_project_voice(Path(td), "edge", "zh-CN-YunxiNeural")
            self.assertEqual(v["engine"], "edge")
            self.assertNotIn("model", v)
            self.assertFalse(v["continuous"])

    def test_update_env_preserves_comments_and_other_keys(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / ".env"
            p.write_text("# keep me\nOTHER=1\nEVG_VOLC_VOICE=old\n", encoding="utf-8")
            voices.update_env_file(p, {"EVG_DEFAULT_ENGINE": "volcengine", "EVG_VOLC_VOICE": "clone_demo"})
            voices.update_env_file(p, {"EVG_VOLC_VOICE": "clone_demo"})
            text = p.read_text(encoding="utf-8")
            self.assertIn("# keep me\n", text)
            self.assertIn("OTHER=1\n", text)
            self.assertIn("EVG_DEFAULT_ENGINE=volcengine\n", text)
            self.assertEqual(text.count("EVG_VOLC_VOICE="), 1)
            self.assertIn("EVG_VOLC_VOICE=clone_demo\n", text)


class CloneTests(unittest.TestCase):
    def test_speaker_id_validation_and_generation(self):
        for value in ("clone_demo123", "evgclone123abc", voice_clone.new_speaker_id()):
            self.assertTrue(voice_clone.valid_speaker_id(value), value)
        for value in ("short", "1startsdigit", "has space1", "abcdefg_", "abcdefg!"):
            self.assertFalse(voice_clone.valid_speaker_id(value), value)

    def test_status_request_uses_custom_fields_and_headers(self):
        captured = {}

        def fake_urlopen(req, timeout=None):
            captured["req"] = req
            return FakeResponse(json.dumps({"status": 4, "speaker_id": "clone_demo123"}).encode())

        with mock.patch.object(voice_clone.urllib.request, "urlopen", side_effect=fake_urlopen):
            data = voice_clone._request(voice_clone.STATUS_URL, voice_clone.status_payload("clone_demo123"), "test-key")
        self.assertEqual(data["status"], 4)
        req = captured["req"]
        self.assertEqual(req.full_url, voice_clone.STATUS_URL)
        self.assertEqual(req.get_method(), "POST")
        headers = {k.lower(): v for k, v in req.headers.items()}
        self.assertEqual(headers.get("x-api-key"), "test-key")
        self.assertIn("application/json", headers.get("content-type", ""))
        self.assertEqual(json.loads(req.data), {"speaker_id": "custom_speaker_id", "custom_speaker_id": "clone_demo123"})

    def test_official_status_payload(self):
        self.assertEqual(voice_clone.status_payload("multi_x", official=True), {"speaker_id": "multi_x"})

    def test_clone_payload_shape(self):
        body = voice_clone.clone_payload(
            "clone_demo123", b"RIFFabc", "这是试听文本。", language=0,
            prompt_text="参考", prosody_boost=True, enable_audio_denoise=True,
            disable_volume_normalization=True,
        )
        self.assertEqual(body["speaker_id"], "custom_speaker_id")
        self.assertEqual(body["custom_speaker_id"], "clone_demo123")
        self.assertEqual(body["audio"]["format"], "wav")
        self.assertEqual(base64.b64decode(body["audio"]["data"]), b"RIFFabc")
        self.assertEqual(body["extra_params"], {
            "demo_text": "这是试听文本。", "prompt_text": "参考",
            "prosody_boost": True, "enable_audio_denoise": True,
            "disable_volume_normalization": True,
        })

    def test_demo_url_and_status_parsing(self):
        top = {"status": 2, "demo_audio": "u1"}
        nested = {"speaker_status": [{"status": 4, "demo_audio": "u2"}]}
        self.assertEqual(voice_clone.demo_url(top), "u1")
        self.assertEqual(voice_clone.demo_url(nested), "u2")
        self.assertEqual(voice_clone.speaker_status(top), 2)
        self.assertEqual(voice_clone.speaker_status(nested), 4)

    def test_cli_help_registers_voice_commands(self):
        env = {**os.environ, "PYTHONUTF8": "1"}
        for args, needle in (
            (["voices", "-h"], "--audition"),
            (["voice-clone", "-h"], "--status"),
        ):
            result = subprocess.run(
                [sys.executable, str(SCRIPTS / "vk"), *args],
                capture_output=True, text=True, encoding="utf-8", errors="replace", env=env,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(needle, result.stdout)


if __name__ == "__main__":
    unittest.main()
