"""
GitHub repository discovery using the official REST Search API.

- Subject and match mode supplied at runtime.
- Quality filters: stars >= 100, recent push, has license, not fork, not archived.
- Configurable result cap (default 200, hard API max 1000).
- Deduplication by full_name.
- Ranking: primary by API relevance score; ties broken by weighted
  stars (0.5) + recency (0.3) + topic-match (0.2).
"""

from __future__ import annotations

import csv
import json
import os
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple
from urllib.parse import quote_plus

import requests

# ---------------------------------------------------------------------------
# Constants & helpers
# ---------------------------------------------------------------------------

GITHUB_API = "https://api.github.com"
SEARCH_ENDPOINT = f"{GITHUB_API}/search/repositories"
REPO_ENDPOINT = f"{GITHUB_API}/repos"

# Weights for secondary ranking when relevance scores tie
WEIGHT_STARS = 0.50
WEIGHT_RECENCY = 0.30
WEIGHT_TOPIC = 0.20

DEFAULT_CAP = 200
MAX_API_RESULTS = 1000
PER_PAGE = 100


def compute_pushed_since(months: int = 12) -> str:
    """Return YYYY-MM-DD for the start of the push window."""
    if months < 1:
        months = 12
    dt = datetime.now(timezone.utc) - timedelta(days=30 * months)
    return dt.strftime("%Y-%m-%d")


@dataclass
class SearchConfig:
    """Runtime configuration for a discovery run."""

    subject: str = ""
    match_mode: str = "both"  # "both" | "urls"
    urls: List[str] = field(default_factory=list)
    pushed_months: int = 12
    result_cap: int = DEFAULT_CAP
    output_format: str = "csv"  # "csv" | "json"
    output_path: str = "github_repos.csv"
    min_stars: int = 100
    language: Optional[str] = None  # optional extra filter
    token_env: str = "GITHUB_TOKEN"

    def validate(self) -> None:
        if self.match_mode == "both" and not self.subject.strip():
            raise ValueError(
                "Subject is required when match_mode='both'. "
                "Provide a subject at runtime."
            )
        if self.match_mode == "urls" and not self.urls:
            raise ValueError("At least one repository URL is required for match_mode='urls'.")
        if self.result_cap < 1:
            self.result_cap = DEFAULT_CAP
        if self.result_cap > MAX_API_RESULTS:
            self.result_cap = MAX_API_RESULTS
        if self.output_format not in ("csv", "json"):
            raise ValueError("output_format must be 'csv' or 'json'")


@dataclass
class RepoResult:
    """Normalized repository record."""

    full_name: str
    name: str
    url: str
    description: str
    language: Optional[str]
    stars: int
    forks: int
    updated_at: str  # ISO date of last push / update
    owner: str
    license: Optional[str]
    topics: List[str]
    score: float = 0.0  # API relevance score
    # computed for ranking
    topic_match: float = 0.0
    rank_score: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["topics"] = ",".join(self.topics) if self.topics else ""
        return d


class GitHubRepoDiscovery:
    """Discover, filter, rank and export public GitHub repositories."""

    def __init__(self, config: SearchConfig):
        self.config = config
        self.config.validate()
        self.session = requests.Session()
        token = os.environ.get(config.token_env)
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "GitHubRepoDiscovery/1.0",
        }
        if token:
            headers["Authorization"] = f"Bearer {token}"
        self.session.headers.update(headers)
        self.queries_used: List[str] = []
        self.notes: List[str] = []
        self.rate_limit_hits = 0

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def run(self) -> Tuple[List[RepoResult], str]:
        """Execute discovery and return (results, output_note)."""
        if self.config.match_mode == "urls":
            raw = self._fetch_by_urls()
        else:
            raw = self._search_by_subject()

        filtered = self._apply_quality_filters(raw)
        deduped = self._deduplicate(filtered)
        ranked = self._rank(deduped)
        capped = ranked[: self.config.result_cap]

        note = self._build_note(len(raw), len(filtered), len(deduped), len(capped))
        return capped, note

    def write_output(self, results: List[RepoResult], note: str) -> Path:
        """Write results + note to the configured path."""
        path = Path(self.config.output_path)
        path.parent.mkdir(parents=True, exist_ok=True)

        rows = [r.to_dict() for r in results]
        if self.config.output_format == "json":
            payload = {
                "note": note,
                "count": len(rows),
                "repositories": rows,
            }
            path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        else:
            fieldnames = [
                "full_name",
                "name",
                "url",
                "description",
                "language",
                "stars",
                "forks",
                "updated_at",
                "owner",
                "license",
                "topics",
                "score",
                "rank_score",
            ]
            with path.open("w", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
                writer.writeheader()
                for row in rows:
                    writer.writerow(row)
            # companion note file
            note_path = path.with_suffix(".note.txt")
            note_path.write_text(note, encoding="utf-8")

        return path

    # ------------------------------------------------------------------
    # Search / fetch
    # ------------------------------------------------------------------

    def _build_search_query(self) -> str:
        subject = self.config.subject.strip()
        # Quote multi-word subjects
        if " " in subject:
            kw = f'"{subject}"'
        else:
            kw = subject

        parts = [
            kw,
            "in:name,description,topics",
            f"stars:>={self.config.min_stars}",
            "fork:false",
            "archived:false",
            f"pushed:>={compute_pushed_since(self.config.pushed_months)}",
        ]
        if self.config.language:
            parts.append(f"language:{self.config.language}")

        q = " ".join(parts)
        self.queries_used.append(q)
        return q

    def _search_by_subject(self) -> List[Dict[str, Any]]:
        q = self._build_search_query()
        items: List[Dict[str, Any]] = []
        page = 1
        remaining = min(self.config.result_cap * 2, MAX_API_RESULTS)  # over-fetch a bit for filtering

        while remaining > 0 and page <= 10:  # 10 * 100 = 1000 max
            per_page = min(PER_PAGE, remaining)
            params = {
                "q": q,
                "per_page": per_page,
                "page": page,
                # default sort = best match (relevance / score)
            }
            data = self._request_json(SEARCH_ENDPOINT, params)
            if data is None:
                break
            batch = data.get("items") or []
            if not batch:
                break
            items.extend(batch)
            remaining -= len(batch)
            total = data.get("total_count", 0)
            if len(items) >= total or len(batch) < per_page:
                break
            page += 1
            # polite pause
            time.sleep(0.3)

        if data and data.get("incomplete_results"):
            self.notes.append("GitHub reported incomplete_results=true for the search.")
        return items

    def _fetch_by_urls(self) -> List[Dict[str, Any]]:
        items = []
        for url in self.config.urls:
            owner_repo = self._parse_repo_url(url)
            if not owner_repo:
                self.notes.append(f"Could not parse URL: {url}")
                continue
            owner, repo = owner_repo
            endpoint = f"{REPO_ENDPOINT}/{owner}/{repo}"
            data = self._request_json(endpoint)
            if data:
                # normalize to look like search item
                data["score"] = 1.0
                items.append(data)
            time.sleep(0.2)
        return items

    @staticmethod
    def _parse_repo_url(url: str) -> Optional[Tuple[str, str]]:
        url = url.strip().rstrip("/")
        # support https://github.com/owner/repo or owner/repo
        if "github.com/" in url:
            parts = url.split("github.com/")[-1].split("/")
        else:
            parts = url.split("/")
        if len(parts) >= 2:
            return parts[0], parts[1]
        return None

    def _request_json(
        self, url: str, params: Optional[Dict[str, Any]] = None, max_retries: int = 5
    ) -> Optional[Dict[str, Any]]:
        for attempt in range(max_retries):
            try:
                resp = self.session.get(url, params=params, timeout=30)
            except requests.RequestException as e:
                self.notes.append(f"Request error: {e}")
                time.sleep(2 ** attempt)
                continue

            if resp.status_code == 200:
                return resp.json()

            if resp.status_code in (403, 429):
                self.rate_limit_hits += 1
                retry_after = resp.headers.get("Retry-After")
                reset = resp.headers.get("X-RateLimit-Reset")
                wait = 60
                if retry_after:
                    try:
                        wait = int(retry_after)
                    except ValueError:
                        pass
                elif reset:
                    try:
                        wait = max(0, int(reset) - int(time.time()) + 1)
                    except ValueError:
                        pass
                self.notes.append(
                    f"Rate limited (status {resp.status_code}). Waiting {wait}s "
                    f"(attempt {attempt + 1}/{max_retries})."
                )
                time.sleep(min(wait, 120))
                continue

            if resp.status_code == 422:
                self.notes.append(f"Validation error (422): {resp.text[:200]}")
                return None

            self.notes.append(f"HTTP {resp.status_code}: {resp.text[:200]}")
            return None
        return None

    # ------------------------------------------------------------------
    # Filtering / ranking
    # ------------------------------------------------------------------

    def _apply_quality_filters(self, items: List[Dict[str, Any]]) -> List[RepoResult]:
        results: List[RepoResult] = []
        subject_lower = self.config.subject.lower().strip() if self.config.subject else ""
        for item in items:
            # API already applied most qualifiers; still guard
            if item.get("fork"):
                continue
            if item.get("archived"):
                continue
            stars = item.get("stargazers_count") or 0
            if stars < self.config.min_stars:
                continue

            license_info = item.get("license")
            license_key = None
            if isinstance(license_info, dict):
                license_key = license_info.get("spdx_id") or license_info.get("key") or license_info.get("name")
            if not license_key or license_key in ("NOASSERTION", "NONE"):
                continue

            # Incidental keyword check: require subject appears in name, description or topics
            if subject_lower and self.config.match_mode == "both":
                name = (item.get("name") or "").lower()
                desc = (item.get("description") or "").lower()
                topics = [t.lower() for t in (item.get("topics") or [])]
                if (
                    subject_lower not in name
                    and subject_lower not in desc
                    and not any(subject_lower in t or t in subject_lower for t in topics)
                ):
                    # also allow multi-word partial
                    words = subject_lower.split()
                    if not any(w in name or w in desc for w in words if len(w) > 2):
                        continue

            full_name = item.get("full_name") or ""
            owner = (item.get("owner") or {}).get("login") or full_name.split("/")[0]
            topics_list = item.get("topics") or []
            topic_match = 0.0
            if subject_lower and topics_list:
                matches = sum(1 for t in topics_list if subject_lower in t.lower() or t.lower() in subject_lower)
                topic_match = min(1.0, matches / max(1, len(topics_list)))

            updated = item.get("pushed_at") or item.get("updated_at") or ""
            results.append(
                RepoResult(
                    full_name=full_name,
                    name=item.get("name") or "",
                    url=item.get("html_url") or f"https://github.com/{full_name}",
                    description=(item.get("description") or "")[:500],
                    language=item.get("language"),
                    stars=stars,
                    forks=item.get("forks_count") or 0,
                    updated_at=updated[:10] if updated else "",
                    owner=owner,
                    license=license_key,
                    topics=topics_list,
                    score=float(item.get("score") or 0.0),
                    topic_match=topic_match,
                )
            )
        return results

    def _deduplicate(self, results: List[RepoResult]) -> List[RepoResult]:
        seen: Dict[str, RepoResult] = {}
        for r in results:
            key = r.full_name.lower()
            if key not in seen or r.score > seen[key].score:
                seen[key] = r
        return list(seen.values())

    def _rank(self, results: List[RepoResult]) -> List[RepoResult]:
        """Sort by API score desc, then by weighted secondary score."""
        if not results:
            return results

        max_stars = max((r.stars for r in results), default=1) or 1
        now = datetime.now(timezone.utc)

        def recency_score(r: RepoResult) -> float:
            if not r.updated_at:
                return 0.0
            try:
                dt = datetime.fromisoformat(r.updated_at.replace("Z", "+00:00"))
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                days = max(0, (now - dt).days)
                # 0 days -> 1.0, 365 days -> ~0
                return max(0.0, 1.0 - days / 365.0)
            except Exception:
                return 0.0

        for r in results:
            star_n = r.stars / max_stars
            rec = recency_score(r)
            r.rank_score = (
                WEIGHT_STARS * star_n
                + WEIGHT_RECENCY * rec
                + WEIGHT_TOPIC * r.topic_match
            )

        # Primary: score (relevance), secondary: rank_score
        results.sort(key=lambda r: (r.score, r.rank_score), reverse=True)
        return results

    def _build_note(
        self, raw_count: int, filtered_count: int, deduped_count: int, final_count: int
    ) -> str:
        lines = [
            "GitHub Repository Discovery – Run Note",
            f"Generated: {datetime.now(timezone.utc).isoformat()}",
            "",
            "Search queries used:",
        ]
        for q in self.queries_used:
            lines.append(f"  - {q}")
        if not self.queries_used and self.config.match_mode == "urls":
            lines.append("  - (fixed URL list mode – no search query)")
        lines.extend(
            [
                "",
                "Qualifiers applied:",
                f"  - stars:>= {self.config.min_stars}",
                f"  - pushed:>= {compute_pushed_since(self.config.pushed_months)} "
                f"(window = {self.config.pushed_months} months)",
                "  - fork:false, archived:false",
                "  - license present (non-null SPDX/key after API response filter)",
                f"  - match mode: {self.config.match_mode}",
                "",
                f"Result cap in effect: {self.config.result_cap}",
                f"Raw items retrieved: {raw_count}",
                f"After quality filters: {filtered_count}",
                f"After deduplication: {deduped_count}",
                f"Final results written: {final_count}",
                "",
                "Ranking:",
                "  Primary: GitHub Search API relevance score (best match).",
                f"  Tie-break weights: stars={WEIGHT_STARS}, "
                f"recency={WEIGHT_RECENCY}, topic_match={WEIGHT_TOPIC}",
                "",
            ]
        )
        if self.rate_limit_hits:
            lines.append(f"Rate-limit responses encountered: {self.rate_limit_hits}")
        if self.notes:
            lines.append("Additional notes:")
            for n in self.notes:
                lines.append(f"  - {n}")
        return "\n".join(lines)
