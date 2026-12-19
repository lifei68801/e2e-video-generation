#!/usr/bin/env python3
"""L2 逐期 rubric：把这一期要讲的要点、可接受的答案和证据写成文件，并做硬校验。

    vk rubric init [项目]    # 新建 materials/rubric.json 骨架
    vk rubric check [项目]   # 校验结构、需求覆盖、证据和 strict

L2 是每期从稿子/事实长出来的定向检查，不是通用的 64 条 L1 验收清单。每条检查
应当能追溯到一条用户需求，或在 rubric 里写明它是额外补充；通过/不通过必须带
证据（时间或句号 + 事实）。strict 规则：没有核心项失败，且至少一条核心项通过。
字段和完整示例见 templates/rubric.example.json。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import Report, load_series  # noqa: E402

SCHEMA = "e2e-video-generation/rubric-v1"
REL = "materials/rubric.json"
VERDICTS = ("pass", "fail", "unknown", "n/a")
PRIORITIES = ("core", "detail")


def template(project) -> dict:
    """给出一个不预填答案的骨架；内容由正在做这期视频的 agent 填写。"""
    cfg = load_series(project)
    title = " ".join(x for x in (cfg.get("name"), cfg.get("episode")) if x).strip()
    return {
        "schema": SCHEMA,
        "version": 1,
        "title": title or "Your Series",
        "requirements": [],
        "items": [],
    }


def init(project) -> Path:
    project = Path(project).resolve()
    if not project.is_dir():
        sys.exit(f"找不到项目目录：{project}")
    path = project / REL
    if path.exists():
        print(f"已存在，未覆盖：{path}")
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(template(project), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"已建：{path}\n下一步：按 templates/rubric.example.json 填 requirements、items，再运行 vk rubric check {project}")
    return path


def _text(value) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _evidence(value) -> list:
    if isinstance(value, str):
        return [value.strip()] if value.strip() else []
    if isinstance(value, list):
        return [x for x in value if isinstance(x, str) and x.strip()]
    return []


def _priority(value, default="core") -> str:
    if value is None:
        return default
    return str(value).strip()


def audit(data) -> tuple[Report, dict]:
    """校验 rubric 数据；返回 (Report, 汇总)。不依赖项目目录。"""
    r = Report()
    summary = {"pass": 0, "fail": 0, "unknown": 0, "n/a": 0, "strict": False, "core": 0, "core_pass": 0}
    if not isinstance(data, dict):
        r.fail("L2-schema", "rubric 顶层必须是 JSON 对象")
        return r, summary
    if data.get("schema") != SCHEMA:
        r.fail("L2-schema", f"schema 必须是 {SCHEMA}")
    if data.get("version") != 1:
        r.fail("L2-schema", "version 必须是 1")
    reqs = data.get("requirements")
    items = data.get("items")
    if not isinstance(reqs, list):
        r.fail("L2-schema", "requirements 必须是数组")
        reqs = []
    if not isinstance(items, list):
        r.fail("L2-schema", "items 必须是数组")
        items = []

    req_ids = set()
    for n, req in enumerate(reqs, 1):
        if not isinstance(req, dict):
            r.fail("L2-schema", f"requirements[{n}] 必须是对象")
            continue
        rid = req.get("id")
        if not _text(rid):
            r.fail("L2-schema", f"requirements[{n}] 缺 id")
            continue
        rid = rid.strip()
        if rid in req_ids:
            r.fail("L2-schema", f"需求 id 重复：{rid}")
        req_ids.add(rid)
        if not _text(req.get("text")):
            r.fail("L2-schema", f"需求 {rid} 缺 text")
        if _priority(req.get("priority")) not in PRIORITIES:
            r.fail("L2-schema", f"需求 {rid} 的 priority 只能是 core/detail")

    item_ids = set()
    used_reqs = set()
    core_evidence_bad = False
    for n, item in enumerate(items, 1):
        if not isinstance(item, dict):
            r.fail("L2-schema", f"items[{n}] 必须是对象")
            continue
        iid = item.get("id")
        if not _text(iid):
            r.fail("L2-schema", f"items[{n}] 缺 id")
            iid = f"#{n}"
        else:
            iid = iid.strip()
            if iid in item_ids:
                r.fail("L2-schema", f"检查项 id 重复：{iid}")
            item_ids.add(iid)
        priority = _priority(item.get("priority"))
        if priority not in PRIORITIES:
            r.fail("L2-schema", f"{iid} 的 priority 只能是 core/detail")
        if not _text(item.get("statement")):
            r.fail("L2-schema", f"{iid} 缺 statement")
        if not _text(item.get("expected")):
            r.fail("L2-schema", f"{iid} 缺 expected")
        req = item.get("requirement")
        if req is not None:
            if not _text(req):
                r.fail("L2-schema", f"{iid} 的 requirement 必须是需求 id 或 null")
            else:
                req = req.strip()
                used_reqs.add(req)
                if req not in req_ids:
                    r.fail("L2-schema", f"{iid} 指向不存在的需求：{req}")
        verdict = item.get("verdict")
        if verdict not in VERDICTS:
            r.fail("L2-schema", f"{iid} 的 verdict 必须是 pass/fail/unknown/n/a，收到 {verdict!r}")
            verdict = "unknown"
        ev = _evidence(item.get("evidence"))
        evidence_ok = verdict not in ("pass", "fail") or bool(ev)
        summary[verdict] += 1
        if priority == "core":
            summary["core"] += 1
            if verdict == "pass" and evidence_ok:
                summary["core_pass"] += 1
        if not evidence_ok:
            r.fail("L2-evidence", f"{iid} 是 {verdict}，必须给出至少一条 evidence（时间/句号 + 事实）")
            if priority == "core":
                core_evidence_bad = True
        if verdict == "unknown" and priority == "core":
            r.warn("L2-unknown", f"核心项 {iid} 尚未判定")
        if not isinstance(item.get("evidence", []), list) and item.get("evidence") is not None:
            r.warn("L2-evidence", f"{iid} 的 evidence 建议用数组")

    for req in reqs:
        if not isinstance(req, dict) or not _text(req.get("id")):
            continue
        rid = req["id"].strip()
        if rid in used_reqs:
            continue
        if _priority(req.get("priority")) == "core":
            r.fail("L2-coverage", f"核心需求 {rid} 没有任何 rubric 检查项覆盖")
        else:
            r.warn("L2-coverage", f"补充需求 {rid} 没有 rubric 检查项覆盖")
    if not items:
        r.fail("L2-schema", "items 为空：至少要有可判定的检查项")
    if not reqs:
        r.warn("L2-coverage", "requirements 为空：无法核对需求覆盖")
    core_fail = [x.get("id", "?") for x in items if isinstance(x, dict) and _priority(x.get("priority")) == "core"
                 and x.get("verdict") == "fail"]
    core_unknown = [x.get("id", "?") for x in items if isinstance(x, dict) and _priority(x.get("priority")) == "core"
                    and x.get("verdict") == "unknown"]
    if core_fail:
        r.fail("L2-core", f"核心项失败：{', '.join(core_fail)}")
    strict = summary["core"] > 0 and summary["core_pass"] > 0 and not core_fail and not core_evidence_bad
    summary["strict"] = strict
    if not strict:
        r.fail("L2-strict", "strict 未通过（要没有核心项失败，且至少一条核心项通过）")
    else:
        r.ok("L2-strict", "strict 通过")
    if core_unknown:
        r.warn("L2-unknown", f"核心项未判定：{len(core_unknown)} 条（strict 不计为失败，但别当已验收）")
    return r, summary


def check(project, require_file=True) -> Report:
    project = Path(project).resolve()
    path = project / REL
    if not path.exists():
        r = Report()
        msg = f"没有 {REL}（L2 逐期 rubric 还没生成）"
        (r.fail if require_file else r.warn)("L2-rubric", msg)
        return r
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as exc:
        r = Report()
        r.fail("L2-schema", f"读不了 {REL}：{exc}")
        return r
    r, summary = audit(data)
    if all(x[0] != "✗" for x in r.items):
        r.ok("L2-rubric", f"{summary['pass']} 通过 / {summary['fail']} 不通过 / {summary['unknown']} 未知 / "
                         f"{summary['n/a']} 不适用；核心 {summary['core_pass']}/{summary['core']} 通过")
    return r


def report(project, require_file=False) -> Report:
    """供 gate 使用的接口：缺文件默认只提醒，要求存在时才算失败。"""
    return check(project, require_file=require_file)


def cmd_init(a):
    init(a.project)
    return 0


def cmd_check(a):
    r = check(a.project, require_file=True)
    r.show()
    return 1 if r.bad else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    p = sp.add_parser("init", help="新建 materials/rubric.json 骨架")
    p.add_argument("project", nargs="?", default=".")
    p.set_defaults(f=cmd_init)
    p = sp.add_parser("check", help="校验 rubric 结构、覆盖、证据与 strict")
    p.add_argument("project", nargs="?", default=".")
    p.set_defaults(f=cmd_check)
    a = ap.parse_args()
    sys.exit(a.f(a))


if __name__ == "__main__":
    main()
