"""Pure, deterministic open-source contribution signal engine.

Turns raw merged pull requests (from either GitHub GraphQL or the REST Search
fallback) into anti-gaming, impact-weighted evidence that the evaluator LLM can
consume consistently with lower run-to-run variance.

No network calls, no LLM calls, and no extra dependencies.
"""

from __future__ import annotations

import math
import re
from collections import defaultdict
from typing import Any, Dict, List, Optional

# PR titles matching these patterns are treated as minor/low-complexity when
# diff stats are unavailable or small.
_MINOR_TITLE_RE = re.compile(
    r"(?i)(^\s*(docs?|style|chore|typo|readme|license|format|ci|build)\b"
    r"|\b(fix(?:es|ed)?\s+typo|update\s+readme|docstring|comment\s+only"
    r"|bump\s+version|formatting|whitespace)\b)"
)

_SUBSTANTIVE_TITLE_RE = re.compile(
    r"(?i)(^\s*(feat|fix|perf|refactor|security|revert)\b"
    r"|\b(implement|bug\s*fix|validate|optimize|support|resolve|migrate"
    r"|memory\s+leak|race\s+condition|crash|regression)\b)"
)

_IMPACT_WEIGHTS = {
    "substantive": 1.0,
    "standard": 0.6,
    "minor": 0.25,
}

# Soft cap on how many PRs per external repo are echoed into the LLM prompt.
MAX_SAMPLE_PRS_PER_REPO = 3
MAX_REPOS_IN_SUMMARY = 10


def classify_pr_impact(
    title: str,
    additions: Optional[int] = None,
    deletions: Optional[int] = None,
    changed_files: Optional[int] = None,
) -> str:
    """Classify a merged PR as 'substantive', 'standard', or 'minor'.

    Uses real diff stats when available (GraphQL path) and falls back cleanly
    to conservative title heuristics (unauthenticated REST path).
    """
    title = title or ""
    has_diff_stats = (
        additions is not None and deletions is not None and changed_files is not None
    )
    is_minor_title = bool(_MINOR_TITLE_RE.search(title))
    is_substantive_title = bool(_SUBSTANTIVE_TITLE_RE.search(title))

    if has_diff_stats:
        total_lines = max(0, int(additions)) + max(0, int(deletions))
        files = max(0, int(changed_files))

        if is_minor_title and total_lines < 40 and files <= 2:
            return "minor"
        if total_lines < 5 and files <= 1:
            return "minor"
        if total_lines >= 20 or files >= 2:
            return "substantive"
        return "standard"

    # REST fallback (no diff stats available).
    if is_minor_title:
        return "minor"
    if is_substantive_title:
        return "substantive"
    return "standard"


def repo_reach_factor(stars: int) -> float:
    """Logarithmically scaled repository reach multiplier.

    Continuous and smoothly bounded so high-star repositories carry much more
    weight than 0-star repos without letting a single typo in a mega-repo
    saturate the entire score:
      0 stars -> 0.25 | 10 -> ~0.82 | 100 -> ~1.35 | 1k -> ~1.90 | 20k -> ~2.62
    """
    safe_stars = max(0, int(stars or 0))
    return round(0.25 + 0.55 * min(4.5, math.log10(safe_stars + 1)), 4)


def _evidence_tier(signal_index: float, total_external_prs: int) -> str:
    if total_external_prs == 0 or signal_index <= 0:
        return "none"
    if signal_index < 15:
        return "minimal"
    if signal_index < 35:
        return "emerging"
    if signal_index < 60:
        return "moderate"
    if signal_index < 80:
        return "strong"
    return "exceptional"


def _repo_from_api_url(repository_url: str) -> str:
    """Convert 'https://api.github.com/repos/owner/repo' -> 'owner/repo'."""
    if not repository_url:
        return ""
    marker = "/repos/"
    if marker in repository_url:
        return repository_url.split(marker, 1)[1].strip("/")
    return repository_url.strip("/")


def normalize_rest_search_items(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Normalize items from /search/issues?q=author:X+type:pr+is:merged."""
    normalized: List[Dict[str, Any]] = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        repo_full_name = _repo_from_api_url(item.get("repository_url", ""))
        if not repo_full_name or "/" not in repo_full_name:
            continue
        owner = repo_full_name.split("/", 1)[0]
        normalized.append(
            {
                "repo": repo_full_name,
                "owner": owner,
                "number": item.get("number"),
                "title": item.get("title", ""),
                "url": item.get("html_url", ""),
                "merged_at": (item.get("pull_request") or {}).get("merged_at")
                or item.get("closed_at"),
                "additions": None,
                "deletions": None,
                "changed_files": None,
            }
        )
    return normalized


def normalize_graphql_prs(
    nodes: List[Dict[str, Any]],
) -> tuple[List[Dict[str, Any]], Dict[str, Dict[str, Any]]]:
    """Normalize pullRequests nodes from GitHub GraphQL API.

    Returns (normalized_prs, repo_metadata_map).
    """
    normalized: List[Dict[str, Any]] = []
    repo_metadata: Dict[str, Dict[str, Any]] = {}

    for node in nodes or []:
        if not isinstance(node, dict):
            continue
        repo = node.get("repository") or {}
        repo_full_name = repo.get("nameWithOwner", "")
        if not repo_full_name or "/" not in repo_full_name:
            continue
        owner = (repo.get("owner") or {}).get("login") or repo_full_name.split("/", 1)[
            0
        ]

        normalized.append(
            {
                "repo": repo_full_name,
                "owner": owner,
                "number": node.get("number"),
                "title": node.get("title", ""),
                "url": node.get("url", ""),
                "merged_at": node.get("mergedAt"),
                "additions": node.get("additions"),
                "deletions": node.get("deletions"),
                "changed_files": node.get("changedFiles"),
            }
        )

        if repo_full_name not in repo_metadata:
            primary_lang = repo.get("primaryLanguage") or {}
            license_info = repo.get("licenseInfo") or {}
            repo_metadata[repo_full_name] = {
                "stars": repo.get("stargazerCount", 0),
                "forks": repo.get("forkCount", 0),
                "language": primary_lang.get("name"),
                "description": repo.get("description"),
                "license": license_info.get("spdxId"),
                "is_fork": repo.get("isFork", False),
                "is_archived": repo.get("isArchived", False),
            }

    return normalized, repo_metadata


def build_oss_evidence(
    username: str,
    merged_prs: List[Dict[str, Any]],
    repo_metadata: Optional[Dict[str, Dict[str, Any]]] = None,
    *,
    source: str = "rest_search",
    pr_review_count: int = 0,
    total_reported_merged_prs: Optional[int] = None,
) -> Dict[str, Any]:
    """Build deterministic, anti-gaming OSS contribution evidence.

    Filters out self-owned repositories (case-insensitive), weights each PR by
    impact tier and logarithmic repo reach, applies per-repo diminishing returns
    to discourage PR farming, and outputs a bounded 0-100 Signal Index.
    """
    username_lower = (username or "").strip().lower()
    repo_meta_lookup = {
        k.lower(): v for k, v in (repo_metadata or {}).items() if isinstance(v, dict)
    }

    by_repo: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    self_repo_pr_count = 0

    for pr in merged_prs or []:
        repo_name = (pr.get("repo") or "").strip()
        if not repo_name or "/" not in repo_name:
            continue
        owner = (pr.get("owner") or repo_name.split("/", 1)[0]).strip()
        if owner.lower() == username_lower:
            self_repo_pr_count += 1
            continue

        impact = classify_pr_impact(
            title=pr.get("title", ""),
            additions=pr.get("additions"),
            deletions=pr.get("deletions"),
            changed_files=pr.get("changed_files"),
        )
        enriched_pr = {
            "number": pr.get("number"),
            "title": pr.get("title", ""),
            "url": pr.get("url", ""),
            "merged_at": pr.get("merged_at"),
            "impact": impact,
            "additions": pr.get("additions"),
            "deletions": pr.get("deletions"),
            "changed_files": pr.get("changed_files"),
        }
        by_repo[repo_name].append(enriched_pr)

    repo_summaries: List[Dict[str, Any]] = []
    impact_counts = {"substantive": 0, "standard": 0, "minor": 0}
    raw_repo_score_sum = 0.0
    high_impact_repo_count = 0
    established_repo_count = 0
    total_external_prs = 0

    for repo_name, prs in by_repo.items():
        meta = repo_meta_lookup.get(repo_name.lower(), {})
        stars = int(meta.get("stars") or 0)
        forks = int(meta.get("forks") or 0)

        effective_prs = 0.0
        repo_substantive = 0
        for pr in prs:
            tier = pr["impact"]
            impact_counts[tier] += 1
            effective_prs += _IMPACT_WEIGHTS[tier]
            if tier == "substantive":
                repo_substantive += 1

        # Diminishing returns per repository: discourages farming many PRs in a
        # single repo over contributing substantive fixes to established repos.
        volume_factor = math.log1p(effective_prs)
        reach = repo_reach_factor(stars)
        repo_score = round(volume_factor * reach, 3)

        if stars >= 1000:
            high_impact_repo_count += 1
        if stars >= 100:
            established_repo_count += 1

        total_external_prs += len(prs)
        raw_repo_score_sum += repo_score

        # Show the strongest PRs first in the prompt summary.
        sorted_prs = sorted(
            prs,
            key=lambda p: (
                _IMPACT_WEIGHTS[p["impact"]],
                (p.get("additions") or 0) + (p.get("deletions") or 0),
            ),
            reverse=True,
        )

        repo_summaries.append(
            {
                "repo": repo_name,
                "url": f"https://github.com/{repo_name}",
                "merged_pr_count": len(prs),
                "substantive_pr_count": repo_substantive,
                "stars": stars,
                "forks": forks,
                "language": meta.get("language"),
                "description": meta.get("description"),
                "license": meta.get("license"),
                "is_archived": meta.get("is_archived", False),
                "metadata_fetched": bool(meta),
                "impact_score": repo_score,
                "sample_prs": sorted_prs[:MAX_SAMPLE_PRS_PER_REPO],
            }
        )

    repo_summaries.sort(
        key=lambda r: (r["impact_score"], r["stars"], r["merged_pr_count"]),
        reverse=True,
    )

    unique_external_repos = len(repo_summaries)
    top_repo_share = (
        round(max(r["merged_pr_count"] for r in repo_summaries) / total_external_prs, 2)
        if total_external_prs > 0
        else 0.0
    )

    diversity_bonus = (
        round(min(3.0, 0.75 * math.log1p(unique_external_repos - 1)), 3)
        if unique_external_repos > 1
        else 0.0
    )
    safe_reviews = max(0, int(pr_review_count or 0))
    review_bonus = (
        round(min(4.0, 0.8 * math.log1p(safe_reviews)), 3) if safe_reviews > 0 else 0.0
    )

    raw_total = raw_repo_score_sum + diversity_bonus + review_bonus
    # Smoothly saturate to [0, 100].
    signal_index = (
        round(100.0 * (1.0 - math.exp(-raw_total / 6.0)), 1) if raw_total > 0 else 0.0
    )
    tier = _evidence_tier(signal_index, total_external_prs)

    return {
        "source": source,
        "total_external_merged_prs": total_external_prs,
        "self_repo_merged_prs_excluded": self_repo_pr_count,
        "unique_external_repos": unique_external_repos,
        "established_repos_100_plus_stars": established_repo_count,
        "high_impact_repos_1000_plus_stars": high_impact_repo_count,
        "impact_breakdown": impact_counts,
        "top_repo_share": top_repo_share,
        "pr_review_count": safe_reviews,
        "signal_index": signal_index,
        "evidence_tier": tier,
        "truncated_by_api_limit": (
            total_reported_merged_prs is not None
            and total_reported_merged_prs > len(merged_prs or [])
        ),
        "repositories": repo_summaries[:MAX_REPOS_IN_SUMMARY],
    }
