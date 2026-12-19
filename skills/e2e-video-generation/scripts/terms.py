#!/usr/bin/env python3
"""配音发音 + 用词表（terms.json）的套用和检查。

  terms.py materials/timing.json [--fix]

配音之前就能查（不花钱）：
  禁用词    稿子里出现了 ban 里的词（表里写了应该怎么说）
  没换音    说法里还有 poly 里的搭配（一行 → 一航）、spell 里的缩写没拆开（GPU → G P U）
  年份      「CVPR 2026」「2026 年」逐位念（二零二六），不念成「两千零二十六」——apply() 自动处理
  停顿标记  <#x#> 超过 0.3 秒（只有 MiniMax 认这个标记；句中停顿过长听着拖）
--fix 把 poly / spell 写进每句的 say（字幕 text 不动）。vk voice 合成前会自动套用，所以忘了 --fix 也不会读错。
有 ✗ 退出码为 1。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

TABLE = Path(__file__).with_name("terms.json")
MARK = re.compile(r"<#([\d.]+)#>")
DIGITS = "零一二三四五六七八九"
VENUES = "CVPR|ICCV|ECCV|NeurIPS|NIPS|ICLR|ICML|AAAI|IJCAI|ACL|EMNLP|NAACL|SIGGRAPH|KDD|arXiv"
VENUE_YEAR = re.compile(rf"(?<![A-Za-z])({VENUES})(\s?)((?:19|20)\d\d)(?!\d)")
YEAR_NIAN = re.compile(r"(?<![\d.])((?:19|20)\d\d)(?=\s*年)")


def table(path=None):
    t = json.loads(Path(path or TABLE).read_text(encoding="utf-8"))
    return {k: {a: b for a, b in v.items() if not a.startswith("_")} for k, v in t.items() if not k.startswith("_")}


def years(text):
    say = lambda y: "".join(DIGITS[int(c)] for c in y)
    text = VENUE_YEAR.sub(lambda m: m.group(1) + " " + say(m.group(3)), text)
    return YEAR_NIAN.sub(lambda m: say(m.group(1)), text)


def apply(text, t=None):
    """把发音表套到一句要念的话上。已经换过的不会再换。"""
    t = t or table()
    text = years(text)
    for k in ("names", "poly"):
        for a, b in sorted(t.get(k, {}).items(), key=lambda x: -len(x[0])):
            text = text.replace(a, b)
    for a, b in sorted(t.get("spell", {}).items(), key=lambda x: -len(x[0])):
        text = re.sub(rf"(?<![A-Za-z]){re.escape(a)}(?![A-Za-z]){{1}}", b, text)
    return text


def lines_of(script: Path):
    d = json.loads(script.read_text(encoding="utf-8"))
    out = []
    for i, l in enumerate(d.get("lines", [])):
        out.append((l.get("id") or f"{l.get('scene', '?')}#{i}", l.get("text", ""), l.get("say") or l.get("tts") or l.get("text", "")))
    return d, out


def issues(script: Path, t=None):
    t = t or table()
    _, ls = lines_of(script)
    out = []
    for lid, text, say in ls:
        for w, good in t.get("ban", {}).items():
            if w in text or w in say:
                out.append(("✗", "禁用词", f"{lid}「{w}」→ 说「{good}」（text 和 say 都要改）"))
        if apply(say, t) != say:
            hit = sorted({a for a in t.get("poly", {}) if a in say} |
                         {a for a in t.get("spell", {}) if re.search(rf"(?<![A-Za-z]){re.escape(a)}(?![A-Za-z])", say)})
            if hit:
                out.append(("△", "没换音", f"{lid}「{'、'.join(hit)}」还没按发音表改（vk voice 合成时会自动套用，字幕不受影响）"))
        long_marks = [float(x) for x in MARK.findall(say) if float(x) > 0.3]
        if long_marks:
            out.append(("✗", "停顿标记过长", f"{lid} 句中停顿 {long_marks} 秒：句中最多 0.3；要停久一点改稿子的句间间隔"))
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("script")
    ap.add_argument("--fix", action="store_true")
    a = ap.parse_args()
    s = Path(a.script)
    if a.fix:
        d, ls = lines_of(s)
        n = 0
        t = table()
        for l, (_, _, say) in zip(d["lines"], ls):
            new = apply(say, t)
            if new != say:
                l["say"] = new
                n += 1
        s.write_text(json.dumps(d, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"改了 {n} 句的 say")
    found = issues(s)
    for sev, kind, msg in found:
        print(f"{sev} {kind}：{msg}")
    if not found:
        print("✓ 发音表和用词都对上了")
    sys.exit(1 if any(x[0] == "✗" for x in found) else 0)


if __name__ == "__main__":
    main()
