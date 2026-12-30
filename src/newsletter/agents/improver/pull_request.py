"""Safe GitHub Pull Request creator (NEVER merges directly to main)."""

from __future__ import annotations

import httpx


def open_improvement_pr(
    *,
    repo_full_name: str,
    head_branch: str,
    base_branch: str = "main",
    title: str,
    body: str,
    github_token: str,
    client: httpx.Client | None = None,
) -> dict[str, object]:
    """Open a pull request via GitHub REST API using GITHUB_TOKEN."""
    if not github_token:
        raise RuntimeError("GITHUB_TOKEN is required to open an improvement PR.")
    owns_client = client is None
    http = client or httpx.Client(timeout=15.0)
    try:
        resp = http.post(
            f"https://api.github.com/repos/{repo_full_name}/pulls",
            headers={
                "Authorization": f"Bearer {github_token}",
                "Accept": "application/vnd.github+json",
            },
            json={
                "title": title,
                "head": head_branch,
                "base": base_branch,
                "body": body,
            },
        )
        resp.raise_for_status()
        return dict(resp.json())
    finally:
        if owns_client:
            http.close()
