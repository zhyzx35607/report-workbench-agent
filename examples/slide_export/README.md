# Slide export smoke sample

The smoke uses the existing `examples/weekly-sales.csv` sample to create a completed report in a temporary SQLite store. It opens that saved report through the workbench history UI, configures and inspects the rendered presentation preview, downloads the PowerPoint, and verifies the saved report remains unchanged.

Run it with Python 3.11 or later, LibreOffice Impress available as `libreoffice` or `soffice`, and Poppler's `pdftotext`:

```bash
export TMPDIR="$PWD/.tmp"
mkdir -p "$TMPDIR"
python3 -m venv "$TMPDIR/venv"
"$TMPDIR/venv/bin/python" -m pip install -e '.[slide-smoke]'
"$TMPDIR/venv/bin/python" -m pip install 'playwright==1.50.0'
export PLAYWRIGHT_BROWSERS_PATH="$TMPDIR/playwright-browsers"
export PLAYWRIGHT_CHROMIUM_DOWNLOAD_HOST="https://playwright.download.prss.microsoft.com/dbazure/download/playwright"
"$TMPDIR/venv/bin/python" -m playwright install chromium
"$TMPDIR/venv/bin/python" scripts/smoke-slide-export.py
```

The smoke environment pins Playwright 1.50.0 and uses Microsoft's Chromium download host so the browser artifact is fetched from the same CDN as this verification run. It starts the real FastAPI application on a temporary loopback port, creates a workspace-scoped saved report from the weekly sales sample, then opens that saved report in headless Chromium and uses the actual presentation controls and preview before downloading. It checks selected and excluded slides, preview cards, ordering, edited titles, layout formatting, editable table cells and native charts, the image-fallback label, and date/filter/source speaker notes. LibreOffice converts the downloaded `.pptx` to PDF in headless mode; `pdftotext` checks rendered slide content and the script compares the PDF page count with the exported slide count. It confirms the saved report JSON is identical before and after export. Chromium, LibreOffice Impress, and Poppler's `pdftotext` are required.
