"""
Thin web interface for GitHub repository discovery.

Uses only the standard library (http.server) + Jinja2 (already present).
Reuses the core GitHubRepoDiscovery / SearchConfig logic.
"""

from __future__ import annotations

import os
import sys
import tempfile
import traceback
import urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from jinja2 import Environment, FileSystemLoader, select_autoescape

from .search import GitHubRepoDiscovery, RepoResult, SearchConfig

# ---------------------------------------------------------------------------
# Paths & Jinja
# ---------------------------------------------------------------------------

PACKAGE_DIR = Path(__file__).resolve().parent
TEMPLATE_DIR = PACKAGE_DIR / "templates"
OUTPUT_DIR = Path(os.environ.get("GITHUB_DISCOVERY_OUTPUT", tempfile.gettempdir())) / "github_discovery_web"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

env = Environment(
    loader=FileSystemLoader(str(TEMPLATE_DIR)),
    autoescape=select_autoescape(["html", "xml"]),
)


def render(template_name: str, **ctx: Any) -> str:
    return env.get_template(template_name).render(**ctx)


# ---------------------------------------------------------------------------
# Form helpers
# ---------------------------------------------------------------------------

def parse_form(body: bytes) -> Dict[str, str]:
    data = urllib.parse.parse_qs(body.decode("utf-8", errors="replace"), keep_blank_values=True)
    return {k: (v[0] if v else "") for k, v in data.items()}


def build_config_from_form(form: Dict[str, str]) -> SearchConfig:
    subject = (form.get("subject") or "").strip()
    match_mode = form.get("match_mode") or "both"
    urls_raw = form.get("urls") or ""
    urls = [u.strip() for u in urls_raw.replace(",", "\n").splitlines() if u.strip()]

    try:
        pushed_months = int(form.get("pushed_months") or 12)
    except ValueError:
        pushed_months = 12
    try:
        cap = int(form.get("cap") or 50)
    except ValueError:
        cap = 50
    try:
        min_stars = int(form.get("min_stars") or 100)
    except ValueError:
        min_stars = 100

    language = (form.get("language") or "").strip() or None
    output_format = form.get("output_format") or "csv"
    if output_format not in ("csv", "json"):
        output_format = "csv"
    output_name = (form.get("output_path") or f"github_repos.{output_format}").strip()
    # Always force the extension to match the selected format
    # (e.g. user left github_repos.csv but chose JSON → become github_repos.json)
    stem = Path(output_name).stem or "github_repos"
    output_name = f"{stem}.{output_format}"
    output_path = str(OUTPUT_DIR / Path(output_name).name)

    return SearchConfig(
        subject=subject,
        match_mode=match_mode,
        urls=urls,
        pushed_months=max(1, pushed_months),
        result_cap=max(1, min(cap, 1000)),
        output_format=output_format,
        output_path=output_path,
        min_stars=max(0, min_stars),
        language=language,
    )


# ---------------------------------------------------------------------------
# Handler
# ---------------------------------------------------------------------------

class DiscoveryHandler(BaseHTTPRequestHandler):
    server_version = "GitHubDiscovery/1.0"

    def log_message(self, fmt: str, *args: Any) -> None:
        sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    def _send(self, status: int, body: str, content_type: str = "text/html; charset=utf-8") -> None:
        data = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _send_file(self, path: Path, content_type: str, download_name: str) -> None:
        if not path.is_file():
            self._send(404, "File not found")
            return
        data = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Content-Disposition", f'attachment; filename="{download_name}"')
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if path in ("/", "/index", "/index.html"):
            html = render(
                "index.html",
                subject="",
                match_mode="both",
                urls="",
                pushed_months=12,
                cap=50,
                min_stars=100,
                language="",
                output_format="csv",
                output_path="github_repos.csv",
                error=None,
            )
            self._send(200, html)
            return

        if path.startswith("/download/"):
            name = Path(path).name
            # only allow files we wrote under OUTPUT_DIR
            target = OUTPUT_DIR / name
            if not target.is_file() or target.resolve().parent != OUTPUT_DIR.resolve():
                self._send(404, "File not found")
                return
            ctype = "application/json" if name.endswith(".json") else "text/csv"
            self._send_file(target, ctype, name)
            return

        self._send(404, "Not found")

    def do_POST(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path != "/search":
            self._send(404, "Not found")
            return

        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length) if length else b""
        form = parse_form(body)

        try:
            config = build_config_from_form(form)
        except Exception as e:
            html = render(
                "index.html",
                subject=form.get("subject", ""),
                match_mode=form.get("match_mode", "both"),
                urls=form.get("urls", ""),
                pushed_months=form.get("pushed_months", 12),
                cap=form.get("cap", 50),
                min_stars=form.get("min_stars", 100),
                language=form.get("language", ""),
                output_format=form.get("output_format", "csv"),
                output_path=form.get("output_path", "github_repos.csv"),
                error=str(e),
            )
            self._send(400, html)
            return

        # Subject required for both mode
        if config.match_mode == "both" and not config.subject:
            html = render(
                "index.html",
                subject="",
                match_mode="both",
                urls=form.get("urls", ""),
                pushed_months=config.pushed_months,
                cap=config.result_cap,
                min_stars=config.min_stars,
                language=config.language or "",
                output_format=config.output_format,
                output_path=Path(config.output_path).name,
                error="Please enter a subject before searching (required for “Both topics + name/description” mode).",
            )
            self._send(400, html)
            return

        if config.match_mode == "urls" and not config.urls:
            html = render(
                "index.html",
                subject=config.subject,
                match_mode="urls",
                urls="",
                pushed_months=config.pushed_months,
                cap=config.result_cap,
                min_stars=config.min_stars,
                language=config.language or "",
                output_format=config.output_format,
                output_path=Path(config.output_path).name,
                error="Please provide at least one repository URL when using Fixed URL list mode.",
            )
            self._send(400, html)
            return

        try:
            discovery = GitHubRepoDiscovery(config)
            results, note = discovery.run()
            out_path = discovery.write_output(results, note)
            download_name = out_path.name
            download_url = f"/download/{download_name}"
        except Exception as e:
            tb = traceback.format_exc()
            html = render(
                "index.html",
                subject=config.subject,
                match_mode=config.match_mode,
                urls="\n".join(config.urls),
                pushed_months=config.pushed_months,
                cap=config.result_cap,
                min_stars=config.min_stars,
                language=config.language or "",
                output_format=config.output_format,
                output_path=Path(config.output_path).name,
                error=f"Search failed: {e}\n\n{tb}",
            )
            self._send(500, html)
            return

        html = render(
            "results.html",
            results=results,
            note=note,
            count=len(results),
            download_url=download_url,
            output_format=config.output_format,
        )
        self._send(200, html)


def create_app_handler() -> type:
    """Return the request handler class (useful for tests)."""
    return DiscoveryHandler


def run_server(host: str = "127.0.0.1", port: int = 8765) -> None:
    server = HTTPServer((host, port), DiscoveryHandler)
    print(f"GitHub Discovery web UI → http://{host}:{port}/")
    print(f"Output files written under {OUTPUT_DIR}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down.")
        server.server_close()


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8765))
    run_server(port=port)
