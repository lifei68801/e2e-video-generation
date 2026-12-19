"""清单状态与对外计数的一致性。"""
from __future__ import annotations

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


if __name__ == "__main__":
    unittest.main()
