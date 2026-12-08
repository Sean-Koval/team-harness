"""The close-ticket gate: a ticket may close only when every required CI check is green on the head commit."""


def can_close(required: set[str], runs: list[dict], head: str) -> bool:
    """`runs` is every check run on the PR, oldest first: {"name", "sha", "conclusion"}.

    A re-run replaces the earlier result, so only the latest run of a check on `head` counts.
    """
    latest = {r["name"]: r["conclusion"] for r in runs if r["sha"] == head}
    return all(latest.get(name) == "success" for name in required)
