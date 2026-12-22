#!/usr/bin/env python3
"""Build the learning PDF offline from six lessons and reviewed illustrations.

Only the local template contains Typst code. Lesson text is passed as data.
This maintainer tool does not import or run the accelerator.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
from urllib.parse import quote, urlparse

import typst


ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent.parent
FILES = sorted(ROOT.glob("0[1-6]-*.md"))
REVISION = "fcec34fb8e83bf7b663ab5ed0e1e945224dd03fd"
DOC_DATE = "October 28, 2026"
GITHUB = "https://github.com/exploreomni/Data-Model-Accelerator/blob/"
ARTWORK = {
    "assets/workflow.png": "5e020ef282dbe1f9faa9d716c1456972cf899e82f4038587748dd98f907c0c27",
    "assets/billing-pipeline.png": "1d14e27854905730d03dff0493c1e46c72c355173babe32e4d02209b91d62c49",
    "assets/review-route.png": "0bf848618c4d78cefd40cf84a0a7ae86bc19129c8d2b16cb78966523e353512c",
    "assets/omni-wordmark.png": "d712284443cf61f6db7ae9457e7b64f3bbd11fb0706a5a83e2c8fe3648dc43fc",
}
INLINE = re.compile(r"`([^`]+)`|\[([^\]]+)\]\(([^)]+)\)|\*\*([^*]+)\*\*|\*([^*]+)\*")
BLOCK = re.compile(r"^(#|<|\||```|!\[|> |- |\d+\. )")


def destination(target):
    if urlparse(target).scheme in {"https", "http"}:
        return target
    path, _, fragment = target.partition("#")
    resolved = (ROOT / path).resolve()
    if not resolved.is_relative_to(REPO):
        raise ValueError(f"Link escapes repository: {target}")
    if not resolved.exists():
        raise ValueError(f"Missing linked file: {target}")
    if resolved in FILES and not fragment:
        return "#" + resolved.stem
    if resolved == ROOT / "README.md" and not fragment:
        return "#contents"
    revision = "main" if resolved.is_relative_to(ROOT) else REVISION
    return GITHUB + revision + "/" + quote(resolved.relative_to(REPO).as_posix()) + ("#" + fragment if fragment else "")


def inline(text):
    parts, start = [], 0
    for match in INLINE.finditer(text):
        parts.append(text[start:match.start()])
        code, title, target, bold, emphasis = match.groups()
        if code:
            parts.append({"code": code})
        elif title:
            parts.append({"link": destination(target), "body": inline(title)})
        elif bold:
            parts.append({"bold": inline(bold)})
        else:
            parts.extend(inline(emphasis))
        start = match.end()
    return parts + [text[start:]]


def parse_lesson(path):
    lines = path.read_text(encoding="utf-8").splitlines()
    if not lines or not lines[0].startswith("# "):
        raise ValueError(f"Missing lesson title: {path}")
    blocks = []
    i = 1
    while i < len(lines):
        line = lines[i].strip()
        i += 1
        if not line or (line.startswith("[Learning") and " · " in line):
            continue
        if line.startswith(("## ", "### ")):
            marks, text = line.split(" ", 1)
            blocks.append({"heading": inline(text), "level": len(marks)})
        elif line.startswith("```"):
            start = i
            while i < len(lines) and not lines[i].startswith("```"):
                i += 1
            if i == len(lines):
                raise ValueError(f"Unclosed code fence: {path}")
            blocks.append({"code": lines[start:i]})
            i += 1
        elif line.startswith("!["):
            image = re.fullmatch(r"!\[([^\]]+)\]\(([^)]+)\)", line)
            if not image or image[2] not in ARTWORK:
                raise ValueError(f"Unknown illustration: {line}")
            blocks.append({"image": image[2], "alt": image[1]})
        elif line.startswith("|"):
            rows = []
            i -= 1
            while i < len(lines) and lines[i].strip().startswith("|"):
                cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                if not all(re.fullmatch(r":?-+:?", c) for c in cells):
                    rows.append([inline(c) for c in cells])
                i += 1
            if not rows or any(len(row) != len(rows[0]) for row in rows):
                raise ValueError(f"Invalid table: {path}")
            blocks.append({"table": rows})
        elif line.startswith(("<", "#")):
            raise ValueError(f"Unsupported Markdown block: {path.name}: {line}")
        elif bullet := re.match(r"^(?:- |(\d+\.) )(.+)", line):
            blocks.append({"bullet": bullet[1] or "•", "body": inline(bullet[2])})
        elif line.startswith("> "):
            blocks.append({"quote": inline(line[2:])})
        else:
            text = [line]
            while i < len(lines) and lines[i].strip() and not BLOCK.match(lines[i].strip()):
                text.append(lines[i].strip())
                i += 1
            key = "caption" if line.startswith("*") and not line.startswith("**") else "body"
            blocks.append({key: inline(" ".join(text))})
    return {"id": path.stem, "title": lines[0][2:], "blocks": blocks}


def build_pdf():
    if typst.__version__ != "0.15.2":
        raise ValueError("Use the reviewed compiler in requirements-build.txt.")
    if [f.name[:2] for f in FILES] != [f"0{i}" for i in range(1, 7)]:
        raise ValueError("Expected six numbered lessons")
    for name, expected in ARTWORK.items():
        if hashlib.sha256((ROOT / name).read_bytes()).hexdigest() != expected:
            raise ValueError(f"Changed illustration requires review: {name}")
    inputs = {"lessons": json.dumps([parse_lesson(f) for f in FILES]),
              "revision": REVISION[:7], "checked": DOC_DATE}
    fonts = typst.Fonts(include_system_fonts=False, include_embedded_fonts=False,
                        font_paths=[ROOT / "assets" / "fonts"])
    pdf, warnings = typst.compile_with_warnings(
        ROOT / "guide.typ", root=ROOT, font_paths=fonts, sys_inputs=inputs, timestamp=0)
    if warnings:
        raise ValueError("\n".join(w.diagnostic for w in warnings))
    return pdf


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Compare with the checked-in guide without writing.")
    args = parser.parse_args()
    path = ROOT / "data-model-accelerator-guide.pdf"
    data = build_pdf()
    if args.check:
        if not path.is_file() or path.read_bytes() != data:
            raise SystemExit(f"Outdated training artifact: {path.name}. Rebuild and visually review.")
    else:
        path.write_bytes(data)
    print(("Verified" if args.check else "Built") + " the training PDF with reviewed illustrations.")


if __name__ == "__main__":
    main()
