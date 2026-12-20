"""skill 级 voice-profile.json 的继承规则（不联网、不花钱）。"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "skills/e2e-video-generation/scripts"
sys.path[:0] = [str(SCRIPTS)]
import common  # noqa: E402


class VoiceProfileTests(unittest.TestCase):
    def test_default_profile_is_loaded_when_present(self):
        self.assertEqual(common.DEFAULT_SERIES["voice"], common.load_voice_profile())

    def test_empty_or_missing_project_voice_inherits_profile(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "series.json"
            p.write_text(json.dumps({"name": "x", "voice": {}}), encoding="utf-8")
            self.assertEqual(common.load_series(td)["voice"], common.DEFAULT_SERIES["voice"])
            p.write_text(json.dumps({"name": "x"}), encoding="utf-8")
            self.assertEqual(common.load_series(td)["voice"], common.DEFAULT_SERIES["voice"])

    def test_explicit_project_voice_replaces_profile(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "series.json"
            p.write_text(json.dumps({"voice": {"engine": "edge", "voice_id": "zh-CN-YunxiNeural"}}), encoding="utf-8")
            self.assertEqual(common.load_series(td)["voice"], {"engine": "edge", "voice_id": "zh-CN-YunxiNeural"})


if __name__ == "__main__":
    unittest.main()
