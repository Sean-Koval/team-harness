"""A plausible bug, kept on purpose: it reads the latest run of each check on any commit, not only on the head.

A green run on an older commit then closes the ticket while the head commit is red or still running. Example tests
that push one commit never see it; the property test finds it.
"""


def can_close(required: set[str], runs: list[dict], head: str) -> bool:
    latest = {r["name"]: r["conclusion"] for r in runs}
    return all(latest.get(name) == "success" for name in required)
