"""Property: a ticket never closes without a green CI receipt on the head commit.

Runs under pytest. GATE_IMPL picks the module under test (default `gate`); `GATE_IMPL=gate_broken` shows that the
property fails on the broken variant.
"""

import importlib
import os

from hypothesis import example, given, settings, strategies as st

can_close = importlib.import_module(os.environ.get("GATE_IMPL", "gate")).can_close

NAMES = st.sampled_from(["lint", "test", "build"])
SHAS = st.sampled_from(["a1", "b2", "c3"])
RUN = st.fixed_dictionaries({"name": NAMES, "sha": SHAS,
                             "conclusion": st.sampled_from(["success", "failure", "pending"])})


def green_on_head(name, runs, head):
    """The latest run of check `name` on the head commit succeeded."""
    on_head = [r["conclusion"] for r in runs if r["name"] == name and r["sha"] == head]
    return bool(on_head) and on_head[-1] == "success"


def run(name, sha, conclusion):
    return {"name": name, "sha": sha, "conclusion": conclusion}


@settings(database=None, max_examples=300)
@given(st.sets(NAMES), st.lists(RUN, max_size=8), SHAS)
# Always tried first. Red on head, then a late green on an older commit: the broken gate closes, so it fails every run.
@example({"test"}, [run("test", "a1", "failure"), run("test", "b2", "success")], "a1")
# Green on head, then a red re-run on head: only the latest run counts, so a gate taking any green run fails.
@example({"test"}, [run("test", "a1", "success"), run("test", "a1", "failure")], "a1")
def test_never_closes_without_a_green_receipt_on_head(required, runs, head):
    if can_close(required, runs, head):
        assert all(green_on_head(name, runs, head) for name in required)


@settings(database=None, max_examples=300)
@given(st.sets(NAMES), st.lists(RUN, max_size=8), SHAS)
def test_closes_once_every_required_check_is_green_on_head(required, runs, head):
    # So a gate that never closes, a constant answer, fails too.
    green = runs + [{"name": n, "sha": head, "conclusion": "success"} for n in sorted(required)]
    assert can_close(required, green, head)
