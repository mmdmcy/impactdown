#!/usr/bin/env python3
"""Convert a local PDF into a Markdown file.

Edit INPUT_PDF below for the simplest use, or run:

    python3 impactdown.py path/to/document.pdf -o path/to/document.md
"""

from __future__ import annotations

import argparse
import itertools
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Iterable, NamedTuple


# Simple mode: put your PDF path here and run `python3 impactdown.py`.
INPUT_PDF = "input.pdf"

# Leave as None to write next to the PDF with a .md suffix.
OUTPUT_MD: str | None = None

# Page comments make it easier to find where extracted text came from.
INCLUDE_PAGE_COMMENTS = True

INSTALL_HINT = (
    "{tool} was not found. Install poppler-utils "
    "(Debian and Ubuntu: sudo apt install poppler-utils; "
    "macOS with Homebrew: brew install poppler)."
)

# Tables are found from their drawn ruling lines, as pdfplumber's default
# "lines" strategy does: edges closer than SNAP points are lined up, edges
# with gaps up to JOIN points are joined, edges shorter than MIN_EDGE are
# dropped, and edges cross when they come within CROSS points of each other.
SNAP = 3.0
JOIN = 3.0
MIN_EDGE = 3.0
CROSS = 3.0
# pdftotext splits a word where the font changes ("string" and ","); a gap
# this small between two of its words is no space.
WORD_GAP = 1.0
# pdftotext crops at whole pixels; at this resolution a pixel is 0.1 point.
CROP_DPI = 720

SVG = "{http://www.w3.org/2000/svg}"
XHTML = "{http://www.w3.org/1999/xhtml}"
SKIPPED_SVG = {f"{SVG}{name}" for name in ("defs", "clipPath", "mask", "pattern", "symbol", "use")}

# A gap of three or more spaces inside a line means pdftotext lined text up in
# columns: a table, a form or a multi-column page.
COLUMN_GAP = re.compile(r"\S {3,}\S")
BULLET = re.compile(r"^(\s*[\u2022\u25aa\u25cf\u2013\u2014*\-\u00b7])\s+")
# A line indented this many characters past the page's left edge is a cell of
# a column further right (the rest of its row is blank).
COLUMN_INDENT = 12
# Lines that are not lined up may sit between two that are (a wrapped cell).
MAX_LINES_BETWEEN_ROWS = 2


class ConversionError(Exception):
    """Raised when a PDF cannot be converted cleanly."""


class Edge(NamedTuple):
    horizontal: bool
    x0: float
    top: float
    x1: float
    bottom: float


class Word(NamedTuple):
    x0: float
    top: float
    x1: float
    bottom: float
    text: str


Box = tuple[float, float, float, float]


def run_poppler(tool: str, args: list[str], pdf_path: Path) -> str:
    """Run one of Poppler's programs on the PDF and return what it writes."""
    executable = shutil.which(tool)
    if executable is None:
        raise ConversionError(INSTALL_HINT.format(tool=tool))

    result = subprocess.run(
        [executable, *args, str(pdf_path), "-"],
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        detail = result.stderr.decode("utf-8", errors="replace").strip()
        raise ConversionError(f"{tool} could not read {pdf_path}: {detail}")

    return result.stdout.decode("utf-8", errors="replace")


def run_pdftotext(pdf_path: Path, *args: str) -> str:
    """Return the PDF's text with its layout kept, pages separated by form feeds."""
    return run_poppler("pdftotext", ["-layout", "-enc", "UTF-8", *args], pdf_path)


# --- Ruling lines, from pdftocairo's SVG -----------------------------------

Matrix = tuple[float, float, float, float, float, float]
IDENTITY: Matrix = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


def multiply(m: Matrix, n: Matrix) -> Matrix:
    """The transform that applies n, then m."""
    a, b, c, d, e, f = m
    a2, b2, c2, d2, e2, f2 = n
    return (
        a * a2 + c * b2,
        b * a2 + d * b2,
        a * c2 + c * d2,
        b * c2 + d * d2,
        a * e2 + c * f2 + e,
        b * e2 + d * f2 + f,
    )


def parse_transform(text: str | None) -> Matrix:
    matrix = IDENTITY
    for name, values in re.findall(r"(\w+)\s*\(([^)]*)\)", text or ""):
        v = [float(x) for x in re.split(r"[\s,]+", values.strip()) if x]
        if name == "matrix" and len(v) == 6:
            step = tuple(v)
        elif name == "translate":
            step = (1.0, 0.0, 0.0, 1.0, v[0], v[1] if len(v) > 1 else 0.0)
        elif name == "scale":
            step = (v[0], 0.0, 0.0, v[1] if len(v) > 1 else v[0], 0.0, 0.0)
        else:
            continue
        matrix = multiply(matrix, step)  # type: ignore[arg-type]
    return matrix


def path_segments(d: str) -> list[tuple[float, float, float, float]]:
    """The straight segments of an SVG path (cairo writes absolute M L C Z)."""
    tokens = re.findall(r"[MLHVCZmlhvcz]|-?[\d.]+(?:e-?\d+)?", d)
    segments = []
    x = y = start_x = start_y = 0.0
    command = ""
    i = 0
    while i < len(tokens):
        if tokens[i].isalpha():
            command = tokens[i]
            i += 1
            if command in "Zz":
                segments.append((x, y, start_x, start_y))
                x, y = start_x, start_y
            continue
        if command == "M":
            x = start_x = float(tokens[i])
            y = start_y = float(tokens[i + 1])
            i += 2
            command = "L"
        elif command == "L":
            nx, ny = float(tokens[i]), float(tokens[i + 1])
            segments.append((x, y, nx, ny))
            x, y = nx, ny
            i += 2
        elif command == "H":
            nx = float(tokens[i])
            segments.append((x, y, nx, y))
            x = nx
            i += 1
        elif command == "V":
            ny = float(tokens[i])
            segments.append((x, y, x, ny))
            y = ny
            i += 1
        elif command == "C":
            x, y = float(tokens[i + 4]), float(tokens[i + 5])
            i += 6
        else:
            i += 1
    return segments


def shape_segments(element: ET.Element) -> list[tuple[float, float, float, float]]:
    tag = element.tag
    get = lambda name: float(element.get(name, "0"))  # noqa: E731
    if tag == f"{SVG}path":
        return path_segments(element.get("d", ""))
    if tag == f"{SVG}rect":
        x, y, w, h = get("x"), get("y"), get("width"), get("height")
        return [(x, y, x + w, y), (x + w, y, x + w, y + h), (x + w, y + h, x, y + h), (x, y + h, x, y)]
    if tag == f"{SVG}line":
        return [(get("x1"), get("y1"), get("x2"), get("y2"))]
    return []


def page_edges(page: ET.Element) -> list[Edge]:
    """Every horizontal and vertical straight line drawn on one page."""
    edges: list[Edge] = []

    def walk(element: ET.Element, matrix: Matrix) -> None:
        if element.tag in SKIPPED_SVG:
            return
        matrix = multiply(matrix, parse_transform(element.get("transform")))
        a, b, c, d, e, f = matrix
        for x1, y1, x2, y2 in shape_segments(element):
            px1, py1 = a * x1 + c * y1 + e, b * x1 + d * y1 + f
            px2, py2 = a * x2 + c * y2 + e, b * x2 + d * y2 + f
            if abs(py1 - py2) < 0.01:
                edges.append(Edge(True, min(px1, px2), py1, max(px1, px2), py1))
            elif abs(px1 - px2) < 0.01:
                edges.append(Edge(False, px1, min(py1, py2), px1, max(py1, py2)))
        for child in element:
            walk(child, matrix)

    walk(page, IDENTITY)
    return edges


def drawn_edges(pdf_path: Path) -> list[list[Edge]]:
    """The ruling lines of every page, in points from the page's top left."""
    svg = run_poppler("pdftocairo", ["-svg"], pdf_path)
    root = ET.fromstring(svg)
    pages = root.findall(f"{SVG}pageSet/{SVG}page") or [root]
    return [page_edges(page) for page in pages]


# --- Tables from edges, as pdfplumber's TableFinder finds them --------------

def cluster(values: list[float], tolerance: float) -> dict[float, float]:
    """Map each value to the mean of its run of values within tolerance."""
    mapping: dict[float, float] = {}
    group: list[float] = []
    for value in sorted(set(values)) + [float("inf")]:
        if group and value > group[-1] + tolerance:
            mean = sum(group) / len(group)
            mapping.update((member, mean) for member in group)
            group = []
        group.append(value)
    return mapping


def merge_edges(edges: list[Edge]) -> list[Edge]:
    """Snap nearly lined-up edges together and join collinear pieces."""
    h_pos = cluster([e.top for e in edges if e.horizontal], SNAP)
    v_pos = cluster([e.x0 for e in edges if not e.horizontal], SNAP)
    snapped = [
        e._replace(top=h_pos[e.top], bottom=h_pos[e.top])
        if e.horizontal
        else e._replace(x0=v_pos[e.x0], x1=v_pos[e.x0])
        for e in edges
    ]
    key = lambda e: (e.horizontal, e.top if e.horizontal else e.x0)  # noqa: E731
    merged: list[Edge] = []
    for (horizontal, _), group in itertools.groupby(sorted(snapped, key=key), key=key):
        start, end = ("x0", "x1") if horizontal else ("top", "bottom")
        joined: list[Edge] = []
        for edge in sorted(group, key=lambda e: getattr(e, start)):
            last = joined[-1] if joined else None
            if last and getattr(edge, start) <= getattr(last, end) + JOIN:
                if getattr(edge, end) > getattr(last, end):
                    joined[-1] = last._replace(**{end: getattr(edge, end)})
            else:
                joined.append(edge)
        merged.extend(joined)
    return [
        e for e in merged
        if (e.x1 - e.x0 if e.horizontal else e.bottom - e.top) >= MIN_EDGE
    ]


def find_tables(edges: list[Edge]) -> list[list[Box]]:
    """Return each table on a page as its cells, top to bottom."""
    edges = [e for e in edges if (e.x1 - e.x0 if e.horizontal else e.bottom - e.top) >= 1]
    edges = merge_edges(edges)
    horizontals = sorted((e for e in edges if e.horizontal), key=lambda e: (e.top, e.x0))
    verticals = sorted((e for e in edges if not e.horizontal), key=lambda e: (e.x0, e.top))

    crossings: dict[tuple[float, float], tuple[set[Edge], set[Edge]]] = {}
    for v in verticals:
        for h in horizontals:
            if (
                v.top <= h.top + CROSS
                and v.bottom >= h.top - CROSS
                and h.x0 - CROSS <= v.x0 <= h.x1 + CROSS
            ):
                point = (v.x0, h.top)
                crossings.setdefault(point, (set(), set()))
                crossings[point][0].add(v)
                crossings[point][1].add(h)

    def connected(p: tuple[float, float], q: tuple[float, float]) -> bool:
        if p[0] == q[0] and crossings[p][0] & crossings[q][0]:
            return True
        return p[1] == q[1] and bool(crossings[p][1] & crossings[q][1])

    points = sorted(crossings)
    cells: list[Box] = []
    for index, point in enumerate(points):
        rest = points[index + 1 :]
        below = [q for q in rest if q[0] == point[0]]
        right = [q for q in rest if q[1] == point[1]]
        cell = None
        for down in below:
            if not connected(point, down):
                continue
            for across in right:
                if not connected(point, across):
                    continue
                corner = (across[0], down[1])
                if corner in crossings and connected(corner, across) and connected(corner, down):
                    cell = (point[0], point[1], corner[0], corner[1])
                    break
            if cell:
                break
        if cell:
            cells.append(cell)

    tables: list[list[Box]] = []
    remaining = list(cells)
    current: list[Box] = []
    corners: set[tuple[float, float]] = set()
    while remaining:
        count = len(current)
        for cell in list(remaining):
            x0, top, x1, bottom = cell
            cell_corners = {(x0, top), (x0, bottom), (x1, top), (x1, bottom)}
            if not current or cell_corners & corners:
                corners |= cell_corners
                current.append(cell)
                remaining.remove(cell)
        if len(current) == count:
            tables.append(current)
            current, corners = [], set()
    if current:
        tables.append(current)
    tables = [t for t in tables if len(t) > 1]
    tables.sort(key=lambda t: min((c[1], c[0]) for c in t))
    return tables


def table_bbox(cells: list[Box]) -> Box:
    return (
        min(c[0] for c in cells),
        min(c[1] for c in cells),
        max(c[2] for c in cells),
        max(c[3] for c in cells),
    )


# --- Words, from pdftotext -bbox-layout ------------------------------------

def page_words(pdf_path: Path) -> list[tuple[float, float, list[Word]]]:
    """Each page's width, height and words, in points from its top left."""
    root = ET.fromstring(run_poppler("pdftotext", ["-bbox-layout", "-enc", "UTF-8"], pdf_path))
    pages = []
    for page in root.iter(f"{XHTML}page"):
        words = [
            Word(
                float(w.get("xMin", "0")),
                float(w.get("yMin", "0")),
                float(w.get("xMax", "0")),
                float(w.get("yMax", "0")),
                w.text or "",
            )
            for w in page.iter(f"{XHTML}word")
        ]
        pages.append((float(page.get("width", "0")), float(page.get("height", "0")), words))
    return pages


def cell_text(cell: Box, words: list[Word]) -> str:
    """The words whose centre lies in the cell, line by line, top to bottom."""
    x0, top, x1, bottom = cell
    inside = [
        w for w in words
        if x0 <= (w.x0 + w.x1) / 2 < x1 and top <= (w.top + w.bottom) / 2 < bottom
    ]
    lines: list[list[Word]] = []
    for word in sorted(inside, key=lambda w: w.top):
        if lines and word.top <= lines[-1][0].top + 3:
            lines[-1].append(word)
        else:
            lines.append([word])
    return "\n".join(join_line(sorted(line, key=lambda w: w.x0)) for line in lines)


def join_line(words: list[Word]) -> str:
    """Words touching each other (a change of font) join without a space."""
    text = ""
    for previous, word in zip([None, *words], words):
        if previous is not None and word.x0 - previous.x1 > WORD_GAP:
            text += " "
        text += word.text
    return text


def table_rows(cells: list[Box], words: list[Word]) -> list[list[str | None]]:
    """Rows of cell text; a column a merged cell spans holds None."""
    columns = sorted({c[0] for c in cells})
    rows = []
    for _, row_cells in itertools.groupby(sorted(cells, key=lambda c: (c[1], c[0])), key=lambda c: c[1]):
        by_x = {c[0]: c for c in row_cells}
        rows.append([cell_text(by_x[x], words) if x in by_x else None for x in columns])
    return rows


def normalize_cell(value: object) -> str:
    """Return a Markdown-safe table cell."""
    if value is None:
        return ""

    text = str(value)
    text = " ".join(text.split())
    text = text.replace("\\", "\\\\")
    text = text.replace("|", "\\|")
    return text


def table_to_markdown(table: list[list[str | None]]) -> str:
    """Convert table rows into GitHub-style Markdown."""
    rows = [
        [normalize_cell(cell) for cell in row]
        for row in table
        if row and any(normalize_cell(cell) for cell in row)
    ]
    if not rows:
        return ""

    width = max(len(row) for row in rows)
    rows = [row + [""] * (width - len(row)) for row in rows]

    markdown_rows = [
        "| " + " | ".join(rows[0]) + " |",
        "| " + " | ".join(["---"] * width) + " |",
    ]
    markdown_rows.extend("| " + " | ".join(row) + " |" for row in rows[1:])
    return "\n".join(markdown_rows)


def band_text(pdf_path: Path, page: int, width: float, top: float, bottom: float) -> str:
    """pdftotext -layout of a full-width slice of one page."""
    if bottom <= top:
        return ""
    scale = CROP_DPI / 72
    y = int(top * scale)
    return run_pdftotext(
        pdf_path,
        "-f", str(page), "-l", str(page), "-r", str(CROP_DPI),
        "-x", "0", "-y", str(y),
        "-W", str(int(width * scale) + 1), "-H", str(int(bottom * scale) - y),
    ).split("\f")[0]


def indent_of(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def is_aligned(line: str, page_indent: int) -> bool:
    """True when a line has text lined up in columns."""
    if indent_of(line) >= page_indent + COLUMN_INDENT:
        return True
    return bool(COLUMN_GAP.search(BULLET.sub(r"\1 ", line)))


def find_aligned_runs(lines: list[str]) -> list[tuple[int, int]]:
    """Return (start, end) ranges of lines that form a table-like block.

    A block holds at least two lined-up lines, with at most
    MAX_LINES_BETWEEN_ROWS other lines between two of them.
    """
    page_indent = min((indent_of(line) for line in lines if line.strip()), default=0)
    aligned = [
        index for index, line in enumerate(lines) if line.strip() and is_aligned(line, page_indent)
    ]
    runs: list[tuple[int, int]] = []
    group: list[int] = []
    for index in aligned:
        if group and index - group[-1] - 1 > MAX_LINES_BETWEEN_ROWS:
            if len(group) >= 2:
                runs.append((group[0], group[-1] + 1))
            group = []
        group.append(index)
    if len(group) >= 2:
        runs.append((group[0], group[-1] + 1))
    return runs


def dedent(lines: list[str]) -> list[str]:
    """Remove the indentation all non-blank lines share."""
    indents = [indent_of(line) for line in lines if line.strip()]
    cut = min(indents, default=0)
    return [line[cut:] for line in lines]


def fenced(lines: list[str]) -> str:
    """Keep lined-up text as it is, in a fenced block."""
    body = "\n".join(dedent(lines)).strip("\n")
    fence = "```"
    while fence in body:
        fence += "`"
    return f"{fence}text\n{body}\n{fence}"


def prose(lines: list[str]) -> list[str]:
    """Join a page's plain lines, one line per text line, paragraphs apart."""
    chunks: list[str] = []
    paragraph: list[str] = []
    for line in lines:
        text = " ".join(line.split())
        if text:
            paragraph.append(text)
        elif paragraph:
            chunks.append("\n".join(paragraph))
            paragraph = []
    if paragraph:
        chunks.append("\n".join(paragraph))
    return chunks


def page_to_markdown(page_text: str) -> list[str]:
    """Turn one page of pdftotext -layout output into Markdown chunks."""
    lines = [line.rstrip() for line in page_text.splitlines()]
    chunks: list[str] = []
    cursor = 0
    for start, end in find_aligned_runs(lines):
        chunks.extend(prose(lines[cursor:start]))
        chunks.append(fenced(lines[start:end]))
        cursor = end
    chunks.extend(prose(lines[cursor:]))
    return chunks


def page_with_tables(
    pdf_path: Path,
    number: int,
    page: tuple[float, float, list[Word]],
    tables: list[list[Box]],
) -> list[str]:
    """A page's text above, between and below its tables, and the tables."""
    width, height, words = page
    chunks: list[str] = []
    cursor = 0.0
    for cells in tables:
        x0, top, x1, bottom = table_bbox(cells)
        chunks.extend(page_to_markdown(band_text(pdf_path, number, width, cursor, top)))
        markdown = table_to_markdown(table_rows(cells, words))
        if markdown:
            chunks.append(markdown)
        cursor = max(cursor, bottom)
    chunks.extend(page_to_markdown(band_text(pdf_path, number, width, cursor, height)))
    return chunks


def convert_pdf_to_markdown(pdf_path: Path) -> str:
    """Convert a selectable-text PDF into Markdown text."""
    if not pdf_path.exists():
        raise ConversionError(f"Input PDF does not exist: {pdf_path}")
    if not pdf_path.is_file():
        raise ConversionError(f"Input path is not a file: {pdf_path}")
    if pdf_path.suffix.lower() != ".pdf":
        raise ConversionError(f"Input file must end with .pdf: {pdf_path}")

    pages = run_pdftotext(pdf_path).split("\f")
    if pages and not pages[-1].strip():
        pages.pop()  # pdftotext ends the last page with a form feed too

    try:
        tables_per_page = [find_tables(edges) for edges in drawn_edges(pdf_path)]
    except ConversionError as exc:
        if shutil.which("pdftocairo") is None:
            raise
        print(f"Tables not detected, as text only: {exc}", file=sys.stderr)
        tables_per_page = []
    words_per_page = page_words(pdf_path) if any(tables_per_page) else []

    blocks: list[str] = []
    found_text = False
    for number, page_text in enumerate(pages, start=1):
        tables = tables_per_page[number - 1] if number <= len(tables_per_page) else []
        if tables:
            chunks = page_with_tables(pdf_path, number, words_per_page[number - 1], tables)
        else:
            chunks = page_to_markdown(page_text)
        found_text = found_text or bool(chunks)
        if INCLUDE_PAGE_COMMENTS:
            chunks.insert(0, f"<!-- Page {number} -->")
        if chunks:
            blocks.append("\n\n".join(chunks))

    if not found_text:
        raise ConversionError(
            "No text was extracted. This may be a scanned/image-only PDF; "
            "v1 does not include OCR."
        )

    return "\n\n".join(blocks).rstrip() + "\n"


def default_output_path(pdf_path: Path) -> Path:
    return pdf_path.with_suffix(".md")


def parse_args(argv: Iterable[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Convert a local selectable-text PDF into a Markdown file."
    )
    parser.add_argument(
        "pdf",
        nargs="?",
        default=INPUT_PDF,
        help=f"PDF to convert. Defaults to INPUT_PDF in the script: {INPUT_PDF!r}",
    )
    parser.add_argument(
        "-o",
        "--output",
        default=OUTPUT_MD,
        help="Markdown output path. Defaults to the PDF name with a .md suffix.",
    )
    return parser.parse_args(list(argv))


def main(argv: Iterable[str] = sys.argv[1:]) -> int:
    args = parse_args(argv)

    pdf_path = Path(args.pdf).expanduser().resolve()
    output_path = (
        Path(args.output).expanduser().resolve()
        if args.output
        else default_output_path(pdf_path)
    )

    try:
        markdown = convert_pdf_to_markdown(pdf_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(markdown, encoding="utf-8")
    except ConversionError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"unexpected error: {exc}", file=sys.stderr)
        return 1

    print(f"Wrote {output_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
