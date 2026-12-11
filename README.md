# ImpactDown

ImpactDown converts a PDF with selectable text into a Markdown file. It runs locally with Python and Poppler's `pdftotext` and `pdftocairo`, and does not use OCR, cloud services or language models.


## Layout

- `impactdown.py`: The whole program. It is one file, and it uses only the Python standard library.
- `README.md`, `LICENSE`: Project information.


## Status

| Check                                                                    | Linux | macOS | Windows |
|--------------------------------------------------------------------------|-------|-------|---------|
| Parse of `impactdown.py` with the `ast` module, Python 3.13          | Y     | N     | N       |
| `python3 impactdown.py --help`                                           | Y     | N     | N       |
| Conversion of a generated one-page PDF with a ruled table to Markdown     | Y     | N     | N       |

N: not run there. The check PDF was made for the test and is not in the repository.


## Install

It needs Python 3.9 or newer and Poppler's `pdftotext` and `pdftocairo`, which come in one package:

```sh
sudo apt install poppler-utils   # Debian and Ubuntu
brew install poppler             # macOS with Homebrew
```

The script says which tool is missing and names the package.


## Use

```sh
python3 impactdown.py /path/to/document.pdf
```

This writes `document.md` next to the PDF. To choose the output file:

```sh
python3 impactdown.py /path/to/document.pdf -o /path/to/document.md
```

Without a PDF argument, the script reads `INPUT_PDF` and `OUTPUT_MD` from the constants at the top of `impactdown.py`.


## Conversion

- Each page starts with a `<!-- Page N -->` comment, so the text can be traced to its page.
- A table with drawn ruling lines becomes a GitHub-style Markdown table. The lines come from `pdftocairo -svg`, and the cell text from the word positions of `pdftotext -bbox-layout`.
- Other text lined up in columns is kept as it is, in a fenced `text` block, so the columns stay readable.


## Limits

- Scanned or image-only PDFs need OCR, which is not included.
- Markdown cannot keep every layout of a PDF.
- Only tables with ruling lines become Markdown tables. Merged cells leave empty cells, and text beside a ruled table, rather than above or below it, is left out.
- Complex tables may need manual cleanup.


## TODO

- OCR for scanned PDFs, as a separate step.


## License

MIT, see [LICENSE](LICENSE).
