"""网页、单片工作台和一致性检查共用的交付目录。仅取现有文件，不把渲染母版当交付。"""
from __future__ import annotations

import re
from pathlib import Path

VIDEO = {".mp4", ".mov", ".webm", ".m4v"}
IMAGE = {".png", ".jpg", ".jpeg", ".webp"}


def files(project, folders, extensions):
    for folder in folders:
        d = project / folder
        if not d.is_dir() or not d.resolve().is_relative_to(project.resolve()):
            continue
        for item in sorted(d.iterdir()):
            if item.suffix.lower() in extensions and not item.is_symlink() and item.is_file() and not item.name.startswith("."):
                yield item


def films(project: Path):
    outputs, other = [], []
    for path in files(project, ("deliver", "deliver/成片", "out", "renders/成片", "renders", "renders/中间文件"), VIDEO):
        folder = path.parent.relative_to(project).as_posix()
        if folder == "renders/中间文件" or (folder == "renders" and not re.search(
                r"(^|[_ -])final($|[_ -])|定稿|成片", path.stem, re.I)):
            other.append(path)
        else:
            outputs.append(path)
    for group in (outputs, other):
        group.sort(key=lambda x: x.stat().st_mtime_ns, reverse=True)
    return outputs, other


def covers(project: Path):
    options = list(files(project, ("cover", "covers", "deliver", "renders"), IMAGE))
    named = [p for p in options if re.search(r"cover|封面|[34][x×_比-][34]|横版|竖版", p.name, re.I)]
    return sorted(named or [p for p in options if p.parent.name in ("cover", "covers")],
                  key=lambda p: ("定稿" not in p.name, p.name))


def caption(project: Path):
    return next((project / rel for rel in ("deliver/上传版.md", "上传版.md", "文案.md", "COPY.md", "renders/文案.md",
                                         "renders/copy.md") if (project / rel).is_file()), None)
