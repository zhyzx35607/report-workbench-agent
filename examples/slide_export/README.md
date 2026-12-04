# Slide export smoke sample

The smoke uses the saved-report API with the existing `examples/weekly-sales.csv` sample. It creates a completed report in a temporary SQLite store, opens its presentation metadata, previews the selected slides through the application response, downloads the PowerPoint, and verifies the saved report remains unchanged.

Run it with Python 3.11 or later, the project dependencies, and LibreOffice Impress available as `libreoffice` or `soffice`:

```bash
python3 -m venv "$TMPDIR/venv"
"$TMPDIR/venv/bin/python" -m pip install -e .
"$TMPDIR/venv/bin/python" scripts/smoke-slide-export.py
```

The smoke starts the real FastAPI application on a temporary loopback port, uses a workspace-scoped report, and stores its database and rendered PDF under a temporary directory. The app renders its selected slide cards in the browser before the user downloads. The smoke reads the report's presentation metadata and prepares the same chosen slide titles and order before requesting the download. LibreOffice converts the downloaded `.pptx` to PDF in headless mode. The script checks the rendered page count against the slide count and reports editable text, native chart, image-export label, and speaker-note content found in the downloaded deck. It confirms the saved report JSON is identical before and after export. It exits with a clear prerequisite message when LibreOffice is unavailable.
