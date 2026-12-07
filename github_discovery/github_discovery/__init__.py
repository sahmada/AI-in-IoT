"""GitHub repository discovery module.

Finds public repositories matching a subject, applies quality filters,
deduplicates, ranks, and exports to CSV/JSON.
"""

from .search import (
    GitHubRepoDiscovery,
    RepoResult,
    SearchConfig,
    compute_pushed_since,
)

__all__ = [
    "GitHubRepoDiscovery",
    "RepoResult",
    "SearchConfig",
    "compute_pushed_since",
]
