# GitHub Repository Discovery

Python module + thin web UI that finds public GitHub repositories matching a **subject you supply at runtime**, applies quality filters, deduplicates, ranks results, and shows them in a browser table (with CSV/JSON download).

Uses the **official GitHub REST Search API** only — no HTML scraping (no BeautifulSoup, Selenium, etc.).

---

## Features

- **Web interface** – subject, match mode, recency window, result cap, min stars, optional language, output format & file name
- **Match modes**
  - **Both** – subject appears in name, description, or topics
  - **Fixed URL list** – fetch the repositories you list (one URL or `owner/repo` per line)
- **Quality filters** (applied on every run)
  - Minimum stars (default 100)
  - Pushed within a configurable window (default 12 months)
  - Has an open-source license (non-null license in the API response)
  - Excludes forks and archived repositories
  - Drops purely incidental keyword matches
- Configurable result cap (UI default 50, hard max 1000)
- Deduplication by full repository name
- Ranking: GitHub relevance score first; ties broken by weighted blend  
  **stars 0.50 · recency 0.30 · topic match 0.20**
- Auth via `GITHUB_TOKEN` environment variable (falls back to unauthenticated)
- Rate-limit aware (honours `Retry-After` and `X-RateLimit-Reset`)
- Output format (CSV or JSON) always drives the file extension  
  (changing the format updates the file name in the form and on the server)

---

## Requirements

- Python 3.10 or newer
- Dependencies listed in `requirements.txt`:

```text
requests>=2.28.0
pytest>=7.0.0
pytest-mock>=3.10.0
Jinja2>=3.0.0
```

Install them with:

```bash
python -m pip install -r requirements.txt
```

---

## Quick start – Web UI (Windows, PowerShell)

1. Open a terminal in the project root (the folder that contains `github_discovery` and `requirements.txt`).
2. (Recommended) Create and activate a virtual environment:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

3. Install dependencies:

```powershell
python -m pip install -r requirements.txt
```

4. Set a GitHub token (recommended for higher rate limits) and start the server:

```powershell
$env:GITHUB_TOKEN = "ghp_your_token_here"
$env:PYTHONPATH = "."
python -m github_discovery.webapp
```

5. Open a browser at:

**http://127.0.0.1:8765/**

Enter a subject, adjust options, click **Search repositories**.  
Results appear as a sorted table with a download link and the full run note.

Stop the server with `Ctrl+C`.

### Change the port (optional)

```powershell
$env:PORT = "9000"
python -m github_discovery.webapp
```

Default port is **8765**.

---

## Quick start – Web UI (Linux / macOS)

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt

export GITHUB_TOKEN=ghp_your_token_here
export PYTHONPATH=.
python -m github_discovery.webapp
# → http://127.0.0.1:8765/
```

---

## VS Code + virtual environment (Windows)

1. **File → Open Folder…** and select the project root.
2. Terminal → New Terminal.
3. Create venv and activate:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

4. `Ctrl+Shift+P` → **Python: Select Interpreter** → choose `.\.venv\Scripts\python.exe`.
5. Install deps:

```powershell
python -m pip install -r requirements.txt
```

6. Set token and run:

```powershell
$env:GITHUB_TOKEN = "ghp_your_token_here"
$env:PYTHONPATH = "."
python -m github_discovery.webapp
```

7. Open **http://127.0.0.1:8765/** in your browser.

Optional: add `.vscode/launch.json` so you can press **F5**:

```json
{
  "version": "0.2.0",
  "configurations": [
    {
      "name": "GitHub Discovery Web",
      "type": "debugpy",
      "request": "launch",
      "module": "github_discovery.webapp",
      "env": {
        "PYTHONPATH": "${workspaceFolder}",
        "GITHUB_TOKEN": "ghp_your_token_here",
        "PORT": "8765"
      },
      "console": "integratedTerminal"
    }
  ]
}
```

---

## CLI usage

```bash
# Linux / macOS
export PYTHONPATH=.
python -m github_discovery.cli -s "vector database" --cap 50 --format json -o results.json --html

# Windows PowerShell
$env:PYTHONPATH = "."
python -m github_discovery.cli -s "vector database" --cap 50 --format json -o results.json --html
```

Useful flags: `--match-mode urls`, `--url`, `--pushed-months`, `--min-stars`, `--language`, `--cap`, `--format`, `-o`, `--html`.

---

## Project layout

```
github_discovery/
  __init__.py
  search.py       # core discovery, filters, ranking, export
  cli.py          # command-line interface
  webapp.py       # thin HTTP server + form handling (default port 8765)
  report.py       # standalone HTML report helper
  templates/
    index.html    # search form (format ↔ filename extension sync)
    results.html  # results table + run note + download link
tests/
  test_search.py  # filters, dedup, ranking, CSV/JSON
  test_webapp.py  # form parsing, templates, handler
requirements.txt
README.md
```

---

## Output format and file name

- Choose **CSV** or **JSON** in the form.
- The **Output file name** field updates its extension automatically when you change the format.
- On the server, the extension is always forced to match the selected format  
  (e.g. leaving `github_repos.csv` but choosing JSON produces `github_repos.json` with JSON content).

---

## Tests

```bash
# with venv activated and PYTHONPATH set
python -m pytest tests/ -v
```

19 tests cover quality filters, exclusions, result cap, deduplication, weighted ordering, CSV/JSON writers, and web page rendering of the results table and output note.

---

## Notes and limits

- Search API returns at most **1 000** results per query.
- Unauthenticated: ~10 search requests/minute; authenticated: ~30/minute.
- The app backs off automatically on 403/429 responses.
- Subject is required for “Both topics + name/description” mode; the UI prompts if it is missing.
- Fixed URL mode requires at least one repository URL / `owner/repo`.
- Do not commit real tokens. Prefer environment variables or a local (gitignored) `.env` if you add one.

---

## License / usage

This project is provided as sample code for discovering public repositories via the official GitHub API. Respect GitHub’s Terms of Service and rate limits.
