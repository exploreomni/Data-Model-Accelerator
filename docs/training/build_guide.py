#!/usr/bin/env python3
"""Build the learning PDF offline from six lessons and reviewed illustrations.

Fixed pages, links and illustrations built only from the checked-in assets.
This maintainer tool does not import or run the accelerator.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import struct
import zlib
from pathlib import Path
import re
from urllib.parse import quote, urlparse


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
            blocks.append({"heading": text, "level": len(marks)})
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


FONTS = {
    "CalSans-Regular": ("CalSans-Latin-400.ttf", "b55de3500e2da50cd711da0d22d1ef43497be15769c30a777d79e95600054e02"),
    "IBMPlexSans-Regular": ("IBMPlexSans-Latin-400.ttf", "1872782504203650410eedd72d31279037355ff21e41336186b862dec220ca82"),
    "IBMPlexSans-Medium": ("IBMPlexSans-Latin-500.ttf", "889f205822a13e73deb4f99026021bed1503d289acf1c6f4f8b374586544f4c6"),
    "IBMPlexMono-Medium": ("IBMPlexMono-Latin-500.ttf", "4286ad15381bdde8da98fe92f0f7f209b32d94d2d9dea9b48143441cb869376f"),
}
DISPLAY, BODY, MEDIUM, MONO = FONTS
INK, DEEP, WHITE, PINK = ".133 .016 .067", ".302 .071 .173", ".988 .988 .969", "1 .373 .635"
# The six short lessons each have two fixed pages. Start the second at this heading.
SECOND_PAGE = ("What it helps you do", "Keep the whole migration visible", "Understand what one row means",
               "Find files without the page", "Gemini CLI", "What should happen next")


def asset(path, expected):
    file = ROOT / path
    if file.resolve() != file:
        raise ValueError(f"Expected a local asset: {path}")
    data = file.read_bytes()
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError(f"Changed asset requires review: {path}")
    return data


def dictionary(**fields):
    from pypdf.generic import DictionaryObject, NameObject, NumberObject
    result = DictionaryObject()
    for key, value in fields.items():
        if isinstance(value, str):
            value = NameObject("/" + value)
        elif isinstance(value, int):
            value = NumberObject(value)
        result[NameObject("/" + key)] = value
    return result


def stream(writer, data, **fields):
    from pypdf.generic import StreamObject
    obj = StreamObject()
    obj.set_data(data)
    obj.update(dictionary(**fields))
    return writer._add_object(obj)


def embed_font(writer, name):
    """Read only the reviewed Latin fonts' format-4 cmap and 1000-unit advances."""
    from pypdf.generic import ArrayObject, NumberObject
    filename, digest = FONTS[name]
    data = asset("assets/fonts/" + filename, digest)

    def u16(offset):
        return struct.unpack_from(">H", data, offset)[0]

    tables = {data[i:i+4]: struct.unpack_from(">I", data, i+8)[0] for i in range(12, 12 + 16*u16(4), 16)}
    head, hhea = tables[b"head"], tables[b"hhea"]
    cmap = tables[b"cmap"] + struct.unpack_from(">I", data, tables[b"cmap"] + 16)[0]
    if u16(head+18) != 1000 or u16(cmap) != 4:
        raise ValueError("Unexpected guide font metrics")
    span = u16(cmap+6)
    widths = [0] * 256
    for i in range(cmap+14, cmap+14+span, 2):
        start, end = u16(i+span+2), u16(i)
        delta, index = u16(i+2*span+2), i+3*span+2
        for point in range(start, end+1):
            encoded = chr(point).encode("cp1252", errors="ignore")
            if not encoded or encoded[0] < 32:
                continue
            glyph = point if not u16(index) else u16(index+u16(index)+2*(point-start))
            advance = min((glyph+delta) % 65536, u16(hhea+34)-1)
            widths[encoded[0]] = u16(tables[b"hmtx"] + 4*advance)
    descriptor = dictionary(
        Type="FontDescriptor", FontName=name, FontFile2=stream(writer, data, Length1=len(data)),
        Flags=33 if name == MONO else 32, ItalicAngle=0, CapHeight=u16(tables[b"OS/2"]+88),
        Ascent=u16(hhea+4), Descent=struct.unpack_from(">h", data, hhea+6)[0],
        StemV=85, FontBBox=ArrayObject(map(NumberObject, struct.unpack_from(">hhhh", data, head+36))))
    font = dictionary(Type="Font", Subtype="TrueType", BaseFont=name, Encoding="WinAnsiEncoding",
                      FirstChar=32, LastChar=255, Widths=ArrayObject(map(NumberObject, widths[32:])),
                      FontDescriptor=writer._add_object(descriptor))
    return writer._add_object(font), widths


def embed_png(writer, path):
    """Copy the pinned PNGs' compressed rows directly. Only the indexed logo needs a mask."""
    data = asset(path, ARTWORK[path])
    width, height = struct.unpack_from(">II", data, 16)
    chunks = {}
    pos = 8
    while pos < len(data):
        size, tag = struct.unpack_from(">I4s", data, pos)
        chunks.setdefault(tag, bytearray()).extend(data[pos+8:pos+8+size])
        pos += size+12
    pixels = bytes(chunks[b"IDAT"])
    image = dict(Type="XObject", Subtype="Image", Width=width, Height=height, BitsPerComponent=8)
    if b"PLTE" in chunks:
        # The approved wordmark has filter 0 and one palette index per pixel.
        rows = zlib.decompress(pixels)
        if any(rows[::width+1]):
            raise ValueError("Unexpected wordmark filter")
        indices = b"".join(rows[i+1:i+width+1] for i in range(0, len(rows), width+1))
        palette = chunks[b"PLTE"]
        opacity = bytes(chunks[b"tRNS"]).ljust(256, b"\xff")
        image["SMask"] = stream(writer, indices.translate(opacity), ColorSpace="DeviceGray", **image)
        pixels = b"".join(palette[i*3:i*3+3] for i in indices)
    else:
        image.update(Filter="FlateDecode", DecodeParms=dictionary(Predictor=15, Colors=3, Columns=width))
    return stream(writer, pixels, ColorSpace="DeviceRGB", **image), height / width


def runs(parts, size, face=BODY, url=None):
    for part in parts:
        if isinstance(part, str):
            yield part, size, face, url
        elif "bold" in part:
            yield from runs(part["bold"], size, MEDIUM, url)
        elif "code" in part:
            yield part["code"], 9, MONO, url
        else:
            yield from runs(part["body"], size, face, part["link"])


class Guide:
    """Letter pages with a fixed 504-point text column. All source text is encoded as PDF hex."""

    def __init__(self, lessons):
        from pypdf import PdfWriter
        self.writer = PdfWriter()
        self.writer.add_metadata({"/Title": "Data Model Accelerator — Learning Guide", "/Author": "Omni"})
        self.lessons = lessons
        fonts, self.widths = {}, {}
        for face in FONTS:
            fonts[face], self.widths[face] = embed_font(self.writer, face)
        self.images = {path: embed_png(self.writer, path) for path in ARTWORK}
        images = {Path(path).stem: obj for path, (obj, _) in self.images.items()}
        self.resources = dictionary(Font=dictionary(**fonts), XObject=dictionary(**images))
        self.targets = {"#contents": 1, **{"#"+item["id"]: 2+2*i for i, item in enumerate(lessons)}}
        self.pages = [self.writer.add_blank_page(width=612, height=792) for _ in range(14)]
        self.index = -1

    def fill(self, x, y, width, height, color):
        self.ops.append(f"{color} rg {x} {y} {width:.3f} {height:.3f} re f")

    def width(self, text, size, face):
        advances = [self.widths[face][c] for c in text.encode("cp1252")]
        if 0 in advances:
            raise ValueError(f"Missing glyph in {face}")
        return sum(advances)*size/1000

    def put(self, x, y, text, size, face=BODY, url=None, color=INK):
        width = self.width(text, size, face)
        if x+width > 558.01:
            raise ValueError(f"Wrap text for print on page {self.index+1}")
        if url:
            from pypdf.annotations import Link
            color = DEEP
            self.fill(x, y-1.6, width, .6, color)
            target = {"target_page_index": self.targets[url]} if url.startswith("#") else {"url": url}
            self.writer.add_annotation(self.index, Link(rect=(x, y-3, x+width, y+size), **target))
        self.ops.append(f"{color} rg BT /{face} {size} Tf {x:.3f} {y:.3f} Td <{text.encode('cp1252').hex()}> Tj ET")
        return x+width

    def image(self, path, width):
        height = width*self.images[path][1]
        self.y -= height
        self.ops.append(f"q {width} 0 0 {height:.3f} 54 {self.y:.3f} cm /{Path(path).stem} Do Q")

    def page(self, title=None):
        if self.index >= 0:
            if self.y < 46:
                raise ValueError(f"Review layout on page {self.index+1} ({self.y:.1f}pt remaining)")
            from pypdf.generic import NameObject
            page = self.pages[self.index]
            page[NameObject("/Contents")] = stream(self.writer, "\n".join(self.ops).encode("ascii"))
            page[NameObject("/Resources")] = self.resources
        self.index += 1
        if self.index == len(self.pages):
            return
        self.ops = []
        self.fill(0, 0, 612, 792, WHITE)
        self.put(54, 29, "DRAFT · SE/AE review required before customer use", 8, MONO)
        self.put(547, 29, str(self.index+1), 8, MONO)
        if self.index:
            self.put(54, 757, "DATA MODEL ACCELERATOR / LEARNING GUIDE", 8, MONO)
        self.y = 728
        if title:
            self.writer.add_outline_item(title=title, page_number=self.index)
            self.put(54, 705, title, 27, DISPLAY)
            self.y = 688

    def lines(self, parts, size, width=504, face=BODY):
        # Keep adjacent text, punctuation and inline styles together until a space.
        words = [[]]
        for value, pt, style, url in runs(parts, size, face):
            for token in re.findall(r"\S+|\s+", value):
                if token.isspace():
                    words.append([])
                else:
                    words[-1].append((token, pt, style, url))
        result, used = [[]], 0
        space = self.width(" ", size, face)
        for word in filter(bool, words):
            length = sum(self.width(*w[:3]) for w in word)
            if length > width:
                raise ValueError(f"Word exceeds column on page {self.index+1}")
            if used and used+space+length > width:
                result.append([])
                used = 0
            if used:
                previous_url = result[-1][-1][-1]
                word.insert(0, (" ", size, face, previous_url if previous_url == word[0][-1] else None))
                used += space
            for text, pt, style, url in word:
                line = result[-1]
                if line and line[-1][1:] == (pt, style, url):
                    text = line.pop()[0]+text
                line.append((text, pt, style, url))
            used += length
        return result

    def draw_lines(self, lines, x, top, leading, color):
        for row, line in enumerate(lines):
            cursor = x
            for item in line:
                cursor = self.put(cursor, top-leading*(row+1)+3, *item, color=color)

    def paragraph(self, parts, size=10.5, indent=0, color=INK, after=5):
        lines = self.lines(parts, size, 504-indent)
        self.draw_lines(lines, 54+indent, self.y, size+3, color)
        self.y -= len(lines)*(size+3)+after

    def table(self, rows):
        widths = {2: (190, 314), 3: (155, 180, 169), 4: (100, 162, 120, 122)}[len(rows[0])]
        for i, row in enumerate(rows):
            cells = [self.lines(cell, 10, w-18, BODY if i else MEDIUM) for w, cell in zip(widths, row)]
            height = 12.5*max(map(len, cells))+11
            if not i:
                self.fill(54, self.y-height, 504, height, DEEP)
            x = 63
            for width, lines in zip(widths, cells):
                self.draw_lines(lines, x, self.y-5, 12.5, INK if i else WHITE)
                x += width
            self.y -= height
            self.fill(54, self.y, 504, .35, DEEP)
        self.y -= 8

    def block(self, b):
        if "heading" in b:
            size = 16 if b["level"] == 2 else 12.5
            self.y -= size + (5 if self.y < 728 else 0)
            self.put(54, self.y, b["heading"], size, MEDIUM)
            self.y -= 8
        elif "image" in b:
            self.image(b["image"], 504)
            self.y -= 5
        elif "code" in b:
            self.fill(54, self.y-11*len(b["code"])-12, 504, 11*len(b["code"])+12, ".96 .94 .93")
            self.y -= 4
            for line in b["code"]:
                self.y -= 11
                self.put(64, self.y, line, 8.4, MONO)
            self.y -= 14
        elif "table" in b:
            self.table(b["table"])
        elif "quote" in b:
            self.paragraph(b["quote"], indent=14, color=DEEP)
        elif "caption" in b:
            self.paragraph(b["caption"], size=9, color=DEEP, after=8)
        elif "bullet" in b:
            self.put(54, self.y-10.5, b["bullet"], 10.5)
            self.paragraph(b["body"], indent=15, after=3)
        else:
            self.paragraph(b["body"])

    def build(self):
        self.page()
        self.fill(0, 594, 612, 198, PINK)
        self.image("assets/omni-wordmark.png", 106)
        self.put(54, 520, "Turn scattered reporting", 40, DISPLAY)
        self.put(54, 478, "into shared data models.", 40, DISPLAY)
        self.put(54, 429, "Your self-guided introduction to the", 17)
        self.put(54, 406, "Data Model Accelerator", 17)
        self.put(54, 348, "Plan the whole migration.", 16, MEDIUM)
        self.put(54, 327, "Deliver complete business domains.", 16, MEDIUM)
        self.y = 311
        self.paragraph(["Learn what the tool does, explore a fictional Billing domain, review a delivery, and install it in your approved assistant."])
        self.put(54, 245, "DRAFT — requires explicit SE/AE review before sending to customer.", 9, MONO)
        self.put(54, 222, "Documentation checked "+DOC_DATE, 9)
        self.put(54, 209, f"Workflow baseline {REVISION[:7]} · Six lessons · Synthetic examples", 9)
        self.page("Choose your starting point")
        self.paragraph(["Read the lessons in order, or jump to the task in front of you. You can learn and review a delivery before installing anything."])
        for lesson in self.lessons:
            self.y -= 32
            self.put(54, self.y, lesson["title"], 16, MEDIUM, "#"+lesson["id"])
        self.y -= 25
        self.paragraph(["Have a delivery ZIP? Start with lesson 4. Already installed? Verify the selected copy in lesson 5, then launch in lesson 6."])
        self.paragraph(["These six lessons match the editable Markdown guide in the repository. Underlined references open source files or official documentation. The optional commerce practice is a separate, smaller review exercise."])
        self.paragraph(["Illustrations explain the workflow. They are not UI screenshots. Synthetic files and local checks do not establish native-host, warehouse or business acceptance."], size=9, color=DEEP)
        for lesson, split in zip(self.lessons, SECOND_PAGE):
            self.page(lesson["title"])
            if sum(b.get("heading") == split for b in lesson["blocks"]) != 1:
                raise ValueError(f"Check second-page heading for {lesson['id']}")
            for b in lesson["blocks"]:
                if b.get("heading") == split:
                    self.page()
                self.block(b)
        self.page()
        result = io.BytesIO()
        self.writer.write(result)
        return result.getvalue()


def build_pdf():
    import pypdf
    if pypdf.__version__ != "7.1.0":
        raise ValueError("Use the reviewed PDF writer in requirements-build.txt.")
    if [f.name[:2] for f in FILES] != [f"0{i}" for i in range(1, 7)]:
        raise ValueError("Expected six numbered lessons")
    return Guide([parse_lesson(f) for f in FILES]).build()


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
