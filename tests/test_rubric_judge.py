"""离线测试 L2 rubric 与 L3 judge 面板；不联网、不调用模型。"""
from __future__ import annotations

import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "skills/e2e-video-generation/scripts"
sys.path[:0] = [str(SCRIPTS)]
import gate  # noqa: E402
import judge  # noqa: E402
import rubric  # noqa: E402


def valid_rubric():
    return {
        "schema": rubric.SCHEMA,
        "version": 1,
        "title": "test",
        "requirements": [{"id": "R1", "text": "explain X", "priority": "core"}],
        "items": [{
            "id": "K01", "priority": "core", "requirement": "R1",
            "statement": "explains X", "expected": "X is explained",
            "verdict": "pass", "evidence": ["00:01 X is shown"],
        }],
    }


class RubricTests(unittest.TestCase):
    def test_valid_rubric_passes_strict(self):
        rep, summary = rubric.audit(valid_rubric())
        self.assertEqual(rep.bad, 0)
        self.assertTrue(summary["strict"])
        self.assertEqual(summary["pass"], 1)

    def test_pass_without_evidence_fails(self):
        data = valid_rubric()
        data["items"][0]["evidence"] = []
        rep, summary = rubric.audit(data)
        self.assertGreater(rep.bad, 0)
        self.assertFalse(summary["strict"])
        self.assertTrue(any(code == "L2-evidence" for _, code, _ in rep.items))

    def test_core_failure_fails_strict(self):
        data = valid_rubric()
        data["items"][0]["verdict"] = "fail"
        data["items"][0]["evidence"] = ["00:01 wrong"]
        rep, summary = rubric.audit(data)
        self.assertFalse(summary["strict"])
        self.assertTrue(any(code == "L2-core" for _, code, _ in rep.items))

    def test_core_requirement_must_be_covered(self):
        data = valid_rubric()
        data["requirements"].append({"id": "R2", "text": "explain Y", "priority": "core"})
        rep, _ = rubric.audit(data)
        self.assertTrue(any(code == "L2-coverage" for _, code, _ in rep.items))

    def test_init_creates_skeleton_and_check_missing_policy(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)
            r_missing = rubric.check(p, require_file=False)
            self.assertEqual(r_missing.bad, 0)
            self.assertTrue(any(code == "L2-rubric" for _, code, _ in r_missing.items))
            path = rubric.init(p)
            self.assertTrue(path.is_file())
            self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["schema"], rubric.SCHEMA)
            r = rubric.check(p, require_file=True)
            self.assertGreater(r.bad, 0)

    def test_example_template_is_valid(self):
        example = json.loads((ROOT / "skills/e2e-video-generation/templates/rubric.example.json").read_text(encoding="utf-8"))
        rep, summary = rubric.audit(example)
        self.assertEqual(rep.bad, 0)
        self.assertTrue(summary["strict"])

    def test_bom_tolerated(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)
            (p / "materials").mkdir()
            (p / "materials/rubric.json").write_text(json.dumps(valid_rubric()), encoding="utf-8-sig")
            rep = rubric.check(p)
            self.assertEqual(rep.bad, 0)


class GateRubricTests(unittest.TestCase):
    def make_project(self, td):
        p = Path(td)
        (p / "materials").mkdir()
        (p / "index.html").write_text("<html></html>", encoding="utf-8")
        (p / "series.json").write_text(json.dumps({"outro": False, "lock_pack": False}), encoding="utf-8")
        timing = {
            "total": 1,
            "scenes": [{"id": "hook"}],
            "lines": [{"t": 0, "end": 1, "text": "hi", "scene": "hook"}],
        }
        (p / "materials/timing.json").write_text(json.dumps(timing), encoding="utf-8")
        return p

    def test_gate_warns_missing_rubric_and_can_require_it(self):
        with tempfile.TemporaryDirectory() as td:
            p = self.make_project(td)
            video = Path(td) / "v.mp4"
            video.write_bytes(b"")
            with mock.patch.object(gate, "first_frame_ink", return_value=0.5), mock.patch.object(gate, "voice_onset", return_value=0.0):
                loose = gate.check(video, p)
                strict = gate.check(video, p, require_rubric=True)
            self.assertTrue(any(code == "L2-rubric" and status == "△" for status, code, _ in loose.items))
            self.assertTrue(any(code == "L2-rubric" and status == "✗" for status, code, _ in strict.items))

    def test_gate_accepts_valid_rubric(self):
        with tempfile.TemporaryDirectory() as td:
            p = self.make_project(td)
            (p / "materials/rubric.json").write_text(json.dumps(valid_rubric()), encoding="utf-8")
            video = Path(td) / "v.mp4"
            video.write_bytes(b"")
            with mock.patch.object(gate, "first_frame_ink", return_value=0.5), mock.patch.object(gate, "voice_onset", return_value=0.0):
                rep = gate.check(video, p, require_rubric=True)
            self.assertFalse(any(code == "L2-rubric" and status == "✗" for status, code, _ in rep.items))
            self.assertFalse(any(code == "L2-strict" and status == "✗" for status, code, _ in rep.items))


class JudgeTests(unittest.TestCase):
    def test_choose_lines_limits_and_keeps_first(self):
        lines = [{"n": i, "t": i, "end": i + 1, "text": str(i)} for i in range(1, 11)]
        got = judge.choose_lines(lines, 4)
        self.assertLessEqual(len(got), 4)
        self.assertEqual(got[0]["n"], 1)
        self.assertEqual(got[-1]["n"], 10)

    def test_parse_scores_requires_evidence_and_handles_audio(self):
        reply = json.dumps({"scores": {
            "opening": {"score": 4, "reason": "r", "evidence": ["00:02"]},
            "plain": {"score": 3, "reason": "r", "evidence": ["第 2 句"]},
            "visual": {"score": 4, "reason": "r", "evidence": ["00:04"]},
            "story": {"score": 3, "reason": "r", "evidence": ["第 4 句"]},
            "voice": {"score": 5, "reason": "r", "evidence": ["00:06"]},
        }, "issues": []})
        parsed = judge.parse_scores(reply, audio_available=False)
        self.assertIsNone(parsed["scores"]["voice"])
        parsed_audio = judge.parse_scores(reply, audio_available=True)
        self.assertEqual(parsed_audio["scores"]["voice"]["score"], 5)
        bad = json.dumps({"scores": {
            "opening": {"score": 4, "reason": "r", "evidence": []},
            "plain": {"score": 3, "reason": "r", "evidence": ["x"]},
            "visual": {"score": 4, "reason": "r", "evidence": ["x"]},
            "story": {"score": 3, "reason": "r", "evidence": ["x"]},
            "voice": None,
        }})
        with self.assertRaises(ValueError):
            judge.parse_scores(bad, audio_available=False)

    def test_fenced_json_parses(self):
        data = judge.extract_json("```json\n{\"a\": 1}\n```")
        self.assertEqual(data, {"a": 1})

    def test_aggregate_means_and_completeness(self):
        results = [
            {"ok": True, "scores": {k: {"score": 4} for k in ["opening", "plain", "visual", "story"]}},
            {"ok": True, "scores": {k: {"score": 2} for k in ["opening", "plain", "visual", "story"]}},
        ]
        agg = judge.aggregate(results)
        self.assertEqual(agg["dimensions"][0]["mean"], 3.0)
        self.assertFalse(agg["complete"])
        self.assertIsNone(agg["overall"])
        self.assertEqual(agg["dimensions"][-1]["n"], 0)

    def test_build_specs_with_runs_and_codex(self):
        a = types.SimpleNamespace(models="m1,m2", runs=2, codex=True, dry_run=False)
        with mock.patch.dict(judge.os.environ, {}, clear=True):
            specs = judge.build_specs(a)
        self.assertEqual(len(specs), 6)
        self.assertEqual(sum(s["kind"] == "codex" for s in specs), 2)

    def test_api_content_includes_image_and_audio(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "f.png"
            p.write_bytes(b"\x89PNG\r\n\x1a\n" + b"0")
            content = judge._api_content([judge.Img(p), "hello"], audio_b64="YWJj")
        self.assertEqual(content[0]["type"], "image_url")
        self.assertEqual(content[1], {"type": "text", "text": "hello"})
        self.assertEqual(content[2]["type"], "input_audio")
        self.assertEqual(content[2]["input_audio"]["format"], "wav")

    def test_system_prompt_has_audio_rule(self):
        txt = judge.system_prompt(False, "reqs", "anchors")
        self.assertIn("voice 必须为 null", txt)
        self.assertIn("reqs", txt)
        self.assertIn("anchors", txt)

    def test_call_api_payload_and_reply(self):
        class FakeResponse:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return json.dumps({"choices": [{"message": {"content": "OK"}}]}).encode()

        with mock.patch.dict(judge.os.environ, {"OPENAI_API_KEY": "k", "OPENAI_BASE_URL": "https://example.test/v1"}, clear=True):
            with mock.patch("urllib.request.urlopen", return_value=FakeResponse()) as call:
                reply = judge.call_api("sys", ["hello"], "m1", None, False, "t")
        self.assertEqual(reply, "OK")
        req = call.call_args[0][0]
        self.assertTrue(req.full_url.endswith("/chat/completions"))
        body = json.loads(req.data)
        self.assertEqual(body["model"], "m1")
        self.assertEqual(body["messages"][1]["content"], [{"type": "text", "text": "hello"}])


if __name__ == "__main__":
    unittest.main()
