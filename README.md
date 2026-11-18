# ImpactDown

Codename: ImpactDown.

A small local-only Python script for converting a selectable-text PDF into a
Markdown file. It deliberately avoids Azure, MCP, cloud APIs, LLMs, OCR, and the
full Microsoft MarkItDown project structure.

## Install

It needs Python 3.9 or newer and Poppler's `pdftotext` and `pdftocairo`
(both in the same package), and no Python packages:

```bash
sudo apt install poppler-utils   # Debian and Ubuntu
brew install poppler             # macOS with Homebrew
```

When one of them is missing, the script says so and names the package.

## Use

Convert a PDF and write `document.md` next to it:

```bash
python3 impactdown.py /path/to/document.pdf
```

Choose the output file:

```bash
python3 impactdown.py /path/to/document.pdf -o /path/to/document.md
```

Or edit the constants at the top of `impactdown.py`:

```python
INPUT_PDF = "input.pdf"
OUTPUT_MD = None
```

Then run:

```bash
python3 impactdown.py
```

## What It Handles

- Normal PDFs with selectable text
- Multi-page PDFs
- Tables drawn with ruling lines, converted to GitHub-style Markdown tables
  (found from the lines `pdftocairo -svg` draws, cell text from the word
  positions `pdftotext -bbox-layout` gives)
- Other text lined up in columns (borderless tables, forms, multi-column
  pages), kept as it is in a fenced `text` block so the columns stay readable

## Limits

- Scanned/image-only PDFs need OCR, which is intentionally not included in v1.
- Markdown cannot perfectly preserve arbitrary PDF layout.
- Only tables with drawn ruling lines become Markdown tables; a table without
  them stays as lined-up text. Merged cells leave empty cells beside them, and
  text placed beside a ruled table (not above or below it) is left out.
- Complex tables may need manual cleanup after conversion.

## License

MIT
