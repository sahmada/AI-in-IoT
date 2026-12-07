"""Generate a simple self-contained HTML report for discovery results."""

from __future__ import annotations

import html
import json
from pathlib import Path
from typing import List

from .search import RepoResult


def write_html_report(
    results: List[RepoResult],
    note: str,
    output_path: str | Path = "github_repos.html",
) -> Path:
    """Write a browser-viewable HTML table of the results."""
    path = Path(output_path)
    rows_html = []
    for i, r in enumerate(results, 1):
        topics = ", ".join(html.escape(t) for t in r.topics) if r.topics else "—"
        rows_html.append(
            f"""<tr>
<td>{i}</td>
<td><a href="{html.escape(r.url)}" target="_blank" rel="noopener">{html.escape(r.full_name)}</a></td>
<td>{html.escape(r.description[:120] + ("…" if len(r.description) > 120 else ""))}</td>
<td>{html.escape(r.language or "—")}</td>
<td style="text-align:right">{r.stars:,}</td>
<td style="text-align:right">{r.forks:,}</td>
<td>{html.escape(r.updated_at)}</td>
<td>{html.escape(r.license or "—")}</td>
<td>{topics}</td>
<td style="text-align:right">{r.score:.1f}</td>
</tr>"""
        )

    note_escaped = html.escape(note).replace("\n", "<br>")
    content = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>GitHub Repository Discovery Results</title>
<style>
  :root {{ font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif; }}
  body {{ margin: 1.5rem; background: #0d1117; color: #e6edf3; }}
  h1 {{ font-size: 1.4rem; margin-bottom: 0.25rem; }}
  .meta {{ color: #8b949e; font-size: 0.9rem; margin-bottom: 1.25rem; }}
  table {{ border-collapse: collapse; width: 100%; font-size: 0.875rem; }}
  th, td {{ border: 1px solid #30363d; padding: 0.45rem 0.6rem; vertical-align: top; }}
  th {{ background: #161b22; text-align: left; position: sticky; top: 0; }}
  tr:nth-child(even) {{ background: #161b22; }}
  a {{ color: #58a6ff; text-decoration: none; }}
  a:hover {{ text-decoration: underline; }}
  .note {{ margin-top: 1.5rem; padding: 1rem; background: #161b22; border-radius: 6px;
           font-size: 0.8rem; white-space: pre-wrap; color: #8b949e; max-height: 320px; overflow: auto; }}
</style>
</head>
<body>
<h1>GitHub Repository Discovery</h1>
<p class="meta">{len(results)} repositories · sorted by relevance then weighted rank</p>
<table>
<thead>
<tr>
<th>#</th><th>Repository</th><th>Description</th><th>Lang</th>
<th>Stars</th><th>Forks</th><th>Updated</th><th>License</th><th>Topics</th><th>Score</th>
</tr>
</thead>
<tbody>
{"".join(rows_html)}
</tbody>
</table>
<div class="note"><strong>Run note</strong><br>{note_escaped}</div>
</body>
</html>
"""
    path.write_text(content, encoding="utf-8")
    return path
