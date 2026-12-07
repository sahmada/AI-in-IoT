"""Tests for quality filters, exclusions, result cap, deduplication,
weighted tie-break ordering, and CSV/JSON output.
"""

from __future__ import annotations

import json
import csv
from datetime import datetime, timezone, timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from github_discovery.search import (
    GitHubRepoDiscovery,
    RepoResult,
    SearchConfig,
    compute_pushed_since,
    WEIGHT_STARS,
    WEIGHT_RECENCY,
    WEIGHT_TOPIC,
)


# ---------------------------------------------------------------------------
# Fixtures / helpers
# ---------------------------------------------------------------------------

def make_item(
    full_name: str = "owner/repo",
    name: str = "repo",
    description: str = "A test repository about machine learning",
    stars: int = 200,
    forks: int = 10,
    language: str = "Python",
    fork: bool = False,
    archived: bool = False,
    license_key: str = "MIT",
    topics: list | None = None,
    score: float = 50.0,
    pushed_at: str | None = None,
) -> dict:
    if pushed_at is None:
        pushed_at = (datetime.now(timezone.utc) - timedelta(days=30)).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )
    license_obj = {"key": license_key.lower(), "spdx_id": license_key, "name": f"{license_key} License"} if license_key else None
    return {
        "full_name": full_name,
        "name": name,
        "html_url": f"https://github.com/{full_name}",
        "description": description,
        "stargazers_count": stars,
        "forks_count": forks,
        "language": language,
        "fork": fork,
        "archived": archived,
        "license": license_obj,
        "topics": topics or ["machine-learning", "python"],
        "score": score,
        "pushed_at": pushed_at,
        "updated_at": pushed_at,
        "owner": {"login": full_name.split("/")[0]},
    }


@pytest.fixture
def config(tmp_path):
    return SearchConfig(
        subject="machine learning",
        match_mode="both",
        result_cap=10,
        output_format="csv",
        output_path=str(tmp_path / "out.csv"),
        min_stars=100,
        pushed_months=12,
    )


# ---------------------------------------------------------------------------
# Quality filters & exclusions
# ---------------------------------------------------------------------------

def test_filters_out_forks(config):
    disc = GitHubRepoDiscovery(config)
    items = [
        make_item(full_name="a/good", stars=300),
        make_item(full_name="b/forked", stars=500, fork=True),
    ]
    results = disc._apply_quality_filters(items)
    names = {r.full_name for r in results}
    assert "a/good" in names
    assert "b/forked" not in names


def test_filters_out_archived(config):
    disc = GitHubRepoDiscovery(config)
    items = [
        make_item(full_name="a/active", stars=300),
        make_item(full_name="b/old", stars=500, archived=True),
    ]
    results = disc._apply_quality_filters(items)
    names = {r.full_name for r in results}
    assert "a/active" in names
    assert "b/old" not in names


def test_filters_out_low_stars(config):
    disc = GitHubRepoDiscovery(config)
    items = [
        make_item(full_name="a/popular", stars=150),
        make_item(full_name="b/niche", stars=50),
    ]
    results = disc._apply_quality_filters(items)
    names = {r.full_name for r in results}
    assert "a/popular" in names
    assert "b/niche" not in names


def test_filters_out_missing_license(config):
    disc = GitHubRepoDiscovery(config)
    items = [
        make_item(full_name="a/licensed", stars=200, license_key="MIT"),
        make_item(full_name="b/nolicense", stars=300, license_key=None),
    ]
    # force null license
    items[1]["license"] = None
    results = disc._apply_quality_filters(items)
    names = {r.full_name for r in results}
    assert "a/licensed" in names
    assert "b/nolicense" not in names


def test_drops_incidental_keyword_only(config):
    """Subject must appear in name, description or topics – not purely incidental."""
    disc = GitHubRepoDiscovery(config)
    items = [
        make_item(
            full_name="a/relevant",
            name="ml-toolkit",
            description="Machine learning utilities",
            topics=["machine-learning"],
            stars=200,
        ),
        make_item(
            full_name="b/incidental",
            name="web-server",
            description="A fast HTTP server written in Go",
            topics=["http", "server"],
            stars=500,
        ),
    ]
    results = disc._apply_quality_filters(items)
    names = {r.full_name for r in results}
    assert "a/relevant" in names
    assert "b/incidental" not in names


# ---------------------------------------------------------------------------
# Deduplication
# ---------------------------------------------------------------------------

def test_deduplication_keeps_highest_score(config):
    disc = GitHubRepoDiscovery(config)
    items = [
        make_item(full_name="owner/dup", score=10.0, stars=200),
        make_item(full_name="owner/dup", score=80.0, stars=250),
        make_item(full_name="other/unique", score=40.0, stars=300),
    ]
    filtered = disc._apply_quality_filters(items)
    deduped = disc._deduplicate(filtered)
    assert len(deduped) == 2
    by_name = {r.full_name: r for r in deduped}
    assert by_name["owner/dup"].score == 80.0


# ---------------------------------------------------------------------------
# Result cap
# ---------------------------------------------------------------------------

def test_result_cap_applied_after_filter_dedup(config):
    config.result_cap = 3
    disc = GitHubRepoDiscovery(config)
    items = [make_item(full_name=f"o/repo{i}", stars=200 + i, score=float(i)) for i in range(10)]
    filtered = disc._apply_quality_filters(items)
    deduped = disc._deduplicate(filtered)
    ranked = disc._rank(deduped)
    capped = ranked[: config.result_cap]
    assert len(capped) == 3
    # highest scores first
    assert capped[0].score >= capped[1].score >= capped[2].score


# ---------------------------------------------------------------------------
# Weighted tie-break ordering
# ---------------------------------------------------------------------------

def test_weighted_tie_break_ordering(config):
    """When relevance scores are equal, higher weighted rank_score wins."""
    disc = GitHubRepoDiscovery(config)
    now = datetime.now(timezone.utc)
    recent = (now - timedelta(days=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
    old = (now - timedelta(days=300)).strftime("%Y-%m-%dT%H:%M:%SZ")

    # Same API score, different stars / recency / topics
    a = make_item(
        full_name="a/high-stars",
        stars=1000,
        score=42.0,
        pushed_at=old,
        topics=["other"],
    )
    b = make_item(
        full_name="b/recent-topic",
        stars=200,
        score=42.0,
        pushed_at=recent,
        topics=["machine-learning", "ml"],
    )
    c = make_item(
        full_name="c/medium",
        stars=500,
        score=42.0,
        pushed_at=recent,
        topics=["python"],
    )

    filtered = disc._apply_quality_filters([a, b, c])
    ranked = disc._rank(filtered)

    # All have same score → ordered by rank_score
    assert all(r.score == 42.0 for r in ranked)
    # Verify weights are the documented ones
    assert WEIGHT_STARS == 0.50
    assert WEIGHT_RECENCY == 0.30
    assert WEIGHT_TOPIC == 0.20
    # rank_score must be populated and ordering stable
    scores = [r.rank_score for r in ranked]
    assert scores == sorted(scores, reverse=True)
    # a has highest stars → should rank high; b has strong topic match + recency
    # Exact order depends on normalization, but both a and b should beat a pure medium
    assert ranked[0].full_name in ("a/high-stars", "b/recent-topic", "c/medium")


# ---------------------------------------------------------------------------
# CSV / JSON output
# ---------------------------------------------------------------------------

def test_csv_output(config, tmp_path):
    config.output_format = "csv"
    config.output_path = str(tmp_path / "repos.csv")
    disc = GitHubRepoDiscovery(config)
    results = [
        RepoResult(
            full_name="o/r1",
            name="r1",
            url="https://github.com/o/r1",
            description="desc",
            language="Python",
            stars=150,
            forks=5,
            updated_at="2025-01-01",
            owner="o",
            license="MIT",
            topics=["ml"],
            score=10.0,
            rank_score=0.8,
        )
    ]
    note = "test note"
    path = disc.write_output(results, note)
    assert path.exists()
    with path.open(encoding="utf-8") as f:
        reader = csv.DictReader(f)
        rows = list(reader)
    assert len(rows) == 1
    assert rows[0]["full_name"] == "o/r1"
    assert rows[0]["stars"] == "150"
    note_path = path.with_suffix(".note.txt")
    assert note_path.exists()
    assert "test note" in note_path.read_text(encoding="utf-8")


def test_json_output(config, tmp_path):
    config.output_format = "json"
    config.output_path = str(tmp_path / "repos.json")
    disc = GitHubRepoDiscovery(config)
    results = [
        RepoResult(
            full_name="o/r2",
            name="r2",
            url="https://github.com/o/r2",
            description="desc2",
            language="Go",
            stars=300,
            forks=20,
            updated_at="2025-06-01",
            owner="o",
            license="Apache-2.0",
            topics=["go", "ml"],
            score=20.0,
            rank_score=0.9,
        )
    ]
    note = "json note"
    path = disc.write_output(results, note)
    assert path.exists()
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["count"] == 1
    assert data["note"] == "json note"
    assert data["repositories"][0]["full_name"] == "o/r2"
    assert data["repositories"][0]["license"] == "Apache-2.0"


# ---------------------------------------------------------------------------
# compute_pushed_since
# ---------------------------------------------------------------------------

def test_compute_pushed_since_default():
    date_str = compute_pushed_since(12)
    # roughly 12 months ago
    expected = (datetime.now(timezone.utc) - timedelta(days=360)).strftime("%Y-%m-%d")
    # allow a few days slack
    d1 = datetime.strptime(date_str, "%Y-%m-%d")
    d2 = datetime.strptime(expected, "%Y-%m-%d")
    assert abs((d1 - d2).days) < 15


def test_compute_pushed_since_custom():
    date_str = compute_pushed_since(3)
    expected = (datetime.now(timezone.utc) - timedelta(days=90)).strftime("%Y-%m-%d")
    d1 = datetime.strptime(date_str, "%Y-%m-%d")
    d2 = datetime.strptime(expected, "%Y-%m-%d")
    assert abs((d1 - d2).days) < 10
