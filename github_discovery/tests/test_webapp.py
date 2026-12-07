"""Tests for the thin web layer: form handling, results table, output note."""

from __future__ import annotations

import json
from io import BytesIO
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from github_discovery.search import RepoResult, SearchConfig
from github_discovery.webapp import (
    DiscoveryHandler,
    build_config_from_form,
    parse_form,
    render,
)


# ---------------------------------------------------------------------------
# Unit helpers
# ---------------------------------------------------------------------------

def test_parse_form_basic():
    body = b"subject=machine+learning&match_mode=both&cap=30"
    form = parse_form(body)
    assert form["subject"] == "machine learning"
    assert form["match_mode"] == "both"
    assert form["cap"] == "30"


def test_build_config_from_form_defaults():
    form = {
        "subject": "rag",
        "match_mode": "both",
        "pushed_months": "6",
        "cap": "25",
        "min_stars": "100",
        "output_format": "json",
        "output_path": "out.json",
    }
    cfg = build_config_from_form(form)
    assert cfg.subject == "rag"
    assert cfg.match_mode == "both"
    assert cfg.pushed_months == 6
    assert cfg.result_cap == 25
    assert cfg.output_format == "json"
    assert cfg.min_stars == 100


def test_build_config_urls_mode():
    form = {
        "subject": "",
        "match_mode": "urls",
        "urls": "https://github.com/owner/repo1\nowner/repo2",
        "cap": "10",
        "output_format": "csv",
        "output_path": "list.csv",
    }
    cfg = build_config_from_form(form)
    assert cfg.match_mode == "urls"
    assert len(cfg.urls) == 2
    assert "owner/repo2" in cfg.urls


# ---------------------------------------------------------------------------
# Template rendering (results table + note)
# ---------------------------------------------------------------------------

def test_results_template_renders_table_and_note():
    results = [
        RepoResult(
            full_name="org/alpha",
            name="alpha",
            url="https://github.com/org/alpha",
            description="A solid library for testing",
            language="Python",
            stars=1500,
            forks=40,
            updated_at="2025-11-01",
            owner="org",
            license="MIT",
            topics=["testing", "python"],
            score=88.5,
            rank_score=0.9,
        ),
        RepoResult(
            full_name="org/beta",
            name="beta",
            url="https://github.com/org/beta",
            description="Another project",
            language="Go",
            stars=300,
            forks=12,
            updated_at="2025-10-15",
            owner="org",
            license="Apache-2.0",
            topics=["go"],
            score=72.0,
            rank_score=0.6,
        ),
    ]
    note = (
        "GitHub Repository Discovery – Run Note\n"
        "Search queries used:\n"
        "  - testing in:name,description,topics stars:>=100 ...\n"
        "Result cap in effect: 50\n"
        "Ranking: Primary API relevance; tie-break weights stars=0.50, recency=0.30, topic_match=0.20"
    )
    html = render(
        "results.html",
        results=results,
        note=note,
        count=2,
        download_url="/download/out.csv",
        output_format="csv",
    )
    assert "org/alpha" in html
    assert "org/beta" in html
    assert "A solid library for testing" in html
    assert "1,500" in html or "1500" in html
    assert "Run note" in html
    assert "stars=0.50" in html
    assert "Result cap in effect: 50" in html
    assert 'href="/download/out.csv"' in html
    assert "<table>" in html
    assert "New search" in html


def test_index_template_prompts_for_subject():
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
        error="Please enter a subject before searching",
    )
    assert "Please enter a subject" in html
    assert 'name="subject"' in html
    assert 'name="match_mode"' in html
    assert 'name="cap"' in html


# ---------------------------------------------------------------------------
# Integration-style: mocked discovery through handler
# ---------------------------------------------------------------------------

class FakeHandler(DiscoveryHandler):
    """Minimal subclass that lets us feed a pre-built request body."""

    def __init__(self, method: str, path: str, body: bytes = b""):
        self.command = method
        self.path = path
        self.headers = {"Content-Length": str(len(body))}
        self.rfile = BytesIO(body)
        self.wfile = BytesIO()
        self._status: int | None = None
        self._headers_sent: dict = {}

    def send_response(self, code: int, message: str | None = None) -> None:
        self._status = code

    def send_header(self, key: str, value: str) -> None:
        self._headers_sent[key] = value

    def end_headers(self) -> None:
        pass

    def address_string(self) -> str:
        return "test"


def test_post_search_requires_subject():
    body = b"subject=&match_mode=both&cap=10&output_format=csv&output_path=t.csv"
    h = FakeHandler("POST", "/search", body)
    h.do_POST()
    assert h._status == 400
    out = h.wfile.getvalue().decode("utf-8")
    assert "subject" in out.lower()


@patch("github_discovery.webapp.GitHubRepoDiscovery")
def test_post_search_renders_results(mock_cls):
    mock_instance = MagicMock()
    mock_instance.run.return_value = (
        [
            RepoResult(
                full_name="test/repo",
                name="repo",
                url="https://github.com/test/repo",
                description="Test description",
                language="Python",
                stars=200,
                forks=5,
                updated_at="2025-12-01",
                owner="test",
                license="MIT",
                topics=["test"],
                score=50.0,
            )
        ],
        "Run note with queries and cap=20",
    )
    out_file = Path("/tmp/github_discovery_web_test.csv")
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text("full_name\ntest/repo\n")
    mock_instance.write_output.return_value = out_file
    mock_cls.return_value = mock_instance

    body = (
        b"subject=test&match_mode=both&cap=20&min_stars=100"
        b"&pushed_months=12&output_format=csv&output_path=test.csv"
    )
    h = FakeHandler("POST", "/search", body)
    h.do_POST()
    assert h._status == 200
    html = h.wfile.getvalue().decode("utf-8")
    assert "test/repo" in html
    assert "Test description" in html
    assert "Run note with queries and cap=20" in html
    assert "<table>" in html
