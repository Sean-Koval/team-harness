"""The first loop runs with neither hangar nor ai-dlc (KAN-806): what work-default installs never makes a step of the
ticket-to-PR path depend on either.

These read the rendered work-default harness, because that is what a session loads. suite-default installs ai-dlc, so
it keeps ai-dlc's tracker role as the only way to file a Decision; the last tests hold that apart.
"""

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "harnesses/work-default"
SUITE = ROOT / "harnesses/suite-default"
GUARD = WORK / "native/claude-code/hooks/guard_work_system.py"

# the skills a ticket passes through on its way to a reviewed PR, in order
LOOP = ("work-start", "jira-ticket", "knowledge-context", "query-knowledge", "confluence-context", "org-process",
        "decision-ticket", "change-set", "work-docs", "github-pr", "release-approvals")
HANGAR_ONLY = re.compile(r"/workspace\b|RESULT\.md|hangar-agent|\bhangar\b", re.IGNORECASE)
CONDITION = re.compile(r"\bhangar job\b|\bwhen the workspace has\b|\bhangar has opened it\b")


def flat(path: Path) -> str:
    return " ".join(path.read_text(encoding="utf-8").split())


def skill(name: str, harness: Path = WORK) -> Path:
    return harness / "skills" / name / "SKILL.md"


def blocks(path: Path) -> list[str]:
    """Paragraphs and list items, each on one line: an instruction and its condition belong in the same one."""
    text = path.read_text(encoding="utf-8")
    return [" ".join(b.split()) for b in re.split(r"\n\s*\n|\n(?=\s*(?:[-*]|\d+\.)\s)", text) if b.strip()]


@pytest.mark.parametrize("path", [WORK / "CLAUDE.md", *(skill(s) for s in LOOP)],
                         ids=lambda p: p.parent.name if p.name == "SKILL.md" else p.name)
def test_a_hangar_step_says_it_is_for_a_hangar_job(path):
    loose = [b for b in blocks(path) if HANGAR_ONLY.search(b) and not CONDITION.search(b)]
    assert not loose, "says what to do with hangar without saying when it applies:\n" + "\n".join(loose)


def test_the_guide_starts_from_one_repository_in_a_session():
    text = flat(WORK / "CLAUDE.md")
    assert "Most sessions run in one repository" in text
    assert "With no `/workspace/<role>` folder you are not in one: skip whatever" in text
    assert "For more than one repository, plan with the `change-set` skill" in text


def test_the_session_reminder_sends_nobody_to_a_hangar_checkout():
    settings = json.loads((WORK / "native/claude-code/settings.json").read_text(encoding="utf-8"))
    said = " ".join(h["command"] for e in settings["hooks"]["SessionStart"] for h in e["hooks"])
    assert "/workspace" not in said and "more than one repository: change-set" in said


@pytest.mark.parametrize("path", [WORK / "CLAUDE.md", skill("knowledge-context"), skill("query-knowledge")],
                         ids=["guide", "knowledge-context", "query-knowledge"])
def test_a_missing_ai_dlc_skips_the_step_and_not_the_ticket(path):
    text = flat(path)
    assert "Where `ai-dlc` or `KNOWLEDGE_REPO` is missing, skip every knowledge step" in text
    assert "Then go on with the ticket from the repository's own `AGENTS.md`" in text
    assert "do nothing else." not in text


def test_work_files_a_decision_without_ai_dlc():
    text = flat(skill("decision-ticket"))
    for rule in ("If it is missing or answers `refused`, file the Decision on the tracker server",
                 "create a **Task** labelled `type:decision`", "it must say it is blocked by the Decision",
                 "say the Decision could not be filed", "Skip it too where `ai-dlc` is not installed"):
        assert rule in text, rule
    assert "Never file it another way" not in text


def test_suite_still_files_a_decision_only_through_ai_dlc():
    text = flat(skill("decision-ticket", SUITE))
    assert "Never file it another way: the tracker role is the only write path." in text
    assert "file the Decision on the tracker server" not in text


def guard(tool: str, args: dict) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(GUARD)], input=json.dumps({"tool_name": tool, "tool_input": args}),
                          capture_output=True, text=True, timeout=20)


DECISION = {"projectKey": "SVC", "issueType": "Decision", "summary": "Retry for how long?", "parent": "SVC-1",
            "labels": ["exec:human", "repo:billing"], "description": "## Options\n1. A day\n2. A week"}
LINK = {"linkType": "Blocks", "inwardIssue": "SVC-9", "outwardIssue": "SVC-412"}


@pytest.mark.parametrize("tool, args", [
    ("mcp__atlassian__createJiraIssue", DECISION),
    ("mcp__atlassian__createJiraIssue", {**DECISION, "issueType": "Task", "labels": ["exec:human", "type:decision"]}),
    ("mcp__atlassian__executeWrite", {"name": "createJiraIssue", "inputs": DECISION}),
    ("mcp__atlassian__createIssueLink", LINK),
    ("mcp__atlassian__executeWrite", {"name": "createJiraIssueLink", "inputs": LINK}),
    ("mcp__atlassian__addOrEditJiraIssueComment", {"issueIdOrKey": "SVC-412", "commentBody": "Needs a decision: SVC-9"}),
])
def test_the_guard_lets_a_session_file_and_link_a_decision(tool, args):
    r = guard(tool, args)
    assert r.returncode == 0, r.stderr


@pytest.mark.parametrize("extra", [{"status": "Needs Decision"}, {"fields": {"status": {"name": "Done"}}},
                                   {"labels": ["exec:agent"]}])
def test_the_guard_still_refuses_a_status_or_exec_agent_on_that_create(extra):
    for tool, args in (("mcp__atlassian__createJiraIssue", {**DECISION, **extra}),
                       ("mcp__atlassian__executeWrite", {"name": "createJiraIssue", "inputs": {**DECISION, **extra}})):
        assert guard(tool, args).returncode == 2, (tool, extra)
