"""跨 composition 的 id 冲突检查。

HyperFrames 出片时会把 data-composition-src 指向的子 composition 内联到同一份
文档里，id 并不按 composition 隔离；预览则把每一幕放在 iframe 里，所以重复 id
在预览里可能看不出来，到了成片里 document.querySelector("#p2") 或 CSS #p2
会命中另一幕的同名元素。这里只检查挂载到 index 上的 composition，未挂载的
示例文件不参与。
"""
from __future__ import annotations

from collections import defaultdict
from html.parser import HTMLParser
from pathlib import Path


class _Scan(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.ids = []
        self.sources = []

    def handle_starttag(self, tag, attrs):
        for name, value in attrs:
            if name == "id" and value:
                self.ids.append((value, self.getpos()[0]))
            elif name == "data-composition-src" and value:
                self.sources.append(value)


def _scan(path):
    p = _Scan()
    p.feed(path.read_text(encoding="utf-8", errors="replace"))
    p.close()
    return p


def _mounted_files(project):
    """index.html 以及它（递归）挂载的 composition；路径限定在项目目录内。"""
    proj = Path(project).resolve()
    index = proj / "index.html"
    if not index.is_file():
        return []
    files, seen, pending = [], set(), [index]
    while pending:
        path = pending.pop(0)
        if path in seen or not path.is_file():
            continue
        seen.add(path)
        files.append(path)
        for src in _scan(path).sources:
            src = src.split("?", 1)[0].split("#", 1)[0]
            if not src or "://" in src:
                continue
            ref = (proj / src).resolve()
            try:
                ref.relative_to(proj)
            except ValueError:
                continue
            if ref.is_file():
                pending.append(ref)
    return files


def duplicate_ids(project) -> dict[str, list[tuple[str, int]]]:
    """返回重复的 id 以及出现位置；位置是 (相对项目根的路径, 行号)。"""
    proj = Path(project).resolve()
    found = defaultdict(list)
    for path in _mounted_files(proj):
        rel = path.relative_to(proj).as_posix()
        for value, line in _scan(path).ids:
            found[value].append((rel, line))
    return {key: found[key] for key in sorted(found) if len(found[key]) > 1}


def format_issues(duplicates) -> str:
    lines = [
        "无法继续：跨 composition 出现重复 id。HyperFrames 出片时会把子 composition 内联到同一文档，id 不隔离。",
        "给每一幕的 id 加幕前缀（如 s-busywork-root、s-busywork-p1），并同步 CSS / JS / data-target：",
    ]
    for value, places in duplicates.items():
        where = "、".join(f"{path}:{line}" for path, line in places)
        lines.append(f"  - “{value}”：{where}")
    lines.append("预览是 iframe 隔离的，页面上可能看不出来；改完再重新运行 vk preview / vk render。")
    return "\n".join(lines)
