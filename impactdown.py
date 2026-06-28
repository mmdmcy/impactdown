#!/usr/bin/env python3
"""Convert a local PDF into a Markdown file.

Edit INPUT_PDF below for the simplest use, or run:

    python3 impactdown.py path/to/document.pdf -o path/to/document.md
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Iterable

import pdfplumber
from pdfminer.high_level import extract_text


# Simple mode: put your PDF path here and run `python3 impactdown.py`.
INPUT_PDF = "input.pdf"

# Leave as None to write next to the PDF with a .md suffix.
OUTPUT_MD: str | None = None

# Page comments make it easier to find where extracted text came from.
INCLUDE_PAGE_COMMENTS = True


class ConversionError(Exception):
    """Raised when a PDF cannot be converted cleanly."""


def normalize_cell(value: object) -> str:
    """Return a Markdown-safe table cell."""
    if value is None:
        return ""

    text = str(value)
    text = " ".join(text.split())
    text = text.replace("\\", "\\\\")
    text = text.replace("|", "\\|")
    return text


def table_to_markdown(table: list[list[object]]) -> str:
    """Convert a pdfplumber table into GitHub-style Markdown."""
    rows = [
        [normalize_cell(cell) for cell in row]
        for row in table
        if row and any(normalize_cell(cell) for cell in row)
    ]
    if not rows:
        return ""

    width = max(len(row) for row in rows)
    rows = [row + [""] * (width - len(row)) for row in rows]

    header = rows[0]
    separator = ["---"] * width
    body = rows[1:]

    markdown_rows = [
        "| " + " | ".join(header) + " |",
        "| " + " | ".join(separator) + " |",
    ]
    markdown_rows.extend("| " + " | ".join(row) + " |" for row in body)
    return "\n".join(markdown_rows)


def extract_region_text(
    page: pdfplumber.page.Page, top: float, bottom: float
) -> str:
    """Extract text from a full-width vertical slice of a page."""
    if bottom <= top:
        return ""

    bbox = (page.bbox[0], top, page.bbox[2], bottom)
    return (page.crop(bbox).extract_text(layout=False) or "").strip()


def extract_page_markdown(page: pdfplumber.page.Page, page_number: int) -> str:
    """Extract readable Markdown-ish content from one PDF page."""
    chunks: list[str] = []

    if INCLUDE_PAGE_COMMENTS:
        chunks.append(f"<!-- Page {page_number} -->")

    tables = sorted(page.find_tables(), key=lambda table: (table.bbox[1], table.bbox[0]))
    if tables:
        cursor = page.bbox[1]
        for table in tables:
            x0, top, x1, bottom = table.bbox
            if x1 <= x0 or bottom <= top:
                continue

            text_before = extract_region_text(page, cursor, top)
            if text_before:
                chunks.append(text_before)

            table_md = table_to_markdown(table.extract())
            if table_md:
                chunks.append(table_md)

            cursor = max(cursor, bottom)

        text_after = extract_region_text(page, cursor, page.bbox[3])
        if text_after:
            chunks.append(text_after)
    else:
        text = page.extract_text(layout=False) or ""
        text = text.strip()
        if text:
            chunks.append(text)

    return "\n\n".join(chunks).strip()


def extract_with_pdfplumber(pdf_path: Path) -> str:
    """Extract text and simple tables with pdfplumber."""
    pages: list[str] = []
    with pdfplumber.open(pdf_path) as pdf:
        for index, page in enumerate(pdf.pages, start=1):
            page_md = extract_page_markdown(page, index)
            if page_md:
                pages.append(page_md)
    return "\n\n".join(pages).strip()


def extract_with_pdfminer(pdf_path: Path) -> str:
    """Plain text fallback for PDFs pdfplumber cannot parse well."""
    text = extract_text(str(pdf_path)) or ""
    return text.strip()


def convert_pdf_to_markdown(pdf_path: Path) -> str:
    """Convert a selectable-text PDF into Markdown text."""
    if not pdf_path.exists():
        raise ConversionError(f"Input PDF does not exist: {pdf_path}")
    if not pdf_path.is_file():
        raise ConversionError(f"Input path is not a file: {pdf_path}")
    if pdf_path.suffix.lower() != ".pdf":
        raise ConversionError(f"Input file must end with .pdf: {pdf_path}")

    try:
        markdown = extract_with_pdfplumber(pdf_path)
    except Exception as exc:
        print(f"pdfplumber failed, falling back to pdfminer.six: {exc}", file=sys.stderr)
        markdown = ""

    if not markdown:
        markdown = extract_with_pdfminer(pdf_path)

    if not markdown:
        raise ConversionError(
            "No text was extracted. This may be a scanned/image-only PDF; "
            "v1 does not include OCR."
        )

    return markdown.rstrip() + "\n"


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
