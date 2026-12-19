"""QA 中可离线测试的纯计算：交接闪候选、过短场景与重渲染帧差区间。不跑 ffmpeg。"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "skills/e2e-video-generation/scripts"
sys.path[:0] = [str(SCRIPTS)]
import qa  # noqa: E402


class FlashCandidateTests(unittest.TestCase):
    def test_static_frames_have_no_candidates(self):
        frames = np.full((12, 9, 16), 128, dtype=np.float32)
        self.assertEqual(qa.flash_candidates(frames), [])

    def test_near_black_frame_is_listed(self):
        frames = np.full((12, 9, 16), 128, dtype=np.float32)
        frames[6] = 20
        found = [c for c in qa.flash_candidates(frames) if c[1] == "亮度近黑"]
        self.assertEqual([round(c[0], 2) for c in found], [0.6])

    def test_near_white_frame_is_listed(self):
        frames = np.full((12, 9, 16), 128, dtype=np.float32)
        frames[6] = 255
        found = [c for c in qa.flash_candidates(frames) if c[1] == "亮度近白"]
        self.assertEqual([round(c[0], 2) for c in found], [0.6])

    def test_same_luma_frame_change_is_a_diff_spike(self):
        yy, xx = np.indices((9, 16))
        checker = ((yy + xx) % 2 * 255).astype(np.float32)
        frames = np.full((12, 9, 16), 128, dtype=np.float32)
        frames[6] = checker
        found = [c for c in qa.flash_candidates(frames) if c[1] == "帧差尖峰"]
        self.assertEqual([round(c[0], 2) for c in found], [0.55, 0.65])

    def test_candidates_are_sorted(self):
        frames = np.full((12, 9, 16), 128, dtype=np.float32)
        frames[4] = 20
        frames[8] = 255
        times = [c[0] for c in qa.flash_candidates(frames)]
        self.assertEqual(times, sorted(times))

    def test_short_scenes_only_below_limit(self):
        timing = {"scenes": [
            {"id": "a", "t0": 0, "dur": 1.49},
            {"id": "b", "t0": 1.49, "dur": 1.5},
            {"id": "c", "t0": 3, "dur": 2.0},
        ]}
        self.assertEqual(qa.short_scenes(timing), [("a", 0.0, 1.49)])


class FrameDiffTests(unittest.TestCase):
    def test_identical_hashes_have_no_runs(self):
        self.assertEqual(qa.frame_diff_runs(["a", "b", "c"], ["a", "b", "c"]), [])

    def test_contiguous_differences_form_one_run(self):
        self.assertEqual(qa.frame_diff_runs(["a", "b", "c", "d"], ["a", "x", "y", "d"]), [(1, 3)])

    def test_separate_differences_form_multiple_runs(self):
        self.assertEqual(qa.frame_diff_runs(["a", "b", "c", "d"], ["x", "b", "y", "z"]), [(0, 1), (2, 4)])

    def test_all_frames_different(self):
        self.assertEqual(qa.frame_diff_runs(["a", "b"], ["x", "y"]), [(0, 2)])

    def test_length_mismatch_is_not_comparable(self):
        self.assertIsNone(qa.frame_diff_runs(["a", "b"], ["a"]))


def _write(root, name, text):
    p = root / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


class CopyCheckTests(unittest.TestCase):
    def test_visible_text_skips_head_script_and_style(self):
        html = (
            "<html><head><title>TODO</title><style>.x{content:'TODO'}</style></head>"
            "<body><script>var x='TODO';</script><div>正文</div></body></html>"
        )
        self.assertEqual([t for _, t in qa.visible_text(html)], ["正文"])

    def test_check_copy_flags_placeholders_smallprint_and_links(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            _write(p, "index.html", "<div>TODO</div><div>出处</div><div>https://x.test</div>")
            r = qa.Report()
            qa.check_copy(r, p)
            status = {c: s for s, c, _ in r.items}
            self.assertEqual(status["A08"], "✗")
            self.assertEqual(status["A09"], "△")
            self.assertEqual(status["A13"], "✗")

    def test_check_copy_ignores_captions_file(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            _write(p, "index.html", "<div>今日增长</div>")
            _write(p, "compositions/captions.html", "<div>TODO 待补</div>")
            r = qa.Report()
            qa.check_copy(r, p)
            self.assertNotIn("A08", [c for s, c, _ in r.items if s == "✗"])

    def test_check_copy_passes_clean_text(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            _write(p, "index.html", "<div>今日增长</div>")
            r = qa.Report()
            qa.check_copy(r, p)
            self.assertEqual({c for s, c, _ in r.items if s == "✓"}, {"A08", "A09", "A13"})


class TransitionCheckTests(unittest.TestCase):
    def test_transition_kind_normalizes_and_rejects_unknown(self):
        self.assertEqual(qa.transition_kind("push-up"), "push")
        self.assertEqual(qa.transition_kind("wipe-left"), "wipe")
        self.assertEqual(qa.transition_kind(" fade "), "fade")
        self.assertEqual(qa.transition_kind("cut"), "cut")
        self.assertIsNone(qa.transition_kind("spin"))

    def test_page_transitions_skip_first_and_list_missing(self):
        html = (
            '<div id="root"><div class="plate" id="p1"></div>'
            '<div class="plate" id="p2" data-transition="push-up"></div>'
            '<div class="plate" id="p3"></div></div>'
        )
        counted, missing = qa.page_transitions(html)
        self.assertEqual(counted, [("p2", "push-up")])
        self.assertEqual(missing, ["p3"])

    def test_transition_facts_counts_pages_and_overlap(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            _write(p, "index.html",
                   '<div class="clip" data-scene="a" data-composition-src="compositions/a.html" '
                   'data-start="0" data-duration="2"></div>'
                   '<div class="clip" data-scene="b" data-composition-src="compositions/b.html" '
                   'data-start="1.5" data-duration="2"></div>')
            _write(p, "compositions/a.html",
                   '<div id="root" data-transition="fade"><div class="plate" id="a1"></div>'
                   '<div class="plate" id="a2" data-transition="push-up"></div></div>')
            _write(p, "compositions/b.html",
                   '<div id="root" data-transition="wipe-left"><div class="plate" id="b1"></div>'
                   '<div class="plate" id="b2" data-transition="wipe-right"></div></div>')
            facts = qa.transition_facts(p, {"scene_overlap": 0.45})
            self.assertEqual(facts["counts"], qa.Counter({"push": 1, "wipe": 2}))
            self.assertEqual(facts["missing_pages"], [])
            self.assertEqual(facts["unknown"], [])

    def test_overlap_scene_with_default_falls_back_to_fade(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            _write(p, "index.html",
                   '<div class="clip" data-scene="a" data-start="0" data-duration="2"></div>'
                   '<div class="clip" data-scene="b" data-start="1.5" data-duration="2"></div>')
            _write(p, "compositions/a.html", '<div id="root"><div class="plate" id="p1"></div></div>')
            _write(p, "compositions/b.html",
                   '<div id="root"><div class="plate" id="p1"></div>'
                   '<script>EVGMotion.sceneIn(tl, "#root", S)</script></div>')
            facts = qa.transition_facts(p, {"scene_overlap": 0})
            self.assertEqual(facts["counts"], qa.Counter({"fade": 1}))

    def test_check_transitions_warns_on_all_fade(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            _write(p, "index.html",
                   '<div class="clip" data-scene="a" data-start="0" data-duration="2"></div>')
            _write(p, "compositions/a.html",
                   '<div id="root"><div class="plate" id="p1"></div>'
                   '<div class="plate" id="p2" data-transition="fade"></div></div>')
            r = qa.Report()
            qa.check_transitions(r, p, {"scene_overlap": 0})
            self.assertEqual({(s, c) for s, c, _ in r.items}, {("△", "A15"), ("△", "A16")})


class NumberCheckTests(unittest.TestCase):
    def test_page_numbers_normalize_commas_and_decimals(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            _write(p, "index.html", "<div>1,200 个，2.0 倍，10%</div>")
            self.assertEqual(qa.page_numbers([p / "index.html"]), {"1200", "2", "10"})

    def test_page_numbers_skip_page_labels_and_keep_small_decimal(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            _write(p, "index.html", "<div>01 / 06 · 图 13 · METRIC 02 · task-04 · 0.5 秒 · 真实 23%</div>")
            self.assertEqual(qa.page_numbers([p / "index.html"]), {"0.5", "23"})

    def test_check_numbers_warns_when_not_in_facts(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            _write(p, "index.html", "<div>增长 23%，覆盖 10 人</div>")
            _write(p, "materials/facts.md", "增长 23%，覆盖 8 人\n")
            r = qa.Report()
            qa.check_numbers(r, p)
            self.assertEqual([(s, c) for s, c, _ in r.items], [("△", "A01")])
            self.assertIn("10", r.items[0][2])

    def test_check_numbers_passes_when_all_found(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            _write(p, "index.html", "<div>增长 23%，覆盖 10 人</div>")
            _write(p, "materials/facts.md", "增长 23%，覆盖 10 人\n")
            r = qa.Report()
            qa.check_numbers(r, p)
            self.assertEqual({(s, c) for s, c, _ in r.items}, {("✓", "A01")})


class TimelineCheckTests(unittest.TestCase):
    def test_pacing_passes_when_scene_is_long_enough_and_hold_is_visible(self):
        ir = {"scenes": [{
            "id": "a", "dur": 2.0, "end": 2.0,
            "elements": [{"selector": "#last", "full_visible": 1.2}],
            "pages": [{"index": 0, "start": 0.0, "ready": 0.4}],
        }]}
        issues, min_dur, min_hold = qa.pacing_issues(ir)
        self.assertEqual(issues, [])
        self.assertEqual((min_dur, round(min_hold, 2)), (2.0, 0.8))

    def test_pacing_flags_short_scene_and_short_hold(self):
        ir = {"scenes": [
            {"id": "a", "dur": 1.4, "end": 1.4,
             "elements": [{"selector": "#x", "full_visible": 0.5}], "pages": []},
            {"id": "b", "dur": 2.0, "end": 3.4,
             "elements": [{"selector": "第 2 页", "full_visible": 3.2}], "pages": []},
        ]}
        issues, _, _ = qa.pacing_issues(ir)
        self.assertEqual(len(issues), 2)
        self.assertIn("1.40s", issues[0])
        self.assertIn("0.20s", issues[1])

    def test_pacing_does_not_use_old_overlap_extended_host_time(self):
        # 场景 end 来自 timing，而不是 index 里为重叠而延长的 data-duration。
        ir = {"scenes": [{
            "id": "a", "dur": 2.0, "end": 2.0,
            "elements": [{"selector": "#last", "full_visible": 1.8}],
            "pages": [],
        }]}
        issues, _, _ = qa.pacing_issues(ir)
        self.assertEqual(len(issues), 1)
        self.assertIn("0.30s", issues[0])

    def test_pacing_reports_missing_timeline_scene(self):
        issues, _, _ = qa.pacing_issues({"scenes": [{"id": "a", "missing": "timeline"}]})
        self.assertIn("缺少浏览器时间线", issues[0])

    def _annotation_ir(self, kind, samples):
        return {"scenes": [{"id": "a", "annotations": [{
            "type": kind,
            "target_selector": "#t",
            "annot_selector": "#a",
            "samples": samples,
        }]}]}

    def test_arrow_tip_inside_target_passes(self):
        rect = {"x": 100, "y": 100, "w": 200, "h": 80, "right": 300, "bottom": 180}
        tip = {"x": 220, "y": 110}
        ir = self._annotation_ir("arrow", [{"t": 1.0, "visible": True,
                                           "annot": rect, "target": rect, "tip": tip}])
        issues, count = qa.annotation_issues(ir)
        self.assertEqual((issues, count), ([], 1))

    def test_arrow_tip_outside_target_fails(self):
        rect = {"x": 100, "y": 100, "w": 200, "h": 80, "right": 300, "bottom": 180}
        tip = {"x": 500, "y": 110}
        ir = self._annotation_ir("arrow", [{"t": 1.0, "visible": True,
                                           "annot": rect, "target": rect, "tip": tip}])
        issues, _ = qa.annotation_issues(ir)
        self.assertIn("端点不在目标包围盒内", issues[0])

    def test_box_containing_target_and_not_covering_neighbor_passes(self):
        target = {"x": 200, "y": 240, "w": 300, "h": 100, "right": 500, "bottom": 340}
        annot = {"x": 190, "y": 230, "w": 320, "h": 120, "right": 510, "bottom": 350}
        ir = self._annotation_ir("box", [{"t": 1.0, "visible": True,
                                         "annot": annot, "target": target, "peers": []}])
        issues, _ = qa.annotation_issues(ir)
        self.assertEqual(issues, [])

    def test_box_flags_target_outside_and_neighbor_text(self):
        target = {"x": 200, "y": 240, "w": 300, "h": 100, "right": 500, "bottom": 340}
        annot = {"x": 260, "y": 240, "w": 100, "h": 60, "right": 360, "bottom": 300}
        peer = {"selector": "#other", "text": "邻居文字"}
        ir = self._annotation_ir("box", [{"t": 1.0, "visible": True,
                                         "annot": annot, "target": target, "peers": [peer]}])
        issues, _ = qa.annotation_issues(ir)
        self.assertIn("框没有包住目标", issues[0])
        self.assertIn("邻居文字", issues[0])

    def test_fly_lands_inside_and_stays_and_bad_landing_fails(self):
        target = {"x": 200, "y": 240, "w": 300, "h": 100, "right": 500, "bottom": 340}
        inside = {"x": 220, "y": 250, "w": 80, "h": 80, "right": 300, "bottom": 330}
        outside = {"x": 0, "y": 0, "w": 40, "h": 40, "right": 40, "bottom": 40}
        good = self._annotation_ir("fly", [
            {"t": 1.0, "visible": True, "annot": outside, "target": target},
            {"t": 1.5, "visible": True, "annot": inside, "target": target},
            {"t": 2.0, "visible": True, "annot": inside, "target": target},
        ])
        self.assertEqual(qa.annotation_issues(good)[0], [])
        bad = self._annotation_ir("fly", [
            {"t": 1.0, "visible": True, "annot": outside, "target": target},
            {"t": 1.5, "visible": True, "annot": outside, "target": target},
            {"t": 2.0, "visible": True, "annot": outside, "target": target},
        ])
        self.assertIn("飞入元素的落点不在目标内", qa.annotation_issues(bad)[0][0])

    def test_visible_annotation_hidden_at_sample_is_reported(self):
        target = {"x": 200, "y": 240, "w": 300, "h": 100, "right": 500, "bottom": 340}
        ir = self._annotation_ir("arrow", [
            {"t": 1.0, "visible": True, "annot": target, "target": target,
             "tip": {"x": 220, "y": 250}},
            {"t": 1.5, "visible": False, "annot": None, "target": None, "tip": None},
        ])
        issues, _ = qa.annotation_issues(ir)
        self.assertIn("不可见", issues[0])

    def test_check_timeline_warns_without_ir_and_checks_writing(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            r = qa.Report()
            qa.check_timeline(r, p)
            self.assertEqual([(s, c) for s, c, _ in r.items], [("△", "A20"), ("△", "A21")])
            _write(p, "materials/timeline.json", json.dumps({"schema": 1, "scenes": [{
                "id": "a", "t0": 0, "dur": 2.0, "end": 2.0,
                "elements": [{"selector": "#last", "full_visible": 1.2}],
                "pages": [], "annotations": [],
            }]}))
            r = qa.Report()
            qa.check_timeline(r, p)
            self.assertEqual({(s, c) for s, c, _ in r.items}, {("✓", "A20"), ("✓", "A21")})


if __name__ == "__main__":
    unittest.main()
