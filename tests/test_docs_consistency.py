"""清单状态与对外计数的一致性。"""
from __future__ import annotations

import json
import re
import unittest
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills/e2e-video-generation"


class DocsConsistency(unittest.TestCase):
    def test_checklist_counts_match_published_numbers(self):
        checklist = (SKILL / "references/06-checklist.md").read_text(encoding="utf-8")
        rows = re.findall(r"^\|\s*(A\d{2})\s*\|.*?【(已有|部分|待实现)】", checklist, re.M)
        self.assertEqual(len(rows), 40)
        counts = Counter(state for _, state in rows)
        self.assertEqual(sum(counts.values()), 40)

        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertRegex(
            readme,
            rf"40 项，{counts['已有']} 项已能跑、{counts['部分']} 项部分能跑",
        )
        self.assertRegex(
            readme,
            rf"其中 {counts['已有']} 条已经能跑、{counts['部分']} 条部分能跑，"
            rf"{counts['待实现']} 条",
        )

        docs = (ROOT / "docs/index.html").read_text(encoding="utf-8")
        self.assertIn(
            f"程序检查<em>40 项：{counts['已有']} 项已能跑，{counts['部分']} 项部分</em>",
            docs,
        )
        self.assertIn(
            f"其中 {counts['已有']} 条已经能跑、{counts['部分']} 条部分能跑，"
            f"{counts['待实现']} 条",
            docs,
        )

    def test_docs_show_current_seven_steps(self):
        zh = (ROOT / "docs/index.html").read_text(encoding="utf-8")
        for step in ("收集素材", "写文案", "定风格", "分镜", "动效", "封面", "渲染"):
            self.assertIn(f"<h4>{step}</h4>", zh)
        for old in ("选题判断", "审稿定主线", "观众试映", "开头动效", "整片动效", "配音出片"):
            self.assertNotIn(f"<h4>{old}</h4>", zh)

        en = (ROOT / "docs/en/index.html").read_text(encoding="utf-8")
        for step in ("Materials", "Script", "Style", "Storyboard", "Motion", "Cover", "Render"):
            self.assertIn(f"<h4>{step}</h4>", en)
        for old in ("Topic", "Test screening", "Opening", "Full motion"):
            self.assertNotIn(f"<h4>{old}</h4>", en)

    def test_hyperframes_default_matches_package_json(self):
        package = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))
        common = (SKILL / "scripts/common.py").read_text(encoding="utf-8")
        match = re.search(
            r'HF_VERSION = os\.environ\.get\("EVG_HYPERFRAMES_VERSION", "([^"]+)"\)',
            common,
        )
        self.assertIsNotNone(match)
        self.assertEqual(package["devDependencies"]["hyperframes"], match.group(1))


if __name__ == "__main__":
    unittest.main()
