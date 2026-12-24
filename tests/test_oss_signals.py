"""Unit and smoke tests for the deterministic OSS evidence engine."""

import unittest

from oss_signals import (
    build_oss_evidence,
    classify_pr_impact,
    normalize_graphql_prs,
    normalize_rest_search_items,
    repo_reach_factor,
)
from transform import convert_github_data_to_text


class TestClassifyPrImpact(unittest.TestCase):
    def test_graphql_diff_stats_substantive(self):
        self.assertEqual(
            classify_pr_impact(
                "Validate trace exists in link_prompts_to_trace",
                additions=42,
                deletions=8,
                changed_files=3,
            ),
            "substantive",
        )

    def test_graphql_diff_stats_minor_doc_pr(self):
        self.assertEqual(
            classify_pr_impact(
                "docs: fix typo in README",
                additions=2,
                deletions=2,
                changed_files=1,
            ),
            "minor",
        )

    def test_graphql_large_doc_only_pr_capped_when_small(self):
        self.assertEqual(
            classify_pr_impact(
                "docs: update installation snippet",
                additions=15,
                deletions=5,
                changed_files=1,
            ),
            "minor",
        )

    def test_rest_fallback_title_heuristics(self):
        self.assertEqual(
            classify_pr_impact("feat(channel): add Discord Bot channel package"),
            "substantive",
        )
        self.assertEqual(
            classify_pr_impact("docs(license): add MIT LICENSE"),
            "minor",
        )
        self.assertEqual(
            classify_pr_impact("Adjust timeout configuration"),
            "standard",
        )


class TestBuildOssEvidence(unittest.TestCase):
    def test_filters_self_owned_repos_case_insensitively(self):
        raw_items = [
            {
                "repository_url": "https://api.github.com/repos/ZibranXO/clasp",
                "number": 4,
                "title": "feat: add fallback",
                "html_url": "https://github.com/zibranxo/clasp/pull/4",
            },
            {
                "repository_url": "https://api.github.com/repos/mlflow/mlflow",
                "number": 24303,
                "title": "Validate trace exists in link_prompts_to_trace",
                "html_url": "https://github.com/mlflow/mlflow/pull/24303",
            },
        ]
        prs = normalize_rest_search_items(raw_items)
        evidence = build_oss_evidence(
            username="zibranxo",
            merged_prs=prs,
            repo_metadata={"mlflow/mlflow": {"stars": 20000, "forks": 4500}},
        )

        self.assertEqual(evidence["total_external_merged_prs"], 1)
        self.assertEqual(evidence["self_repo_merged_prs_excluded"], 1)
        self.assertEqual(evidence["unique_external_repos"], 1)
        self.assertEqual(evidence["high_impact_repos_1000_plus_stars"], 1)
        self.assertEqual(evidence["repositories"][0]["repo"], "mlflow/mlflow")

    def test_anti_gaming_established_fix_beats_zero_star_typo_spam(self):
        spam_prs = [
            {
                "repo": "friend/empty-repo",
                "owner": "friend",
                "number": i,
                "title": f"docs: fix typo {i}",
                "url": f"https://github.com/friend/empty-repo/pull/{i}",
                "additions": 1,
                "deletions": 1,
                "changed_files": 1,
            }
            for i in range(1, 11)
        ]
        spam_evidence = build_oss_evidence(
            username="alice",
            merged_prs=spam_prs,
            repo_metadata={"friend/empty-repo": {"stars": 0, "forks": 0}},
            source="graphql",
        )

        core_fix_evidence = build_oss_evidence(
            username="bob",
            merged_prs=[
                {
                    "repo": "mlflow/mlflow",
                    "owner": "mlflow",
                    "number": 24303,
                    "title": "Validate trace exists in link_prompts_to_trace",
                    "url": "https://github.com/mlflow/mlflow/pull/24303",
                    "additions": 55,
                    "deletions": 12,
                    "changed_files": 3,
                }
            ],
            repo_metadata={"mlflow/mlflow": {"stars": 20000, "forks": 4500}},
            source="graphql",
        )

        self.assertGreater(
            core_fix_evidence["signal_index"],
            spam_evidence["signal_index"] * 3,
        )
        self.assertEqual(spam_evidence["impact_breakdown"]["minor"], 10)
        self.assertEqual(core_fix_evidence["impact_breakdown"]["substantive"], 1)

    def test_diversity_and_reviews_boost_signal(self):
        single_repo = build_oss_evidence(
            username="dev",
            merged_prs=[
                {
                    "repo": "org/repo-a",
                    "owner": "org",
                    "number": i,
                    "title": f"fix: bug {i}",
                    "url": f"https://github.com/org/repo-a/pull/{i}",
                    "additions": 25,
                    "deletions": 5,
                    "changed_files": 2,
                }
                for i in range(4)
            ],
            repo_metadata={"org/repo-a": {"stars": 500}},
            source="graphql",
        )

        diverse_with_reviews = build_oss_evidence(
            username="dev",
            merged_prs=[
                {
                    "repo": f"org/repo-{i}",
                    "owner": "org",
                    "number": i,
                    "title": f"fix: bug {i}",
                    "url": f"https://github.com/org/repo-{i}/pull/{i}",
                    "additions": 25,
                    "deletions": 5,
                    "changed_files": 2,
                }
                for i in range(4)
            ],
            repo_metadata={f"org/repo-{i}": {"stars": 500} for i in range(4)},
            source="graphql",
            pr_review_count=6,
        )

        self.assertLess(
            diverse_with_reviews["top_repo_share"], single_repo["top_repo_share"]
        )
        self.assertGreater(
            diverse_with_reviews["signal_index"], single_repo["signal_index"]
        )

    def test_graphql_normalization_extracts_diff_stats_and_metadata(self):
        nodes = [
            {
                "number": 10,
                "title": "feat: add streaming mode",
                "url": "https://github.com/acme/tool/pull/10",
                "mergedAt": "2026-10-01T12:00:00Z",
                "additions": 120,
                "deletions": 20,
                "changedFiles": 5,
                "repository": {
                    "nameWithOwner": "acme/tool",
                    "owner": {"login": "acme"},
                    "stargazerCount": 1500,
                    "forkCount": 200,
                    "description": "Fast CLI tool",
                    "isFork": False,
                    "isArchived": False,
                    "primaryLanguage": {"name": "Go"},
                    "licenseInfo": {"spdxId": "MIT"},
                },
            }
        ]
        prs, meta = normalize_graphql_prs(nodes)
        self.assertEqual(len(prs), 1)
        self.assertEqual(prs[0]["additions"], 120)
        self.assertEqual(meta["acme/tool"]["stars"], 1500)
        self.assertEqual(meta["acme/tool"]["language"], "Go")

    def test_reach_factor_is_monotonic_and_bounded(self):
        self.assertLess(repo_reach_factor(0), repo_reach_factor(10))
        self.assertLess(repo_reach_factor(10), repo_reach_factor(100))
        self.assertLess(repo_reach_factor(100), repo_reach_factor(1000))
        self.assertLess(repo_reach_factor(1000), repo_reach_factor(20000))
        self.assertEqual(repo_reach_factor(50000), repo_reach_factor(1000000))


class TestTransformBackwardCompatibility(unittest.TestCase):
    def test_renders_legacy_cache_without_external_contributions(self):
        legacy = {
            "profile": {"username": "demo", "public_repos": 3},
            "projects": [
                {
                    "name": "demo-app",
                    "description": "A demo app",
                    "github_url": "https://github.com/demo/demo-app",
                    "project_type": "self_project",
                    "contributor_count": 1,
                    "author_commit_count": 12,
                    "github_details": {"stars": 0, "forks": 0, "language": "Python"},
                }
            ],
        }
        rendered = convert_github_data_to_text(legacy)
        self.assertIn("Project Type: self_project", rendered)
        self.assertIn("Contributors: 1", rendered)
        self.assertIn("Author Commits: 12", rendered)
        self.assertNotIn("External Open Source Contributions", rendered)

    def test_renders_external_contributions_section(self):
        evidence = build_oss_evidence(
            username="zibranxo",
            merged_prs=[
                {
                    "repo": "mlflow/mlflow",
                    "owner": "mlflow",
                    "number": 24303,
                    "title": "Validate trace exists in link_prompts_to_trace",
                    "url": "https://github.com/mlflow/mlflow/pull/24303",
                    "additions": 35,
                    "deletions": 4,
                    "changed_files": 2,
                }
            ],
            repo_metadata={
                "mlflow/mlflow": {"stars": 20000, "forks": 4500, "language": "Python"}
            },
            source="graphql",
        )
        rendered = convert_github_data_to_text(
            {
                "profile": {"username": "zibranxo"},
                "projects": [],
                "external_contributions": evidence,
            }
        )
        self.assertIn("External Open Source Contributions (Merged PRs):", rendered)
        self.assertIn("mlflow/mlflow", rendered)
        self.assertIn("20000 stars", rendered)
        self.assertIn("[+35/-4, 2 files]", rendered)
        self.assertIn("Deterministic OSS Signal Index:", rendered)


if __name__ == "__main__":
    unittest.main()
