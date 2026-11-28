"""Rebuild editable PowerPoint text from PyMuPDF text dictionaries.

PDF text arrives as positioned lines. Writing one text box per line makes the
slides hard to edit, so this module regroups lines into paragraphs (wrapped
lines that belong together) and paragraphs into text boxes (lists and text
blocks that sit together). Leading list markers become native PowerPoint
bullets, and symbol-font glyphs are given a font that can actually draw them.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from .office import _clean_text

_EMU_PER_PT = 12700

# Characters that start a bulleted line. Private-use code points are the raw
# Symbol/Wingdings encodings some PDF producers leave in the text layer.
_BULLET_CHARS = set(
    "•·▪■□●○◦◆◇❖➢➤►▶▸▹‣⁃∙✓✔✗✘☐☑★☆♦-–—*"
) | {chr(code) for code in range(0xF000, 0xF100)}
_DASH_BULLETS = set("-–—*")

_SYMBOL_FONT_HINTS = ("wingdings", "webdings", "symbol", "dingbat", "zapf")

# PyMuPDF translates common Wingdings glyphs to Unicode. Map them back so the
# PowerPoint bullet keeps its original Wingdings look.
_WINGDINGS_FROM_UNICODE = {
    "➢": "Ø", "➤": "Ø", "►": "Ø", "✓": "ü", "✔": "ü",
    "▪": "§", "■": "§", "◆": "u", "❖": "v", "●": "l",
    "○": "m", "□": "o", "★": "«", "☑": "þ", "✗": "û", "✘": "û",
}

_NUMBERED_START = re.compile(
    r"^\s*(?:\(?\d{1,3}[.)、]|\(?[A-Za-z][.)]\s|[一二三四五六七八九十]+[、.．]|\(\d{1,3}\)|[ivxIVX]{1,5}[.)]\s)"
)

_CJK = re.compile("[⺀-鿿豈-﫿＀-￯　-〿]")

# PostScript names found in PDFs -> family names Office knows.
_FONT_FAMILIES = {
    "arial": "Arial", "arialmt": "Arial", "helvetica": "Arial", "arialnarrow": "Arial Narrow",
    "timesnewroman": "Times New Roman", "timesnewromanps": "Times New Roman", "times": "Times New Roman",
    "calibri": "Calibri", "calibrilight": "Calibri Light", "cambria": "Cambria", "candara": "Candara",
    "segoeui": "Segoe UI", "segoeuisymbol": "Segoe UI Symbol", "verdana": "Verdana", "tahoma": "Tahoma",
    "georgia": "Georgia", "couriernew": "Courier New", "courier": "Courier New", "consolas": "Consolas",
    "garamond": "Garamond", "centurygothic": "Century Gothic", "trebuchetms": "Trebuchet MS",
    "aptos": "Aptos", "microsoftjhenghei": "Microsoft JhengHei", "microsoftjhengheiui": "Microsoft JhengHei UI",
    "microsoftjhengheilight": "Microsoft JhengHei Light", "microsoftyahei": "Microsoft YaHei",
    "pmingliu": "PMingLiU", "mingliu": "MingLiU", "dfkaisb": "DFKai-SB", "kaiu": "DFKai-SB",
    "simsun": "SimSun", "simhei": "SimHei", "kaiti": "KaiTi", "fangsong": "FangSong",
    "msgothic": "MS Gothic", "mspgothic": "MS PGothic", "msmincho": "MS Mincho", "mspmincho": "MS PMincho",
    "meiryo": "Meiryo", "yugothic": "Yu Gothic", "malgungothic": "Malgun Gothic",
    "notosanscjktc": "Noto Sans CJK TC", "notosanstc": "Noto Sans TC", "notoseriftc": "Noto Serif TC",
    "sourcehansanstc": "Source Han Sans TC", "symbol": "Symbol", "symbolmt": "Symbol",
    "wingdings": "Wingdings", "wingdings2": "Wingdings 2", "wingdings3": "Wingdings 3", "webdings": "Webdings",
}
_STYLE_SUFFIX = re.compile(
    r"[-,_ ]?(?:regular|roman|bold|italic|oblique|semibold|demibold|light|medium|black|heavy|bd|it|bi|psmt|ps|mt)$",
    re.IGNORECASE,
)


def office_font_name(pdf_font: str) -> str:
    """Turn a PDF PostScript font name such as 'ABCDEF+ArialMT' into 'Arial'."""
    name = (pdf_font or "").split("+", 1)[-1].strip()
    if not name:
        return "Arial"
    # Peel style suffixes one at a time so 'TimesNewRomanPSMT' stops at
    # 'TimesNewRoman' instead of also losing 'Roman'.
    base = name
    while True:
        key = re.sub(r"[^a-z0-9]", "", base.lower())
        if key in _FONT_FAMILIES:
            return _FONT_FAMILIES[key]
        shorter = _STYLE_SUFFIX.sub("", base)
        if shorter == base or not shorter:
            break
        base = shorter
    return re.sub(r"[-_,]+", " ", base).strip() or "Arial"


def _is_symbol_font(pdf_font: str) -> bool:
    lowered = (pdf_font or "").lower()
    return any(hint in lowered for hint in _SYMBOL_FONT_HINTS)


_MONOSPACE_HINTS = ("courier", "consolas", "mono", "menlo", "lucidaconsole", "mingliu", "msgothic", "simsun")


def _is_monospace(pdf_font: str) -> bool:
    lowered = (pdf_font or "").lower().replace(" ", "")
    # PMingLiU is the proportional MingLiU; Monotype is a foundry, not a width.
    lowered = lowered.replace("pmingliu", "").replace("monotype", "")
    return any(hint in lowered for hint in _MONOSPACE_HINTS)


def _line_is_monospace(line: _Line) -> bool:
    return bool(line.spans) and _is_monospace(line.spans[0].get("font", ""))


# A horizontal rule drawn on the page: (x0, x1, y).
Rule = tuple[float, float, float]


def page_rules(page: Any) -> list[Rule]:
    """Horizontal edges drawn on a page: table borders, underlines, box edges.

    Text on either side of such an edge belongs to different cells or boxes,
    even when the lines are spaced like a wrapped paragraph.
    """
    rules: list[Rule] = []
    try:
        drawings = page.get_drawings()
    except Exception:  # noqa: BLE001 - rules only refine grouping; a bad drawing must not stop export
        return rules
    for drawing in drawings:
        for item in drawing.get("items", []):
            kind = item[0]
            if kind == "l":
                start, end = item[1], item[2]
                if abs(start.y - end.y) <= 1.0 and abs(start.x - end.x) > 2.0:
                    rules.append((min(start.x, end.x), max(start.x, end.x), (start.y + end.y) / 2))
            elif kind == "re":
                rect = item[1]
                if rect.width > 2.0:
                    rules.append((rect.x0, rect.x1, rect.y0))
                    if rect.height > 1.0:
                        rules.append((rect.x0, rect.x1, rect.y1))
            elif kind == "qu":
                rect = item[1].rect
                if rect.width > 2.0:
                    rules.append((rect.x0, rect.x1, rect.y0))
                    rules.append((rect.x0, rect.x1, rect.y1))
    rules.sort(key=lambda rule: rule[2])
    return rules


def _ruled_apart(rules: list[Rule], upper: _Line, lower: _Line) -> bool:
    """Whether a drawn horizontal edge separates two vertically adjacent lines."""
    if not rules:
        return False
    size = max(upper.size, lower.size)
    # Start below the upper line's underline zone and stop above the lower line's glyphs.
    low, high = upper.baseline + 0.25 * size, lower.baseline - 0.6 * size
    if high <= low:
        return False
    left, right = max(upper.x0, lower.x0), min(upper.x1, lower.x1)
    if right <= left:
        left, right = min(upper.x0, lower.x0), max(upper.x1, lower.x1)
    for x0, x1, y in rules:
        if y < low:
            continue
        if y > high:
            break
        if x0 < right - 1 and x1 > left + 1:
            return True
    return False


@dataclass
class _Marker:
    char: str
    font: str
    color: int
    size: float
    x0: float


@dataclass
class _Line:
    bbox: tuple[float, float, float, float]
    spans: list[dict[str, Any]]
    baseline: float
    size: float
    marker: _Marker | None = None
    trailing_space: bool = False

    @property
    def x0(self) -> float:
        return self.bbox[0]

    @property
    def x1(self) -> float:
        return self.bbox[2]

    @property
    def text(self) -> str:
        return "".join(span["text"] for span in self.spans)

    @property
    def left(self) -> float:
        return self.marker.x0 if self.marker else self.x0


@dataclass
class _Paragraph:
    lines: list[_Line]
    align: str = "left"

    @property
    def first(self) -> _Line:
        return self.lines[0]

    @property
    def last(self) -> _Line:
        return self.lines[-1]

    @property
    def size(self) -> float:
        return self.first.size

    @property
    def left(self) -> float:
        return min([self.first.left] + [line.x0 for line in self.lines])

    @property
    def right(self) -> float:
        return max(line.x1 for line in self.lines)

    @property
    def top(self) -> float:
        return min(line.bbox[1] for line in self.lines)

    @property
    def bottom(self) -> float:
        return max(line.bbox[3] for line in self.lines)

    @property
    def pitch(self) -> float:
        if len(self.lines) > 1:
            return (self.last.baseline - self.first.baseline) / (len(self.lines) - 1)
        return self.size * 1.2


@dataclass
class _Box:
    paragraphs: list[_Paragraph] = field(default_factory=list)

    @property
    def left(self) -> float:
        return min(paragraph.left for paragraph in self.paragraphs)

    @property
    def right(self) -> float:
        return max(paragraph.right for paragraph in self.paragraphs)

    @property
    def top(self) -> float:
        return self.paragraphs[0].top

    @property
    def bottom(self) -> float:
        return self.paragraphs[-1].bottom


def _span_records(line: dict[str, Any]) -> list[dict[str, Any]]:
    records = []
    for span in line.get("spans", []):
        text = _clean_text(span.get("text", ""))
        if text:
            record = dict(span)
            record["text"] = text
            records.append(record)
    return records


def _dominant_size(spans: list[dict[str, Any]]) -> float:
    weights: dict[float, int] = {}
    for span in spans:
        size = round(float(span.get("size", 10)), 1)
        weights[size] = weights.get(size, 0) + len(span["text"].strip() or " ")
    # Malformed PDFs can report a zero size; size ratios below divide by it.
    return max(max(weights, key=weights.get), 0.5) if weights else 10.0


def _take_marker(spans: list[dict[str, Any]], line_x0: float) -> tuple[_Marker | None, list[dict[str, Any]]]:
    """Split a leading bullet glyph off a line's spans."""
    if not spans:
        return None, spans
    first = spans[0]
    stripped = first["text"].lstrip()
    if not stripped or stripped[0] not in _BULLET_CHARS:
        return None, spans
    char = stripped[0]
    rest = stripped[1:]
    alone_in_span = not rest.strip()
    followed_by_space = rest[:1].isspace() or (alone_in_span and len(spans) > 1)
    if char in _DASH_BULLETS:
        # '-' and '*' only count as bullets when set apart from the words.
        if not followed_by_space:
            return None, spans
        remaining_text = rest + "".join(span["text"] for span in spans[1:])
        if not remaining_text.strip():
            return None, spans
    elif not (followed_by_space or alone_in_span or _is_symbol_font(first.get("font", ""))):
        return None, spans
    origin = first.get("origin") or first.get("bbox", (line_x0, 0))
    marker = _Marker(
        char=char,
        font=first.get("font", ""),
        color=int(first.get("color", 0)),
        size=float(first.get("size", 10)),
        x0=float(first.get("bbox", (origin[0],))[0]),
    )
    remaining = []
    leftover = rest.lstrip()
    if leftover:
        trimmed = dict(first)
        trimmed["text"] = leftover
        # The span bbox still covers the marker; estimate where the words start.
        x0, y0, x1, y1 = (float(value) for value in first.get("bbox", (line_x0, 0, line_x0, 0)))
        skipped = len(first["text"]) - len(leftover)
        trimmed["bbox"] = (x0 + (x1 - x0) * skipped / max(1, len(first["text"])), y0, x1, y1)
        remaining.append(trimmed)
    remaining.extend(spans[1:])
    # Drop the separator spaces that followed the marker.
    while remaining and not remaining[0]["text"].strip():
        remaining.pop(0)
    if remaining:
        remaining[0] = dict(remaining[0], text=remaining[0]["text"].lstrip())
    return marker, remaining


def _make_line(raw_line: dict[str, Any]) -> _Line | None:
    spans = _span_records(raw_line)
    if not "".join(span["text"] for span in spans).strip():
        return None
    bbox = tuple(float(value) for value in raw_line.get("bbox", (0, 0, 0, 0)))
    baseline = float((spans[0].get("origin") or (0, bbox[3]))[1])
    marker, rest = _take_marker(spans, bbox[0])
    if marker and rest:
        text_x0 = float(rest[0].get("bbox", bbox)[0])
        bbox = (text_x0, bbox[1], bbox[2], bbox[3])
    elif marker:
        # Bullet drawn on its own; keep it until it is attached to its text.
        rest = []
    size = _dominant_size(rest or spans)
    trailing_space = bool(rest) and rest[-1]["text"][-1:].isspace()
    while rest and not rest[-1]["text"].strip():
        rest.pop()
    if rest:
        rest[-1] = dict(rest[-1], text=rest[-1]["text"].rstrip())
    return _Line(bbox=bbox, spans=rest, baseline=baseline, size=size, marker=marker, trailing_space=trailing_space)


def _collect_lines(data: dict[str, Any]) -> list[_Line]:
    lines: list[_Line] = []
    for block in data.get("blocks", []):
        if block.get("type", 0) != 0:
            continue
        for raw_line in block.get("lines", []):
            line = _make_line(raw_line)
            if line is not None:
                lines.append(line)
    lines.sort(key=lambda item: (round(item.baseline, 1), item.left))

    # Word and many PDF writers draw the bullet as a separate line on the same
    # baseline as the item text; attach it to the text that follows it.
    merged: list[_Line] = []
    consumed: set[int] = set()
    for index, line in enumerate(lines):
        if index in consumed:
            continue
        if line.marker and not line.spans:
            target = None
            for other_index, other in enumerate(lines):
                if other_index == index or other_index in consumed or other.marker or not other.spans:
                    continue
                same_row = abs(other.baseline - line.baseline) <= 0.4 * max(line.size, other.size)
                gap = other.x0 - line.bbox[2]
                nearby = same_row and -1 <= gap <= 5 * max(line.size, other.size)
                if nearby and (target is None or other.x0 < lines[target].x0):
                    target = other_index
            if target is not None:
                consumed.add(target)
                other = lines[target]
                other.marker = line.marker
                merged.append(other)
                continue
            # A lone symbol with no neighbouring text stays as plain text.
            line.spans = [{"text": line.marker.char, "font": line.marker.font, "color": line.marker.color,
                           "size": line.marker.size, "flags": 0}]
            line.marker = None
        merged.append(line)
    merged.sort(key=lambda item: (round(item.baseline, 1), item.left))
    return _join_row_fragments(merged, bool(data.get("_clockwork_ocr_source")))


def _join_row_fragments(lines: list[_Line], from_ocr: bool) -> list[_Line]:
    """Join pieces of one visual line that the PDF (or OCR) split apart.

    Only pieces separated by about a word gap are joined, so table cells and
    separate columns on the same row stay in their own text boxes. OCR word
    boxes and size estimates are rough, so on OCR pages overlapping pieces and
    uneven sizes are tolerated.
    """
    joined: list[_Line] = []
    for line in lines:
        previous = joined[-1] if joined else None
        if previous is not None and not line.marker and previous.spans and line.spans:
            size = max(previous.size, line.size)
            same_row = abs(line.baseline - previous.baseline) <= 0.3 * size
            similar = from_ocr or 0.85 <= line.size / previous.size <= 1.18
            gap = line.x0 - previous.x1
            min_gap = -(previous.x1 - previous.x0) if from_ocr else -0.5 * size
            if same_row and similar and min_gap <= gap <= 1.5 * size:
                spans = list(line.spans)
                boundary = previous.spans[-1]["text"][-1:] + spans[0]["text"][:1]
                if gap > 0.15 * size and not any(ch.isspace() for ch in boundary) and not _CJK.search(boundary):
                    spans[0] = dict(spans[0], text=" " + spans[0]["text"])
                previous.spans.extend(spans)
                previous.bbox = (previous.bbox[0], min(previous.bbox[1], line.bbox[1]),
                                 max(previous.bbox[2], line.bbox[2]), max(previous.bbox[3], line.bbox[3]))
                previous.trailing_space = line.trailing_space
                continue
        joined.append(line)
    return joined


def _first_word_width(line: _Line) -> float:
    text = line.text.lstrip()
    if not text:
        return 0.0
    if _CJK.match(text[0]):
        return line.size
    word = text.split()[0] if text.split() else text
    return len(word) * line.size * 0.5


def _continues(paragraph: _Paragraph, line: _Line, rules: list[Rule] = ()) -> bool:
    """Whether `line` is the wrapped continuation of `paragraph`."""
    last = paragraph.last
    size = max(last.size, line.size)
    if line.marker or _NUMBERED_START.match(line.text):
        return False
    # Code and ASCII diagrams in fixed-width fonts keep their own line breaks.
    if _line_is_monospace(last) or _line_is_monospace(line):
        return False
    if _ruled_apart(rules, last, line):
        return False
    if not (0.85 <= line.size / last.size <= 1.18):
        return False
    step = line.baseline - last.baseline
    if not (0.9 * size <= step <= 1.9 * size):
        return False
    if len(paragraph.lines) > 1 and abs(step - paragraph.pitch) > 0.2 * paragraph.pitch:
        return False
    tolerance = max(2.0, 0.6 * size)
    if paragraph.align == "center" or (len(paragraph.lines) == 1 and not last.marker):
        last_center = (last.x0 + last.x1) / 2
        line_center = (line.x0 + line.x1) / 2
        if abs(last_center - line_center) <= tolerance and abs(last.x0 - line.x0) > tolerance:
            paragraph.align = "center"
            return True
    if paragraph.align == "center":
        return False
    if len(paragraph.lines) > 1:
        aligned = abs(line.x0 - paragraph.lines[1].x0) <= tolerance
    else:
        # Continuation lines align with the text, or sit left of a first-line indent.
        aligned = abs(line.x0 - last.x0) <= tolerance or (
            not last.marker and 0 < last.x0 - line.x0 <= 4 * size
        )
    if not aligned:
        return False
    # The previous line must be full: the next word would not have fitted on it.
    right_edge = max(paragraph.right, line.x1)
    return last.x1 + _first_word_width(line) >= right_edge - 0.5 * size


def _build_paragraphs(lines: list[_Line], rules: list[Rule] = ()) -> list[_Paragraph]:
    paragraphs: list[_Paragraph] = []
    for line in lines:
        target = None
        for paragraph in reversed(paragraphs):
            if paragraph.last.baseline >= line.baseline - 0.1:
                continue
            if paragraph.last.baseline < line.baseline - 2 * max(line.size, paragraph.size):
                continue
            if _continues(paragraph, line, rules):
                target = paragraph
                break
        if target is not None:
            target.lines.append(line)
        else:
            paragraphs.append(_Paragraph(lines=[line]))
    paragraphs.sort(key=lambda item: (round(item.first.baseline, 1), item.left))
    return paragraphs


def _joins_box(box: _Box, paragraph: _Paragraph, rules: list[Rule] = ()) -> bool:
    previous = box.paragraphs[-1]
    if _ruled_apart(rules, previous.last, paragraph.first):
        return False
    if previous.align != "left" or paragraph.align != "left":
        return False
    ratio = paragraph.size / previous.size
    if not (0.8 <= ratio <= 1.25):
        return False
    size = min(paragraph.size, previous.size)
    gap = paragraph.top - previous.bottom
    if not (-0.3 * size <= gap <= 1.2 * size):
        return False
    tolerance = max(2.0, 0.6 * size)
    if paragraph.left < box.left - tolerance:
        return False
    # Nested list levels may step right, but not into another column.
    if paragraph.left > box.left + 6 * size or paragraph.left >= box.right:
        return False
    return paragraph.right > box.left


def _build_boxes(paragraphs: list[_Paragraph], rules: list[Rule] = ()) -> list[_Box]:
    boxes: list[_Box] = []
    for paragraph in paragraphs:
        target = None
        for box in reversed(boxes):
            if box.bottom < paragraph.top - 2 * paragraph.size:
                continue
            if _joins_box(box, paragraph, rules):
                target = box
                break
        if target is not None:
            target.paragraphs.append(paragraph)
        else:
            boxes.append(_Box(paragraphs=[paragraph]))
    return boxes


def _mark_justified(paragraphs: list[_Paragraph]) -> None:
    """Flag left-aligned paragraphs whose wrapped lines all end on the same edge."""
    for paragraph in paragraphs:
        body = paragraph.lines[:-1]
        if paragraph.align != "left" or len(body) < 2:
            continue
        edges = [line.x1 for line in body]
        if max(edges) - min(edges) <= 0.25 * paragraph.size and paragraph.last.x1 < max(edges) + 0.25 * paragraph.size:
            paragraph.align = "justify"


def layout_text(data: dict[str, Any], rules: list[Rule] = ()) -> list[_Box]:
    """Group a page's text into text boxes made of paragraphs.

    `rules` are horizontal edges drawn on the page (see `page_rules`); text is
    never joined across them.
    """
    paragraphs = _build_paragraphs(_collect_lines(data), rules)
    boxes = _build_boxes(paragraphs, rules)
    _mark_justified(paragraphs)
    return boxes


def _join_line_text(previous: str, following: str, had_trailing_space: bool) -> str:
    if not previous or not following:
        return ""
    if previous[-1].isspace() or following[0].isspace():
        return ""
    if had_trailing_space:
        # The PDF ended the line with a space, so the words were separate.
        return " "
    if previous.endswith("-") and len(previous) > 1 and previous[-2].isalpha():
        return ""
    if _CJK.match(previous[-1]) or _CJK.match(following[0]):
        return ""
    return " "


def _rgb(value: int) -> tuple[int, int, int]:
    return (value >> 16) & 0xFF, (value >> 8) & 0xFF, value & 0xFF


def _bullet_font_and_char(marker: _Marker) -> tuple[str, str]:
    code = ord(marker.char)
    family = office_font_name(marker.font)
    if 0xF000 <= code <= 0xF0FF:
        return (family if _is_symbol_font(marker.font) else "Symbol"), chr(code - 0xF000)
    if "wingdings" in marker.font.lower() and marker.char in _WINGDINGS_FROM_UNICODE:
        return "Wingdings", _WINGDINGS_FROM_UNICODE[marker.char]
    if marker.char in "•·-–—*":
        return "Arial", "•" if marker.char == "·" else marker.char
    return "Segoe UI Symbol", marker.char


def _run_fonts(span: dict[str, Any]) -> tuple[str, str]:
    """Return (latin, east-asian) font families for a span."""
    pdf_font = span.get("font", "")
    family = office_font_name(pdf_font)
    text = span.get("text", "")
    if _is_symbol_font(pdf_font) and not any(0xF000 <= ord(ch) <= 0xF0FF for ch in text):
        # PyMuPDF already turned these glyphs into Unicode, which the symbol
        # font itself cannot draw.
        return "Segoe UI Symbol", "Segoe UI Symbol"
    return family, family


def _set_run_fonts(run: Any, latin: str, east_asian: str) -> None:
    from pptx.oxml.ns import qn

    run.font.name = latin
    rpr = run._r.get_or_add_rPr()
    latin_element = rpr.find(qn("a:latin"))
    for tag in ("a:ea", "a:cs"):
        existing = rpr.find(qn(tag))
        if existing is not None:
            rpr.remove(existing)
    ea = latin_element.makeelement(qn("a:ea"), {"typeface": east_asian})
    cs = latin_element.makeelement(qn("a:cs"), {"typeface": latin})
    latin_element.addnext(ea)
    ea.addnext(cs)


def _apply_bullet(paragraph: Any, marker: _Marker, text_color: int) -> None:
    from pptx.oxml.ns import qn

    ppr = paragraph._p.get_or_add_pPr()
    font, char = _bullet_font_and_char(marker)
    if marker.color != text_color:
        bu_clr = ppr.makeelement(qn("a:buClr"), {})
        srgb = bu_clr.makeelement(qn("a:srgbClr"), {"val": "{:02X}{:02X}{:02X}".format(*_rgb(marker.color))})
        bu_clr.append(srgb)
        ppr.append(bu_clr)
    ppr.append(ppr.makeelement(qn("a:buFont"), {"typeface": font}))
    ppr.append(ppr.makeelement(qn("a:buChar"), {"char": char}))


def _no_bullet(paragraph: Any) -> None:
    from pptx.oxml.ns import qn

    ppr = paragraph._p.get_or_add_pPr()
    ppr.append(ppr.makeelement(qn("a:buNone"), {}))


def add_text_boxes(slide: Any, data: dict[str, Any], page_width: float, page_height: float,
                   scale: float, offset_x: float, offset_y: float, rules: list[Rule] = ()) -> None:
    """Add editable text boxes for a PDF page's text to `slide`."""
    from pptx.dml.color import RGBColor
    from pptx.enum.text import MSO_ANCHOR, MSO_AUTO_SIZE, PP_ALIGN
    from pptx.util import Emu, Pt

    pt = scale / _EMU_PER_PT  # slide points per PDF point

    for box in layout_text(data, rules):
        wraps = any(len(paragraph.lines) > 1 for paragraph in box.paragraphs)
        left_pdf = max(0.0, box.left)
        right_pdf = min(page_width, max(box.right, left_pdf + 1))
        if wraps:
            # Leave room for slightly wider substitute fonts before PowerPoint rewraps.
            right_pdf = min(page_width, right_pdf + max(0.01 * (right_pdf - left_pdf), 0.3 * box.paragraphs[0].size))
        first = box.paragraphs[0]
        first_spacing = first.pitch
        top_pdf = max(0.0, first.first.baseline - 0.8 * first_spacing)
        bottom_pdf = min(page_height, max(box.bottom, top_pdf + 1))

        shape = slide.shapes.add_textbox(
            int(offset_x + left_pdf * scale),
            int(offset_y + top_pdf * scale),
            max(int((right_pdf - left_pdf) * scale), int(Pt(4))),
            max(int((bottom_pdf - top_pdf) * scale), int(Pt(8))),
        )
        frame = shape.text_frame
        frame.clear()
        frame.margin_left = frame.margin_right = frame.margin_top = frame.margin_bottom = 0
        frame.word_wrap = wraps
        frame.auto_size = MSO_AUTO_SIZE.NONE
        frame.vertical_anchor = MSO_ANCHOR.TOP

        previous: _Paragraph | None = None
        for paragraph_index, source in enumerate(box.paragraphs):
            paragraph = frame.paragraphs[0] if paragraph_index == 0 else frame.add_paragraph()
            spacing = source.pitch
            paragraph.line_spacing = Pt(spacing * pt)
            if previous is not None:
                gap = source.first.baseline - previous.last.baseline - spacing
                paragraph.space_before = Pt(max(0.0, gap) * pt)
            if source.align == "center":
                paragraph.alignment = PP_ALIGN.CENTER
            elif source.align == "justify":
                paragraph.alignment = PP_ALIGN.JUSTIFY

            first_line = source.first
            text_left = min(line.x0 for line in source.lines[1:]) if len(source.lines) > 1 else first_line.x0
            if first_line.marker:
                text_left = first_line.x0
            ppr = paragraph._p.get_or_add_pPr()
            margin = max(0.0, text_left - left_pdf)
            first_indent = (first_line.left if first_line.marker else first_line.x0) - text_left
            if source.align in ("left", "justify"):
                ppr.set("marL", str(int(Emu(int(margin * scale)))))
                ppr.set("indent", str(int(Emu(int(first_indent * scale)))))

            text_color = int(first_line.spans[0].get("color", 0)) if first_line.spans else 0
            if first_line.marker:
                _apply_bullet(paragraph, first_line.marker, text_color)
            else:
                _no_bullet(paragraph)

            previous_text = ""
            for line_index, line in enumerate(source.lines):
                for span_index, span in enumerate(line.spans):
                    text = span["text"]
                    if span_index == 0 and line_index > 0:
                        text = _join_line_text(previous_text, text, source.lines[line_index - 1].trailing_space) + text
                    run = paragraph.add_run()
                    run.text = text
                    font = run.font
                    font.size = Pt(max(4.0, min(400.0, float(span.get("size", 10)) * pt)))
                    flags = int(span.get("flags", 0))
                    font.bold = bool(flags & 16) or "bold" in span.get("font", "").lower()
                    font.italic = bool(flags & 2)
                    font.color.rgb = RGBColor(*_rgb(int(span.get("color", 0))))
                    _set_run_fonts(run, *_run_fonts(span))
                    previous_text = text
            previous = source
