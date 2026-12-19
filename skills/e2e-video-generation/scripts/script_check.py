#!/usr/bin/env python3
"""稿子自查（配音前，不花钱，纯规则）：把一听就像 AI 配音、或事实对不上的地方在配音前找出来。

  script_check.py materials/timing.json [--facts materials/facts.md] [--project 目录]

查：
  标签冒号   「好：……」这类幻灯片写法，念出来是孤零零一个字加停顿
  过短句子   一句只有一两个字（「好。」），配音会念成单独一个字
  像应答     「好的，……」开头，念出来像在答应一声
  符号       → ← / ~ | × 括号 等，TTS 要么跳过、要么念成怪声
  多音字     调 行 重 差 长 处 还 降 种 数 这类，列出上下文，确认读音（不对就在 say 里换同音字）
  英文       列出全部英文词，配音前先单独听一遍
  开场       第一句从 0 秒开始、前 15 秒不自我介绍（06 A02 / A03，短语表见 series.json）
  数字       口播里的每个阿拉伯数字能在 facts.md 里找到（06 A01 的字面版：只查「出现过没有」，不查对不对）
✗ 影响退出码，△ 要自己看一眼。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import Report, find_project, load_series  # noqa: E402

HAN = re.compile(r"[一-鿿]")
MARK = re.compile(r"<#([\d.]+)#>")
PUNCT = "，。！？；：、,.!?;:"
POLY = {"调": "tiáo（调整、调参）/ diào（调用、音调）", "行": "xíng（可行、并行）/ háng（一行、行业）", "差": "chā（残差、差值）/ chà（还差）",
        "重": "zhòng（重要）/ chóng（重复、重新）", "长": "cháng（长度）/ zhǎng（增长）", "处": "chǔ（处理）/ chù（好处）",
        "种": "zhǒng（一种）/ zhòng（种植）", "降": "jiàng（下降）/ xiáng（投降）", "数": "shù（数据）/ shǔ（数一数）", "还": "hái（还是）/ huán（还原）"}
COMMON_OK = {"还": "还是|还有|还要|还没|还能|还在|还会|还得|还把", "重": "重要|严重|权重|重点|重量", "处": "处理|好处|之处",
             "种": "一种|多种|几种|这种|那种|种类|各种", "降": "下降|降低|降噪|降到", "数": "数据|数字|参数|数量|函数|个数|倍数|分数|步数|数值",
             "长": "长度|很长|太长|变长|时长|长句", "行": "进行|运行|执行|可行|不行|行为|并行|串行|同行"}


def lines_of(d):
    """要查的句子（片尾签名句是配置项，不查读音和英文）。"""
    return [(str(l.get("id", f"{l.get('scene', '?')}#{i}")), l.get("say") or l.get("text", ""), l) for i, l in enumerate(d["lines"]) if l.get("scene") != "outro"]


def check(timing_path, facts_path=None, project=None) -> Report:
    r = Report()
    d = json.loads(Path(timing_path).read_text(encoding="utf-8"))
    cfg = load_series(project) if project else load_series(find_project(Path(timing_path).parent))
    ls = lines_of(d)
    n0 = r.bad
    sound = []
    for lid, s, _ in ls:
        for m in re.finditer(r"(?:^|[。！？；，,\s])([^\s，。！？；：:,]{1,3})[：:]", s):
            sound.append(("✗", "标签冒号", f"{lid}：「{m.group(1)}：」念出来是孤零零的「{m.group(1)}」加停顿，改成完整的口语句子"))
        for sent in re.split(r"[。！？!?]", s):
            if 0 < len(HAN.findall(sent)) <= 2 and not re.search(r"[A-Za-z0-9]", sent):
                sound.append(("✗", "过短句子", f"{lid}：「{sent.strip()}」单独成句，会被念成单独一两个字，并进前后句"))
        for m in re.finditer(r"[→←↑↓/~|×（）()【】\[\]<>]", MARK.sub("", s)):
            sound.append(("✗", "符号", f"{lid}：「{m.group(0)}」TTS 会跳过或念成怪声，改成字"))
        for ch, how in POLY.items():
            for m in re.finditer(ch, s):
                ok = COMMON_OK.get(ch)
                if ok and re.search(ok, s[max(0, m.start() - 3): m.end() + 3]):
                    continue
                sound.append(("△", "多音字", f"{lid}：「{s[max(0, m.start() - 4): m.end() + 4]}」里的「{ch}」{how}，确认读音"))
        for m in re.finditer(r"(?:^|[。！？；，,：:])\s*(好的|好|对|行|嗯|是的|没错|可以)[，,]", MARK.sub("", s)):
            sound.append(("△", "像应答", f"{lid}：「{m.group(1)}，」念出来像在答应一声，改成完整的话"))
    eng = sorted({w for _, s, _ in ls for w in re.findall(r"[A-Za-z][A-Za-z0-9.\-]*", MARK.sub("", s))})
    if eng:
        sound.append(("△", "英文", f"配音前单独听一遍：{'、'.join(eng)}"))
    for sev, kind, msg in sound:
        (r.fail if sev == "✗" else r.warn)("稿子", f"{kind} {msg}")
    if r.bad == n0 and not any(s == "✗" for s, _, _ in sound):
        r.ok("稿子", "没有标签冒号、过短句子、符号问题")
    L = d["lines"]
    if L and L[0]["t"] > 0.05:
        r.fail("A02", f"第一句从 {L[0]['t']} 秒开始，要 ≤ 0.05（第 0 秒就开口）")
    else:
        r.ok("A02", "第一句从 0 秒开始")
    hit = [(l["t"], l["text"], ph) for l in L if l["t"] < 15 and l["scene"] != "outro" for ph in cfg["intro_phrases"] if ph in l["text"]
           and (ph != "今天来讲" or l is L[0])]
    for t, text, ph in hit:
        r.fail("A03", f"前 15 秒不做自我介绍：{t:.1f} 秒「{text}」含「{ph}」")
    if not hit:
        r.ok("A03", "前 15 秒没有自我介绍 / 套话")
    fp = Path(facts_path) if facts_path else (Path(project or find_project(Path(timing_path).parent) or ".") / "materials/facts.md")
    if fp.exists():
        facts = fp.read_text(encoding="utf-8")
        miss = []
        for lid, _, l in ls:
            if l["scene"] == "outro":
                continue
            for num in re.findall(r"\d+(?:\.\d+)?", l["text"]):
                if num not in facts:
                    miss.append(f"{lid}「{num}」")
        if miss:
            r.fail("A01", f"口播里的数字在 facts.md 里找不到：{'、'.join(miss[:8])}（事实表没有的数不上屏；推测要标「推测」）")
        else:
            r.ok("A01", "口播里的数字都能在 facts.md 里找到")
    else:
        r.warn("A01", f"没有 {fp}：数字没法核对出处")
    return r


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("timing")
    ap.add_argument("--facts")
    ap.add_argument("--project")
    a = ap.parse_args()
    rep = check(a.timing, a.facts, a.project)
    rep.show()
    sys.exit(1 if rep.bad else 0)


if __name__ == "__main__":
    main()
