#!/usr/bin/env python3
"""Convert a local PDF into a Markdown file.

Edit INPUT_PDF below for the simplest use, or run:

    python3 impactdown.py path/to/document.pdf -o path/to/document.md
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Iterable


# Simple mode: put your PDF path here and run `python3 impactdown.py`.
INPUT_PDF = "input.pdf"

# Leave as None to write next to the PDF with a .md suffix.
OUTPUT_MD: str | None = None

# Page comments make it easier to find where extracted text came from.
INCLUDE_PAGE_COMMENTS = True

INSTALL_HINT = (
    "pdftotext was not found. Install poppler-utils "
    "(Debian and Ubuntu: sudo apt install poppler-utils; "
    "macOS with Homebrew: brew install poppler)."
)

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


def run_pdftotext(pdf_path: Path) -> str:
    """Return the PDF's text with its layout kept, pages separated by form feeds."""
    executable = shutil.which("pdftotext")
    if executable is None:
        raise ConversionError(INSTALL_HINT)

    result = subprocess.run(
        [executable, "-layout", "-enc", "UTF-8", str(pdf_path), "-"],
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        detail = result.stderr.decode("utf-8", errors="replace").strip()
        raise ConversionError(f"pdftotext could not read {pdf_path}: {detail}")

    return result.stdout.decode("utf-8", errors="replace")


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

    blocks: list[str] = []
    found_text = False
    for number, page_text in enumerate(pages, start=1):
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
