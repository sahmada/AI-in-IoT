#!/usr/bin/env python3
"""Command-line interface for GitHub repository discovery."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .search import GitHubRepoDiscovery, SearchConfig, compute_pushed_since
from .report import write_html_report


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Discover public GitHub repositories matching a subject "
        "with quality filters and export to CSV/JSON."
    )
    p.add_argument(
        "--subject",
        "-s",
        default="",
        help="Subject / topic keywords (required for match-mode=both).",
    )
    p.add_argument(
        "--match-mode",
        choices=["both", "urls"],
        default="both",
        help="both = topic tags + name/description keywords; "
        "urls = fetch the explicit repository URLs provided.",
    )
    p.add_argument(
        "--url",
        action="append",
        dest="urls",
        default=[],
        help="Repository URL or owner/repo (repeatable). Used with --match-mode urls.",
    )
    p.add_argument(
        "--pushed-months",
        type=int,
        default=12,
        help="Only include repos pushed within the last N months (default 12).",
    )
    p.add_argument(
        "--cap",
        type=int,
        default=200,
        help="Maximum number of results after filtering/dedup (default 200, max 1000).",
    )
    p.add_argument(
        "--min-stars",
        type=int,
        default=100,
        help="Minimum star count (default 100).",
    )
    p.add_argument(
        "--language",
        default=None,
        help="Optional language filter (e.g. Python).",
    )
    p.add_argument(
        "--format",
        choices=["csv", "json"],
        default="csv",
        dest="output_format",
        help="Output format (default csv).",
    )
    p.add_argument(
        "--output",
        "-o",
        default="github_repos.csv",
        help="Output file path.",
    )
    p.add_argument(
        "--token-env",
        default="GITHUB_TOKEN",
        help="Environment variable holding the GitHub token (default GITHUB_TOKEN).",
    )
    p.add_argument(
        "--html",
        action="store_true",
        help="Also write a self-contained HTML report viewable in a browser.",
    )
    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.match_mode == "both" and not args.subject.strip():
        print(
            "Error: --subject is required when --match-mode=both.\n"
            "Example: python -m github_discovery.cli -s 'machine learning' --cap 50",
            file=sys.stderr,
        )
        return 2

    config = SearchConfig(
        subject=args.subject,
        match_mode=args.match_mode,
        urls=args.urls or [],
        pushed_months=args.pushed_months,
        result_cap=args.cap,
        output_format=args.output_format,
        output_path=args.output,
        min_stars=args.min_stars,
        language=args.language,
        token_env=args.token_env,
    )

    discovery = GitHubRepoDiscovery(config)
    results, note = discovery.run()
    out_path = discovery.write_output(results, note)

    print(note)
    print()
    print(f"Wrote {len(results)} repositories to {out_path}")

    if args.html:
        html_path = Path(args.output).with_suffix(".html")
        write_html_report(results, note, html_path)
        print(f"HTML report: {html_path}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
