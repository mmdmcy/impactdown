# ImpactDown

Codename: ImpactDown.

A small local-only Python script for converting a selectable-text PDF into a
Markdown file. It deliberately avoids Azure, MCP, cloud APIs, LLMs, OCR, and the
full Microsoft MarkItDown project structure.

## Install

```bash
cd impactdown
python3 -m venv .venv
. .venv/bin/activate
python3 -m pip install -r requirements.txt
```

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
- Simple detected tables, converted to GitHub-style Markdown tables
- Plain text fallback when table-aware extraction fails

## Limits

- Scanned/image-only PDFs need OCR, which is intentionally not included in v1.
- Markdown cannot perfectly preserve arbitrary PDF layout.
- Complex tables may need manual cleanup after conversion.

## License

MIT
