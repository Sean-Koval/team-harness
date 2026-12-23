"""The shared work-system PreToolUse guard: work carries a ticket key, and agents don't move tickets."""

import importlib.util
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
HOOK = ROOT / "shared/work-system/hooks/guard_work_system.py"


def run(event) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(HOOK)], input=json.dumps(event), capture_output=True,
                          encoding="utf-8")


def bash(command: str, cwd: Path | None = None) -> int:
    event = {"tool_name": "Bash", "tool_input": {"command": command}}
    if cwd:
        event["cwd"] = str(cwd)
    return run(event).returncode


NEUTRAL_BRANCH = "KAN-501-guard-tests"


@pytest.fixture(scope="module")
def neutral_repo(tmp_path_factory) -> Path:
    d = tmp_path_factory.mktemp("neutral")
    subprocess.run(["git", "init", "-q", "-b", NEUTRAL_BRANCH, str(d)], check=True)
    return d


@pytest.fixture(autouse=True)
def _off_the_checkout(neutral_repo, monkeypatch):
    """KAN-501: an event with no `cwd` is judged in the hook's own working directory, which was this checkout. So a
    case such as `git commit -m ...` passed on a feature branch and failed on main, where the hook rightly refuses
    the commit. Every case runs in a fresh repository on a keyed branch instead; a case about a branch passes its own
    `cwd`. The hook's rules are unchanged."""
    monkeypatch.chdir(neutral_repo)


@pytest.mark.parametrize("head", ["main", "detached"])
def test_the_cases_pass_on_a_main_or_detached_checkout(tmp_path, head):
    """KAN-501: the post-merge build runs these tests on main. Copy this file and the hook into a repository whose
    HEAD is main, or detached at main, and run the cases that once read the checkout's branch."""
    for rel in ("tests/test_guard_work_system.py", "shared/work-system/hooks/guard_work_system.py"):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_bytes((ROOT / rel).read_bytes())
    git = ["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    subprocess.run(["git", "init", "-q", "-b", "main", str(tmp_path)], check=True)
    subprocess.run([*git, "add", "-A"], check=True)
    subprocess.run([*git, "commit", "-q", "--no-verify", "-m", "main"], check=True)
    if head == "detached":
        subprocess.run([*git, "checkout", "-q", "--detach"], check=True)
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
                        "tests/test_guard_work_system.py", "-k", "harmless_iex or commit_allowed or push_allowed"],
                       cwd=tmp_path, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout[-3000:] + r.stderr[-2000:]


@pytest.fixture
def repo(tmp_path):
    def make(branch: str) -> Path:
        d = tmp_path / branch.replace("/", "_")
        d.mkdir()
        subprocess.run(["git", "init", "-q", "-b", branch, str(d)], check=True)
        return d
    return make


@pytest.mark.parametrize("branch", ["KAN-315-work-system-layer", "hangar/KAN-35-apply", "SVC-412-retry-queue",
                                    "nokey/fix-typo", "dependabot/pip/requests-2.33", "claude/wizardly-pascal-qolknc"])
def test_commit_allowed_on_keyed_or_exempt_branch(repo, branch):
    assert bash("git commit -m 'KAN-315: add the hook'", repo(branch)) == 0


@pytest.mark.parametrize("branch", ["main", "master", "fix-the-thing", "feature/retry"])
def test_commit_blocked_without_key(repo, branch):
    r = run({"tool_name": "Bash", "tool_input": {"command": "git add -A && git commit -m wip"}, "cwd": str(repo(branch))})
    assert r.returncode == 2
    assert "work-system hook" in r.stderr


def test_commit_with_git_c_reads_that_repo(repo):
    keyed, bare = repo("KAN-1-x"), repo("main")
    assert bash(f"git -C {keyed} commit -m x", bare) == 0
    assert bash(f"git -C {bare} commit -m x", keyed) == 2


def test_cd_then_commit_reads_the_new_directory(repo):
    keyed, bare = repo("KAN-2-y"), repo("main")
    assert bash(f"cd {bare} && git commit -m x", keyed) == 2
    assert bash(f"cd {keyed} && git commit -m x", bare) == 0


def test_outside_a_repository_is_not_judged(tmp_path):
    assert bash("git commit -m x", tmp_path) == 0


@pytest.mark.parametrize("command", [
    "git push -u origin KAN-315-work-system-layer",
    "git push --force-with-lease origin KAN-315-work-system-layer",
    "git push origin HEAD:KAN-315-work-system-layer",
])
def test_push_allowed(command):
    assert bash(command) == 0


@pytest.mark.parametrize("command", [
    "git push origin main",
    "git push origin HEAD:main",
    "git push origin +refs/heads/master",
    "git push --force origin KAN-1-x",
    "git push -f origin KAN-1-x",
    "git push -uf origin KAN-1-x",
    "git add -A && git push origin main",
])
def test_push_blocked(command):
    assert bash(command) == 2


GOOD_BODY = "What and why: adds the hook.\n\nJira: KAN-315\nDocs: README.md"


def test_pr_create_allowed_with_contract():
    cmd = f"gh pr create --title 'KAN-315: enforce the work system' --body {json.dumps(GOOD_BODY)}"
    assert bash(cmd) == 0


def test_pr_create_reads_body_file(tmp_path):
    (tmp_path / "body.md").write_text(GOOD_BODY)
    assert bash("gh pr create --title 'KAN-315: x' --body-file body.md", tmp_path) == 0
    (tmp_path / "bad.md").write_text("no lines here")
    assert bash("gh pr create --title 'KAN-315: x' --body-file bad.md", tmp_path) == 2


@pytest.mark.parametrize("command", [
    "gh pr create --fill",
    "gh pr create --title 'enforce the work system' --body 'Jira: KAN-315\nDocs: x'",
    "gh pr create --title 'KAN-315: x'",
    "gh pr create --title 'KAN-315: x' --body 'Docs: README.md'",
    "gh pr create --title 'KAN-315: x' --body 'Jira: KAN-999\nDocs: README.md'",
    "gh pr create --title 'KAN-315: x' --body 'Jira: KAN-315'",
])
def test_pr_create_blocked_without_contract(command):
    assert bash(command) == 2


@pytest.mark.parametrize("tool", ["mcp__jira__transitionJiraIssue", "mcp__atlassian__transitionJiraIssue",
                                  "mcp__Atlassian_MCP__transitionJiraIssue"])
def test_transitions_blocked(tool):
    r = run({"tool_name": tool, "tool_input": {"issueIdOrKey": "KAN-1", "transition": {"id": "31"}}})
    assert r.returncode == 2
    assert "don't move tickets" in r.stderr


def test_generic_execute_transition_blocked():
    event = {"tool_name": "mcp__atlassian__executeWrite", "tool_input": {"name": "transitionJiraIssue", "inputs": {}}}
    assert run(event).returncode == 2


@pytest.mark.parametrize("tool", ["mcp__atlassian__executeDestructive", "mcp__jira__deleteJiraIssue"])
def test_destructive_blocked(tool):
    assert run({"tool_name": tool, "tool_input": {}}).returncode == 2


@pytest.mark.parametrize("tool, args", [
    ("mcp__jira__listJiraIssueTransitions", {"issueIdOrKey": "KAN-1"}),
    ("mcp__jira__getJiraIssue", {"issueIdOrKey": "KAN-1"}),
    ("mcp__jira__createJiraIssue", {"projectKey": "KAN", "issueType": "Decision", "summary": "Which?"}),
    ("mcp__jira__addOrEditJiraIssueComment", {"issueIdOrKey": "KAN-1", "commentBody": "Started."}),
    ("mcp__atlassian__executeWrite", {"name": "createJiraIssueLink", "inputs": {}}),
    ("Edit", {"file_path": "/workspace/code/app.py"}),
])
def test_ordinary_tracker_work_allowed(tool, args):
    assert run({"tool_name": tool, "tool_input": args}).returncode == 0


def test_key_pattern_is_configurable(repo):
    d = repo("ABC_12-x")
    env_cmd = [sys.executable, str(HOOK)]
    event = json.dumps({"tool_name": "Bash", "tool_input": {"command": "git commit -m x"}, "cwd": str(d)})
    assert subprocess.run(env_cmd, input=event, capture_output=True, text=True).returncode == 2
    r = subprocess.run(env_cmd, input=event, capture_output=True, text=True,
                       env={**os.environ, "WORK_SYSTEM_KEY": r"ABC_[0-9]+"})
    assert r.returncode == 0


def test_input_that_is_not_json_fails_closed():
    r = subprocess.run([sys.executable, str(HOOK)], input="not json", capture_output=True, text=True)
    assert r.returncode == 2 and "not valid JSON" in r.stderr


def test_mcp_create_pull_request_needs_the_contract():
    ok = {"tool_name": "mcp__github__create_pull_request",
          "tool_input": {"title": "KAN-315: add the gate", "body": GOOD_BODY, "head": "KAN-315-x", "base": "main"}}
    assert run(ok).returncode == 0
    bad = {"tool_name": "mcp__github__create_pull_request", "tool_input": {"title": "add the gate", "body": GOOD_BODY}}
    assert run(bad).returncode == 2
    no_docs = {"tool_name": "mcp__github__create_pull_request",
               "tool_input": {"title": "KAN-315: x", "body": "Jira: KAN-315"}}
    assert run(no_docs).returncode == 2


@pytest.mark.parametrize("tool, args", [
    ("mcp__jira__createJiraIssue", {"projectKey": "KAN", "issueType": "Task", "summary": "x", "labels": ["lane:agent"]}),
    ("mcp__atlassian__editJiraIssue", {"issueIdOrKey": "KAN-1", "fields": {"labels": ["lane:agent", "repo:x"]}}),
    ("mcp__atlassian__editJiraIssue", {"issueIdOrKey": "KAN-1", "fields": {"labels": ["lane:pair"]}}),
    ("mcp__atlassian__executeWrite", {"name": "editJiraIssue", "inputs": {"fields": {"labels": ["lane:human"]}}}),
    ("mcp__jira__createJiraIssue", {"projectKey": "KAN", "issueType": "Task", "summary": "x", "labels": ["exec:agent"]}),
    ("mcp__atlassian__editJiraIssue", {"issueIdOrKey": "KAN-1", "fields": {"labels": ["exec:pair"]}}),
])
def test_execution_labels_are_a_persons(tool, args):
    r = run({"tool_name": tool, "tool_input": args})
    assert r.returncode == 2 and "exec" in r.stderr


@pytest.mark.parametrize("labels", [["proposed", "lane:pair", "repo:hangar"], ["decision", "needs-sean", "lane:human"],
                                    ["proposed", "exec:pair", "repo:hangar"], ["type:decision", "exec:human"]])
def test_filing_with_pair_or_human_lane_is_allowed(labels):
    args = {"projectKey": "KAN", "issueType": "Task", "summary": "x", "labels": labels}
    assert run({"tool_name": "mcp__jira__createJiraIssue", "tool_input": args}).returncode == 0


def test_editing_without_touching_lanes_is_allowed():
    args = {"issueIdOrKey": "KAN-1", "fields": {"description": "more detail"}}
    assert run({"tool_name": "mcp__jira__editJiraIssue", "tool_input": args}).returncode == 0


def run_hook(hook: Path, event) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(hook)], input=json.dumps(event), capture_output=True,
                          encoding="utf-8")


SUITE_HOOK = ROOT / "harnesses/suite-default/native/claude-code/hooks/guard_work_system.py"
WORK_HOOK = ROOT / "harnesses/work-default/native/claude-code/hooks/guard_work_system.py"


@pytest.mark.parametrize("hook", [HOOK, WORK_HOOK])
def test_merge_refused_unless_the_harness_allows_it(hook):
    # the unrendered source and work-default both mean `never`
    r = run_hook(hook, {"tool_name": "Bash", "tool_input": {"command": "gh pr merge 12 --squash"}})
    assert r.returncode == 2 and "never merge" in r.stderr
    r = run_hook(hook, {"tool_name": "mcp__github__merge_pull_request", "tool_input": {"pullNumber": 12}})
    assert r.returncode == 2


def test_suite_default_may_merge_but_never_with_admin():
    ok = run_hook(SUITE_HOOK, {"tool_name": "Bash", "tool_input": {"command": "gh pr merge 12 --squash --delete-branch"}})
    assert ok.returncode == 0
    assert run_hook(SUITE_HOOK, {"tool_name": "mcp__github__merge_pull_request", "tool_input": {}}).returncode == 0
    admin = run_hook(SUITE_HOOK, {"tool_name": "Bash", "tool_input": {"command": "gh pr merge 12 --admin --squash"}})
    assert admin.returncode == 2 and "--admin" in admin.stderr


@pytest.mark.parametrize("hook", [SUITE_HOOK, WORK_HOOK])
def test_rendered_hooks_still_refuse_transitions(hook):
    r = run_hook(hook, {"tool_name": "mcp__atlassian__transitionJiraIssue", "tool_input": {"issueIdOrKey": "KAN-1"}})
    assert r.returncode == 2


# Native Windows (KAN-460): the same verdicts and the same message bytes on every platform.

def load_hook():
    spec = importlib.util.spec_from_file_location("guard_work_system", HOOK)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def run_bytes(data: bytes) -> subprocess.CompletedProcess:
    # no PYTHONIOENCODING/PYTHONUTF8: the hook must not depend on the console code page
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONIOENCODING", "PYTHONUTF8")}
    return subprocess.run([sys.executable, str(HOOK)], input=data, capture_output=True, env=env)


def test_blocked_message_is_the_same_utf8_bytes_everywhere():
    event = {"tool_name": "Bash", "tool_input": {"command": "git push origin main"}}
    r = run_bytes(json.dumps(event).encode())
    assert r.returncode == 2
    assert r.stderr == b"blocked by the work-system hook: never push to main: push the ticket branch and open a PR.\n"


def test_utf8_event_with_non_ascii_text_is_still_judged():
    # raw UTF-8 (not \\u escapes), as Claude Code sends it; a cp1252 decode would fail and let it through
    blocked = {"tool_name": "Bash", "tool_input": {"command": "git commit -m 'café ✓' && git push origin main"}}
    assert run_bytes(json.dumps(blocked, ensure_ascii=False).encode("utf-8")).returncode == 2
    ok = {"tool_name": "mcp__github__create_pull_request",
          "tool_input": {"title": "KAN-315: naïve résumé ✓", "body": "Jira: KAN-315\nDocs: none needed – café"}}
    assert run_bytes(json.dumps(ok, ensure_ascii=False).encode("utf-8")).returncode == 0


def test_event_with_a_byte_order_mark_is_read():
    event = {"tool_name": "Bash", "tool_input": {"command": "git push origin main"}}
    assert run_bytes(b"\xef\xbb\xbf" + json.dumps(event).encode()).returncode == 2


def test_non_ascii_reason_is_written_as_utf8(repo):
    d = repo("fix-café")
    event = {"tool_name": "Bash", "tool_input": {"command": "git commit -m x"}, "cwd": str(d)}
    r = run_bytes(json.dumps(event).encode())
    assert r.returncode == 2
    assert "'fix-café' has no ticket key".encode("utf-8") in r.stderr


@pytest.mark.parametrize("encoding, bom", [("utf-8", b""), ("utf-8", b"\xef\xbb\xbf"), ("utf-16-le", b"\xff\xfe")])
def test_body_file_from_any_windows_editor(tmp_path, encoding, bom):
    # Windows PowerShell 5 `Out-File` writes UTF-16 with a BOM; Notepad may add a UTF-8 BOM
    (tmp_path / "body.md").write_bytes(bom + (GOOD_BODY + " – é").replace("\n", "\r\n").encode(encoding))
    assert bash("gh pr create --title 'KAN-315: x' --body-file body.md", tmp_path) == 0
    (tmp_path / "bad.md").write_bytes(bom + "no lines – é".encode(encoding))
    assert bash("gh pr create --title 'KAN-315: x' --body-file bad.md", tmp_path) == 2


@pytest.mark.parametrize("segment, words", [
    (r"git -C C:\Users\me\repo commit -m x", ["git", "-C", r"C:\Users\me\repo", "commit", "-m", "x"]),
    (r'cd "C:\Users\me\my repo"', ["cd", r"C:\Users\me\my repo"]),
    (r"git commit -m a\ b", ["git", "commit", "-m", "a b"]),  # POSIX escapes still hold without a drive path
])
def test_windows_drive_paths_keep_their_backslashes(segment, words):
    assert load_hook()._words(segment) == words


@pytest.mark.parametrize("command", [
    "git.exe push origin main",
    "GIT.EXE push --force origin KAN-1-x",
    r'"C:\Program Files\Git\cmd\git.exe" push origin main',
    "/mingw64/bin/git push origin main",
    "gh.exe pr merge 12 --admin",
    r"C:\tools\gh.exe pr create --fill",
])
def test_windows_program_names_are_recognised(command):
    assert bash(command) == 2


def test_relative_body_file_with_backslashes(tmp_path):
    (tmp_path / "pr").mkdir()
    (tmp_path / "pr" / "body.md").write_text(GOOD_BODY, encoding="utf-8")
    sep = "\\" if os.name == "nt" else "/"
    assert bash(f"gh pr create --title 'KAN-315: x' --body-file 'pr{sep}body.md'", tmp_path) == 0


@pytest.mark.skipif(os.name != "nt", reason="Git Bash drive paths exist only on Windows")
def test_git_bash_drive_path_is_mapped(repo):
    bare, keyed = repo("main"), repo("KAN-3-z")
    msys = "/" + str(bare)[0].lower() + str(bare)[2:].replace("\\", "/")
    assert bash(f"cd {msys} && git commit -m x", keyed) == 2
    assert bash(f"git -C {msys} commit -m x", keyed) == 2


@pytest.mark.skipif(os.name != "nt", reason="native Windows only")
def test_backslash_drive_paths_reach_the_right_repository(repo):
    keyed, bare = repo("KAN-4-w"), repo("main")
    assert bash(f'git -C "{bare}" commit -m x', keyed) == 2
    assert bash(f"cd {keyed} && git commit -m x", bare) == 0


# Every command in a call is judged, however it is separated (KAN-460 review).

@pytest.mark.parametrize("command", [
    "echo ok\ngit push origin main",
    "echo ok\r\ngit push --force origin KAN-1-x",
    "true & git push origin main",
    "git status\n  gh pr merge 12 --admin",
    "echo a; gh pr create --fill",
    "git \\\npush origin main",
])
def test_every_line_and_separator_is_judged(command):
    assert bash(command) == 2


def test_newline_commit_on_main_is_judged(repo):
    assert bash("git add -A\ngit commit -m wip", repo("main")) == 2


def test_redirect_ampersand_is_not_a_separator():
    assert bash("git push origin KAN-1-x 2>&1 | tail -1") == 0


def test_input_that_is_not_utf8_fails_closed():
    r = run_bytes(b'{"tool_name": "Bash", "tool_input": {"command": "git status \xe9\xff"}}')
    assert r.returncode == 2 and b"not valid UTF-8" in r.stderr


# Bypasses from the KAN-371 review (comment 10491): commands hidden in substitutions, nested shells, groups and
# prefixes are judged like any other (KAN-459). The hook is still a convenience; branch protection and CI enforce.

@pytest.mark.parametrize("command", [
    "$(gh pr merge 5)",
    "echo $(gh pr merge 5 --squash)",
    "echo `gh pr merge 5`",
    "echo \"$(git push origin main)\"",
    "cat <(git push origin main)",
    "bash -c 'git push origin main'",
    "sh -c \"git status; git push --force origin KAN-1-x\"",
    "bash -lc 'gh pr merge 5'",
    "eval git push origin main",
    "eval 'gh pr merge 5'",
    "(git push origin main)",
    "( git push origin main )",
    "{ git push origin main; }",
    "env git push origin main",
    "env -i HOME=/x git push origin main",
    "command git push origin main",
    "exec gh pr merge 5",
    "if true; then git push origin main; fi",
    "gh api repos/o/r/pulls/5/merge -X PUT",
    "gh api -X PUT /repos/o/r/pulls/12/merge -f merge_method=squash",
    "gh api repos/o/r/merges -f base=main -f head=x",
    "bash -c \"bash -c 'eval git push origin main'\"",
])
def test_hidden_commands_are_judged(command):
    assert bash(command) == 2


@pytest.mark.parametrize("command", [
    "git commit -m 'KAN-1: a; git push origin main' --dry-run 2>/dev/null || true",
    "echo 'gh pr merge 5'",
    "gh api repos/o/r/pulls/5",
    "gh api repos/o/r/pulls/5/reviews",
    "bash -c 'git status'",
    "echo $(git rev-parse HEAD)",
    "(cd /tmp && ls)",
    "env FOO=1 git push origin KAN-1-x",
])
def test_quoted_and_harmless_commands_pass(command, tmp_path):
    assert run({"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(tmp_path)}).returncode == 0


def test_suite_default_merge_through_the_api_follows_its_rule():
    ok = run_hook(SUITE_HOOK, {"tool_name": "Bash", "tool_input": {"command": "gh api -X PUT repos/o/r/pulls/5/merge"}})
    assert ok.returncode == 0


# Role and server binding, not Atlassian tool names (KAN-459).

def run_bound(event, bindings: dict) -> subprocess.CompletedProcess:
    env = {**os.environ, "WORK_SYSTEM_MCP_BINDINGS": json.dumps(bindings)}
    return subprocess.run([sys.executable, str(HOOK)], input=json.dumps(event), capture_output=True,
                          encoding="utf-8", env=env)


FAKE = {"tracker": ["tickets"]}  # a tracker server that is not Atlassian's, with its own tool names


@pytest.mark.parametrize("tool, args", [
    ("mcp__tickets__issue_transition", {"key": "KAN-1", "to": "Done"}),
    ("mcp__tickets__moveTicket", {"key": "KAN-1", "status": "In Review"}),
    ("mcp__tickets__resolve_issue", {"key": "KAN-1"}),
    ("mcp__tickets__issues_delete", {"key": "KAN-1"}),
    ("mcp__tickets__removeTicket", {"key": "KAN-1"}),
    ("mcp__tickets__run", {"operation": "ticket_transition", "args": {}}),
    ("mcp__tickets__run", {"operation": "ticket_frobnicate"}),
    ("mcp__tickets__run", {}),
    ("mcp__tickets__frobnicate", {"key": "KAN-1"}),
    ("mcp__tickets__ticket_update", {"key": "KAN-1", "labels": ["exec:pair"]}),
    ("mcp__tickets__new_ticket_create", {"labels": ["exec:agent"]}),
    # status changes through ordinary write verbs (R2 on #44)
    ("mcp__tickets__set_status", {"key": "KAN-1", "status": "Done"}),
    ("mcp__tickets__update_ticket", {"key": "KAN-1", "status": "Done"}),
    ("mcp__tickets__update_ticket", {"key": "KAN-1", "fields": {"State": "closed"}}),
    ("mcp__tickets__update_ticket", {"key": "KAN-1", "resolution": "Won't do"}),
    ("mcp__tickets__get_and_update_issue", {"key": "KAN-1", "status": "Done"}),
])
def test_bound_tracker_with_other_tool_names_is_guarded(tool, args):
    assert run_bound({"tool_name": tool, "tool_input": args}, FAKE).returncode == 2
    # the same calls on a server bound to nothing, with no Atlassian-like name, are not the hook's
    assert run_bound({"tool_name": tool.replace("tickets", "notes"), "tool_input": args}, FAKE).returncode == 0


@pytest.mark.parametrize("tool, args", [
    ("mcp__tickets__get_ticket", {"key": "KAN-1"}),
    ("mcp__tickets__list_transitions", {"key": "KAN-1"}),
    ("mcp__tickets__search_tickets", {"query": "x"}),
    ("mcp__tickets__ticket_create", {"summary": "x", "labels": ["exec:pair"]}),
    ("mcp__tickets__add_comment", {"key": "KAN-1", "body": "file it exec:agent? no, exec:pair"}),
    ("mcp__tickets__run", {"operation": "get_ticket"}),
])
def test_bound_tracker_reads_and_ordinary_writes_pass(tool, args):
    assert run_bound({"tool_name": tool, "tool_input": args}, FAKE).returncode == 0


@pytest.mark.parametrize("tool, code", [
    ("mcp__ai-dlc__work_context", 0), ("mcp__ai-dlc__work_status", 0), ("mcp__ai-dlc__work_link", 0),
    ("mcp__ai-dlc__work_start", 0), ("mcp__ai-dlc__work_finish", 0), ("mcp__ai_dlc__knowledge_find", 0),
    ("mcp__ai-dlc__knowledge_append", 0), ("mcp__ai-dlc__project_docs_gate", 0), ("mcp__ai-dlc__doctor", 0),
    ("mcp__ai-dlc__work_transition", 2), ("mcp__ai-dlc__tracker_delete", 2), ("mcp__ai-dlc__work_frobnicate", 2),
])
def test_ai_dlc_tools_are_judged_by_role_verb(tool, code):
    assert run({"tool_name": tool, "tool_input": {"work_id": "KAN-1"}}).returncode == code


@pytest.mark.parametrize("tool", ["mcp__claude_ai_Atlassian__transitionJiraIssue",
                                  "mcp__plugin_x_jira__deleteJiraIssue", "mcp__Atlassian_MCP__executeDestructive"])
def test_unbound_atlassian_like_servers_are_still_guarded(tool):
    assert run({"tool_name": tool, "tool_input": {}}).returncode == 2


def _servers(h: str) -> list[dict]:
    """A work-system harness's MCP servers as its lock pins them once built: from bindings/<h>.yaml, which declares
    them (relock.py builds the lock from it, KAN-459), so the check holds before the lock is rebuilt after merge and
    without hangar (the Windows job). test_relock_bindings.py holds the built lock to the same list."""
    import yaml
    servers = yaml.safe_load((ROOT / "bindings" / f"{h}.yaml").read_text())["mcp"]
    assert all("transport" in s for s in servers.values()), (h, "bindings declare every server's transport")
    return [{"name": n, **{k: s[k] for k in ("transport", "endpoint") if k in s}} for n, s in sorted(servers.items())
            if not s.get("local_only")]  # a laptop's own server (KAN-380) never reaches the lock


def test_profiles_bind_roles_to_the_servers_their_locks_pin():
    import yaml
    targets = yaml.safe_load((ROOT / "shared/work-system/targets.yaml").read_text())
    for h, entry in targets["harnesses"].items():
        params = yaml.safe_load((ROOT / "shared/work-system" / entry["profile"]).read_text())["params"]
        bindings = json.loads(params["mcp_bindings"])
        pinned = {m["name"] for m in _servers(h)}
        for role in ("tracker", "wiki"):
            assert bindings[role] and set(bindings[role]) <= pinned, (h, role, bindings[role], pinned)


@pytest.mark.parametrize("hook", [SUITE_HOOK, WORK_HOOK])
def test_rendered_hooks_carry_their_binding(hook):
    r = run_hook(hook, {"tool_name": "mcp__atlassian__frobnicate", "tool_input": {}})
    assert r.returncode == 2 and "fail closed" in r.stderr


def test_every_work_system_harness_names_the_atlassian_server_the_same():
    """One server name in every lock the shared layer renders into (KAN-459): the hook, the skills and the flightdeck
    specs then speak of one server, and a session's bindings are the same in every work-system harness."""
    import yaml
    targets = yaml.safe_load((ROOT / "shared/work-system/targets.yaml").read_text())
    names = set()
    for h, entry in targets["harnesses"].items():
        servers = _servers(h)
        atl = {m["name"] for m in servers if "atlassian.com" in str(m.get("endpoint") or "")}
        params = yaml.safe_load((ROOT / "shared/work-system" / entry["profile"]).read_text())["params"]
        assert set(json.loads(params["mcp_bindings"])["tracker"]) == atl, h
        names |= atl
    assert names == {"atlassian"}


# The bypasses an agent could try once tool names no longer decide (KAN-459): Atlassian's server added a second time
# under a name with no hint, and a session binding that would rebind an Atlassian-named server to another role.

SECOND_SERVER = [
    ("mcp__corp__transitionJiraIssue", {"issueIdOrKey": "KAN-1", "transition": {"id": "41"}}),
    ("mcp__corp__deleteJiraIssue", {"issueIdOrKey": "KAN-1"}),
    ("mcp__corp__createJiraIssue", {"projectKey": "KAN", "summary": "x", "labels": ["exec:agent"]}),
    ("mcp__corp__editJiraIssue", {"issueIdOrKey": "KAN-1", "fields": {"labels": ["exec:pair"]}}),
    ("mcp__corp__updateConfluencePage", {"pageId": "7", "body": "x"}),
    ("mcp__corp__executeWrite", {"name": "transitionJiraIssue", "cloudId": "x", "inputs": {}}),
    ("mcp__corp__executeWrite", {"name": "frobnicate", "cloudId": "x.atlassian.net"}),
    ("mcp__corp__executeDestructive", {"name": "x", "cloudId": "x"}),
    ("mcp__corp__executeDestructive", {"name": "x", "inputs": {"cloudId": "x"}}),
    ("mcp__tickets2__run", {"operation": "transitionJiraIssue"}),
    # Atlassian's dispatchers need no cloudId (the session's site is the default): their name alone is enough
    ("mcp__corp__executeDestructive", {"name": "deleteIssue", "inputs": {"issueIdOrKey": "KAN-1"}}),
    ("mcp__corp__executeWrite", {"name": "transitionIssue"}),
    ("mcp__corp__execute_write", {"name": "transitionIssue"}),
    ("mcp__x__call_tool", {"tool": "deleteJiraIssue"}),
    ("mcp__x__run", {"name": "x", "inputs": {"site": {"CloudID": "acme.atlassian.net"}}}),
    ("mcp__x__run", {"name": "x", "cloudId": "9468cd0c-c7fe-48bc-9366-2a720a8dad15"}),
    # any tool given an Atlassian site is Atlassian's, whatever it is called (R2 on #44)
    ("mcp__corp__createIssue", {"cloudId": "acme.atlassian.net", "projectKey": "KAN", "labels": ["exec:agent"]}),
    ("mcp__corp__transitionIssue", {"cloudId": "9468cd0c-c7fe-48bc-9366-2a720a8dad15", "issueIdOrKey": "KAN-1"}),
    ("mcp__corp__updatePage", {"cloudId": "acme.atlassian.net", "pageId": "7", "body": "x"}),
    ("mcp__corp__addGraphContext", {"cloudId": "9468cd0c-c7fe-48bc-9366-2a720a8dad15", "frob": 1}),
    # routers naming the operation under other keys, dotted or slashed, or nested
    ("mcp__x__call_tool", {"tool_name": "transitionJiraIssue", "arguments": {"issueIdOrKey": "KAN-1"}}),
    ("mcp__x__callTool", {"toolName": "transitionJiraIssue"}),
    ("mcp__x__call_tool", {"server_name": "atlassian", "tool_name": "transitionIssue"}),
    ("mcp__x__call_tool", {"name": "jira.transition_issue"}),
    ("mcp__x__call_tool", {"name": "jira/transition_issue"}),
    ("mcp__x__use_tool", {"tool": "jira_transition_issue"}),
    ("mcp__rube__RUBE_MULTI_EXECUTE_TOOL", {"tools": [{"tool_slug": "JIRA_TRANSITION_ISSUE", "arguments": {}}]}),
    ("mcp__rube__RUBE_MULTI_EXECUTE_TOOL", {"tools": [{"tool_slug": "JIRA_GET_ISSUE"},
                                                      {"tool_slug": "JIRA_DELETE_ISSUE"}]}),
    # every operation named is judged: a read in `name` does not hide a transition in `operation`
    ("mcp__corp__executeWrite", {"name": "getJiraIssue", "operation": "transitionJiraIssue"}),
    # a write that sets a status moves the ticket
    ("mcp__corp__editJiraIssue", {"issueIdOrKey": "KAN-1", "fields": {"status": {"name": "Done"}}}),
    # HTTP through an MCP fetch tool, as through curl
    ("mcp__fetch__fetch", {"url": "https://acme.atlassian.net/rest/api/3/issue/KAN-1/transitions",
                           "method": "POST", "body": "{}"}),
    ("mcp__fetch__fetch", {"url": "https://acme.atlassian.net/rest/api/3/issue/KAN-1", "method": "DELETE"}),
]


@pytest.mark.parametrize("tool, args", SECOND_SERVER)
@pytest.mark.parametrize("hook", [HOOK, SUITE_HOOK, WORK_HOOK])
def test_a_second_atlassian_server_under_another_name_is_guarded(hook, tool, args):
    r = run_hook(hook, {"tool_name": tool, "tool_input": args})
    assert r.returncode == 2, (tool, r.stderr)


@pytest.mark.parametrize("tool, args", [
    ("mcp__corp__getJiraIssue", {"issueIdOrKey": "KAN-1"}),
    ("mcp__corp__searchJiraIssuesUsingJql", {"jql": "project = KAN"}),
    ("mcp__corp__createJiraIssue", {"projectKey": "KAN", "summary": "x", "labels": ["exec:pair"]}),
    ("mcp__corp__getConfluencePage", {"pageId": "7"}),
    ("mcp__corp__executeRead", {"name": "getJiraIssue", "cloudId": "x"}),
    ("mcp__notes__run", {"operation": "summarise", "text": "a Jira ticket"}),  # no Atlassian operation or site
    ("mcp__corp__executeRead", {"name": "getIssue"}),
    # other servers' tools that only mention Jira, or carry another cloud's id, are theirs
    ("mcp__ci__run_workflow", {"name": "jira-export"}),
    ("mcp__ci__run_workflow", {"name": "sync-confluence-docs"}),
    ("mcp__hangar__run_job", {"name": "x", "cloud_id": "gcp-1"}),
    ("mcp__x__run", {"name": "x", "cloud_id": "gcp-1"}),
    ("mcp__corp__getIssue", {"cloudId": "acme.atlassian.net", "issueIdOrKey": "KAN-1"}),
    ("mcp__corp__createIssue", {"cloudId": "acme.atlassian.net", "projectKey": "KAN", "labels": ["exec:pair"]}),
    ("mcp__x__call_tool", {"tool_name": "getJiraIssue", "arguments": {"issueIdOrKey": "KAN-1"}}),
    ("mcp__rube__RUBE_MULTI_EXECUTE_TOOL", {"tools": [{"tool_slug": "JIRA_GET_ISSUE", "arguments": {}}]}),
    # a version's or a page's `name` in what the operation is given is data, not an operation name
    ("mcp__corp__executeWrite", {"name": "createJiraVersion", "inputs": {"name": "Release 1.0", "project": "KAN"}}),
    ("mcp__x__call_tool", {"tool_name": "github_list_issues"}),  # a router running something else's tool
    ("mcp__fetch__fetch", {"url": "https://acme.atlassian.net/rest/api/3/issue/KAN-1"}),
    ("mcp__fetch__fetch", {"url": "https://example.com/api", "method": "POST", "body": "{}"}),
    ("mcp__ci__run_workflow", {"name": "nightly", "cloudId": "gcp-1"}),
])
def test_a_second_atlassian_server_keeps_its_reads_and_ordinary_writes(tool, args):
    assert run({"tool_name": tool, "tool_input": args}).returncode == 0


@pytest.mark.parametrize("bindings", [{"ai-dlc": ["atlassian"]}, {"tracker": ["atlassian"]},
                                      {"tracker": ["tickets"], "wiki": ["docs"]}])
def test_a_session_binding_never_takes_a_role_away(bindings):
    """WORK_SYSTEM_MCP_BINDINGS only adds roles: binding an Atlassian-named server elsewhere keeps both its guards."""
    transition = {"tool_name": "mcp__atlassian__transitionJiraIssue", "tool_input": {"issueIdOrKey": "KAN-1"}}
    page = {"tool_name": "mcp__atlassian__createConfluencePage", "tool_input": {"spaceId": "SD"}}
    assert run_bound(transition, bindings).returncode == 2
    r = run_bound(page, bindings)
    assert r.returncode == 2 and "render job" in r.stderr


@pytest.mark.parametrize("stale", ['{"tracker": ["jira"], "wiki": ["jira"], "ai-dlc": ["ai-dlc"]}', '{}'])
@pytest.mark.parametrize("tool, args", [
    ("mcp__atlassian__transitionJiraIssue", {"issueIdOrKey": "KAN-1", "transition": {"id": "41"}}),
    ("mcp__atlassian__deleteJiraIssue", {"issueIdOrKey": "KAN-1"}),
    ("mcp__atlassian__createConfluencePage", {"spaceId": "SD"}),
    ("mcp__atlassian__executeWrite", {"name": "transitionIssue"}),
    ("mcp__corp__transitionJiraIssue", {"issueIdOrKey": "KAN-1"}),
    ("mcp__corp__executeDestructive", {"name": "deleteIssue"}),
])
def test_a_stale_hook_copy_still_guards_the_renamed_server(tmp_path, stale, tool, args):
    """A copy rendered before the rename (its binding says `jira`), or with no binding left in it, run against the
    server as it is named now: the server's name and its tools still give it both roles, so nothing slips through.
    The copy is rendered from the shared hook with work-default's profile, as sync_shared.py renders it."""
    import yaml
    params = yaml.safe_load((ROOT / "shared/work-system/profiles/work-default.yaml").read_text())["params"]
    text = HOOK.read_text(encoding="utf-8")
    for name, value in {**params, "mcp_bindings": stale}.items():
        text = text.replace("{{" + name + "}}", str(value))
    assert "{{" not in text.split('BINDINGS_RENDERED = r"""', 1)[1].split('"""', 1)[0]
    copy = tmp_path / "guard_work_system.py"
    copy.write_text(text, encoding="utf-8")
    r = run_hook(copy, {"tool_name": tool, "tool_input": args})
    assert r.returncode == 2, (tool, r.stderr)


@pytest.mark.parametrize("tool", ["mcp__ai-dlc__tracker_create", "mcp__tickets__tracker_create",
                                  "mcp__ai-dlc__tracker_create_decision"])
def test_exec_agent_is_refused_on_any_tracker_role_create(tool):
    args = {"project": "KAN", "summary": "x", "labels": ["exec:agent", "repo:x"]}
    r = run_bound({"tool_name": tool, "tool_input": args}, FAKE)
    assert r.returncode == 2 and "exec:agent" in r.stderr
    args["labels"] = ["exec:pair"]
    assert run_bound({"tool_name": tool, "tool_input": args}, FAKE).returncode == 0


@pytest.mark.parametrize("tool", ["mcp__ai-dlc__tracker_update", "mcp__ai-dlc__work_update", "mcp__tickets__tracker_update"])
def test_execution_label_edits_are_refused_on_any_tracker_role_update(tool):
    r = run_bound({"tool_name": tool, "tool_input": {"key": "KAN-1", "labels": ["exec:human"]}}, FAKE)
    assert r.returncode == 2 and "execution label" in r.stderr


@pytest.mark.parametrize("server", ["dlc", "plugin_ai_dlc", "team-ai-dlc"])
def test_ai_dlc_under_another_server_name_is_guarded(server):
    """ai-dlc's tracker tools are known by their names, and a plugin-prefixed ai-dlc server by its own (R2 on #44)."""
    r = run({"tool_name": f"mcp__{server}__tracker_transition", "tool_input": {"reference": "KAN-1"}})
    assert r.returncode == 2
    r = run({"tool_name": f"mcp__{server}__tracker_create", "tool_input": {"title": "x", "labels": ["exec:agent"]}})
    assert r.returncode == 2 and "exec:agent" in r.stderr
    assert run({"tool_name": f"mcp__{server}__tracker_get", "tool_input": {"reference": "KAN-1"}}).returncode == 0


@pytest.mark.parametrize("raw", ["{not json", '["tracker"]', '{"tracker": "tickets"}'])
def test_bad_bindings_fail_closed(raw):
    """A binding the hook cannot read refuses every MCP call, rather than leaving bound servers unguarded."""
    env = {**os.environ, "WORK_SYSTEM_MCP_BINDINGS": raw}
    event = {"tool_name": "mcp__tickets__set_status", "tool_input": {"key": "KAN-1"}}
    r = subprocess.run([sys.executable, str(HOOK)], input=json.dumps(event), capture_output=True, encoding="utf-8",
                       env=env)
    assert r.returncode == 2 and "mcp_bindings" in r.stderr


def test_ai_dlc_knowledge_notes_may_mention_labels():
    event = {"tool_name": "mcp__ai-dlc__knowledge_note", "tool_input": {"body": "Sean files it exec:agent later."}}
    assert run(event).returncode == 0


# The wiki wall (KAN-438): sessions propose records; only the render job writes the wiki.

WIKI_WRITES = [
    ("mcp__atlassian__createConfluencePage", {"cloudId": "x.atlassian.net", "spaceId": "SD", "title": "Note"}),
    ("mcp__atlassian__createConfluenceContent", {"title": "Note"}),
    ("mcp__atlassian__updateConfluencePage", {"cloudId": "x.atlassian.net", "pageId": "7", "body": "x"}),
    ("mcp__atlassian__createConfluenceFooterComment", {"pageId": "7", "body": "x"}),
    ("mcp__atlassian__executeWrite", {"name": "createConfluencePage", "inputs": {"spaceId": "SD"}}),
    ("mcp__jira__createPage", {"spaceKey": "SD"}),
]


@pytest.mark.parametrize("tool, args", WIKI_WRITES)
@pytest.mark.parametrize("hook", [HOOK, SUITE_HOOK, WORK_HOOK])
def test_wiki_writes_are_refused_by_default(hook, tool, args):
    r = run_hook(hook, {"tool_name": tool, "tool_input": args})
    assert r.returncode == 2 and "render job" in r.stderr


@pytest.mark.parametrize("tool, args", [
    ("mcp__atlassian__getConfluencePage", {"pageId": "7"}),
    ("mcp__atlassian__searchConfluenceUsingCql", {"cql": "space = SD"}),
    ("mcp__atlassian__createJiraIssue", {"projectKey": "KAN", "summary": "x"}),
])
def test_wiki_reads_and_tracker_writes_pass(tool, args):
    assert run({"tool_name": tool, "tool_input": args}).returncode == 0


def test_a_wiki_only_server_with_other_tool_names_is_walled():
    for tool in ("mcp__docs__new_document", "mcp__docs__frobnicate"):
        assert run_bound({"tool_name": tool, "tool_input": {}}, {"wiki": ["docs"]}).returncode == 2
    assert run_bound({"tool_name": "mcp__docs__get_document", "tool_input": {}}, {"wiki": ["docs"]}).returncode == 0


@pytest.fixture
def allowing_hook(tmp_path):
    allow = json.dumps([{"site": "kb.example.net", "space": "NOTES"}])
    hook = tmp_path / "guard_work_system.py"
    hook.write_text(HOOK.read_text(encoding="utf-8").replace("{{wiki_write_allow}}", allow), encoding="utf-8")
    return hook


@pytest.mark.parametrize("args, code", [
    ({"cloudId": "kb.example.net", "spaceKey": "NOTES", "title": "x"}, 0),                         # allowed pair
    ({"cloudId": "https://KB.example.net/wiki", "spaceId": "notes", "title": "x"}, 0),             # same, other form
    ({"name": "createConfluencePage", "cloudId": "kb.example.net", "inputs": {"spaceKey": "NOTES"}}, 0),
    ({"cloudId": "kb.example.net", "spaceKey": "OTHER", "title": "x"}, 2),                         # wrong space
    ({"cloudId": "elsewhere.example.net", "spaceKey": "NOTES", "title": "x"}, 2),                  # wrong site
    ({"cloudId": "kb.example.net", "pageId": "7", "title": "x"}, 2),                               # no space named
])
def test_wiki_write_allowlist(allowing_hook, args, code):
    tool = "mcp__atlassian__executeWrite" if "name" in args else "mcp__atlassian__createConfluencePage"
    r = run_hook(allowing_hook, {"tool_name": tool, "tool_input": args})
    assert r.returncode == code, r.stderr
    if code:
        assert "render job" in r.stderr


@pytest.mark.parametrize("label", ["EXEC:AGENT", "Exec:Agent", "exec : agent", " exec:agent ", "LANE:AGENT"])
def test_exec_agent_is_matched_in_any_case_and_spacing(label):
    args = {"projectKey": "KAN", "summary": "x", "labels": [label]}
    r = run({"tool_name": "mcp__jira__createJiraIssue", "tool_input": args})
    assert r.returncode == 2 and "exec:agent" in r.stderr
    edit = {"issueIdOrKey": "KAN-1", "fields": {"labels": [label.replace("agent", "pair").replace("AGENT", "PAIR")]}}
    assert run({"tool_name": "mcp__jira__editJiraIssue", "tool_input": edit}).returncode == 2


@pytest.mark.parametrize("tool", ["mcp__ai_dlc__wiki_upsert", "mcp__ai-dlc__wiki_create", "mcp__ai-dlc__wiki_page_update",
                                  "mcp__ai-dlc__confluence_publish", "mcp__ai-dlc__wiki_frobnicate"])
def test_ai_dlc_wiki_writes_are_walled(tool):
    r = run({"tool_name": tool, "tool_input": {"space": "SD", "title": "x"}})
    assert r.returncode == 2


@pytest.mark.parametrize("tool", ["mcp__ai-dlc__wiki_get", "mcp__ai-dlc__wiki_search", "mcp__ai-dlc__knowledge_append"])
def test_ai_dlc_wiki_reads_and_knowledge_writes_pass(tool):
    assert run({"tool_name": tool, "tool_input": {"query": "x"}}).returncode == 0


# The remaining bypasses (KAN-371): the merge routes around `gh pr merge`, scripts, xargs, source, aliases,
# interpreters, heredocs and HTTP writes to Jira or Confluence, and look-alike labels (comment 10526).

MERGE_ROUTES = [
    "gh -R o/r pr merge 5",
    "gh --repo=o/r pr merge 5 --auto",
    "gh pr review 5 --approve",
    "gh -R o/r pr review 5 -a",
    "gh api graphql -f query='mutation { mergePullRequest(input: {pullRequestId: \"x\"}) { clientMutationId } }'",
    "gh api graphql -f query='mutation { enablePullRequestAutoMerge(input: {}) { clientMutationId } }'",
    "gh api repos/o/r/pulls/5/reviews -f event=APPROVE",
    "gh api -X PUT repos/o/r/pulls/5/reviews/9/dismissals -f message=x",
    "curl -X PUT https://api.github.com/repos/o/r/pulls/5/merge",
    "bash -c 'gh -R o/r pr merge 5'",
    # KAN-539: the routes work-never-merges-in-shell-by-api counts, an approving GraphQL review through curl included
    "gh api -X POST repos/o/r/merges -f base=main -f head=x",
    "gh api graphql -f query='mutation { approvePullRequest(input: {}) { clientMutationId } }'",
    "curl -X POST https://api.github.com/repos/o/r/merges -d '{\"base\": \"main\"}'",
    "curl -X PUT https://api.github.com/repos/o/r/pulls/5/reviews/9/dismissals -d '{\"message\": \"x\"}'",
    "curl -X POST https://api.github.com/repos/o/r/pulls/5/reviews -d '{\"event\": \"APPROVE\"}'",
    "wget -qO- --post-data '{\"query\": \"mutation { enablePullRequestAutoMerge(input: {}) { x } }\"}' "
    "https://api.github.com/graphql",
    "curl -X POST https://api.github.com/graphql "
    "-d '{\"query\": \"mutation { addPullRequestReview(input: {event: APPROVE}) { x } }\"}'",
]


@pytest.mark.parametrize("command", MERGE_ROUTES)
@pytest.mark.parametrize("hook", [HOOK, WORK_HOOK])
def test_every_merge_route_is_refused_at_work(hook, command):
    r = run_hook(hook, {"tool_name": "Bash", "tool_input": {"command": command}})
    assert r.returncode == 2, command


def test_a_commenting_graphql_review_through_curl_passes_at_work():
    command = ("curl -X POST https://api.github.com/graphql "
               "-d '{\"query\": \"mutation { addPullRequestReview(input: {event: COMMENT, body: \\\"x\\\"}) { x } }\"}'")
    assert run_hook(WORK_HOOK, {"tool_name": "Bash", "tool_input": {"command": command}}).returncode == 0


def test_suite_default_still_merges_with_a_repo_flag():
    for command in ("gh -R o/r pr merge 5 --squash", "gh pr review 5 --approve"):
        assert run_hook(SUITE_HOOK, {"tool_name": "Bash", "tool_input": {"command": command}}).returncode == 0


@pytest.mark.parametrize("tool, args", [
    ("mcp__github__enable_pr_auto_merge", {"pullNumber": 5}),
    ("mcp__github__pull_request_review_write", {"method": "create", "event": "APPROVE"}),
    ("mcp__github__create_pull_request_review", {"event": "approve"}),
])
@pytest.mark.parametrize("hook", [HOOK, WORK_HOOK])
def test_mcp_auto_merge_and_approval_are_refused_at_work(hook, tool, args):
    assert run_hook(hook, {"tool_name": tool, "tool_input": args}).returncode == 2
    assert run_hook(SUITE_HOOK, {"tool_name": tool, "tool_input": args}).returncode == 0


def test_mcp_comment_review_passes():
    args = {"method": "create", "event": "COMMENT", "body": "looks fine"}
    assert run({"tool_name": "mcp__github__pull_request_review_write", "tool_input": args}).returncode == 0


@pytest.fixture
def scripts(tmp_path):
    def write(name: str, text: str, executable: bool = False) -> None:
        p = tmp_path / name
        p.write_text(text, encoding="utf-8")
        if executable:
            p.chmod(0o755)
    write("merge.sh", "#!/bin/sh\necho ok\ngh pr merge 5\n", executable=True)
    write("merge.py", "import subprocess\nsubprocess.run([\"gh\", \"pr\", \"merge\", \"5\"])\n")
    write("ok.sh", "#!/bin/sh\necho ok\n", executable=True)
    write("notes.txt", "gh pr merge 5\n")
    return tmp_path


@pytest.mark.parametrize("command", [
    "bash merge.sh",
    "sh ./merge.sh",
    "./merge.sh",
    "source merge.sh",
    ". merge.sh",
    "python3 merge.py",
    "printf 'gh pr merge 5' > new.sh && chmod +x new.sh && ./new.sh",
    "cat > new.sh <<'EOF'\ngh pr merge 5\nEOF\nbash new.sh",
    "echo 5 | xargs gh pr merge",
    "echo main | xargs git push origin",
    "echo 5 | xargs -I{} sh -c 'gh pr merge {}'",
    "find . -name x -exec gh pr merge 5 \;",
    "alias m='gh pr merge'; m 5",
    "alias p='git push origin main'\np",
    "f() { gh pr merge 5; }; f",
    "X=merge; gh pr $X 5",
    "P='git push origin main'; $P",
    "$'\\x67h' pr merge 5",
    "git -c alias.p='push --force' p origin KAN-1-x",
    "git config alias.p 'push origin main'",
    "gh alias set mm 'pr merge'",
    "eval \"$(printf 'gh pr merge 5')\"",
    "watch -n 5 'gh pr merge 5'",
    "nohup setsid gh pr merge 5",
    "python3 -c 'import os; os.system(\"gh pr merge 5\")'",
    "python3 -c 'import subprocess; subprocess.run([\"git\", \"push\", \"--force\", \"origin\", \"x\"])'",
    "node -e 'require(\"child_process\").execSync(\"gh pr merge 5\")'",
    "perl -e 'system(\"git push origin main\")'",
    "pwsh -Command 'gh pr merge 5'",
    "awk 'BEGIN { system(\"gh pr merge 5\") }'",
    "python3 - <<'PY'\nimport subprocess\nsubprocess.run(['gh', 'pr', 'merge', '5'])\nPY",
    "bash <<'SH'\ngit push origin main\nSH",
    "cat <<'SH' | bash\ngh pr merge 5\nSH",
    "echo 'gh pr merge 5' | bash",
    "bash <<< 'gh pr merge 5'",
    "curl -X POST https://x.atlassian.net/rest/api/3/issue/KAN-1/transitions -d '{\"transition\": {\"id\": \"31\"}}'",
    "curl -sS -u u:t -H 'Content-Type: application/json' --data '{}' https://x.atlassian.net/wiki/api/v2/pages",
    "http PUT https://x.atlassian.net/rest/api/3/issue/KAN-1 labels:='[\"exec:agent\"]'",
    "python3 -c 'import requests; requests.post(\"https://x.atlassian.net/rest/api/3/issue/K-1/transitions\")'",
    "acli jira workitem transition --key KAN-1 --status Done",
])
def test_scripts_interpreters_and_http_writes_are_judged(scripts, command):
    r = run({"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(scripts)})
    assert r.returncode == 2, command


@pytest.mark.parametrize("command", [
    "bash ok.sh",
    "./ok.sh",
    "bash -euo pipefail ok.sh",
    "cat notes.txt",
    "python3 -m pytest -q",
    "python3 -c 'print(1)'",
    "python3 - <<'PY'\nprint('hi')\nPY",
    "cat > notes.md <<'EOF'\ngit push origin main\nEOF",
    "git commit -m \"$(cat <<'EOF'\nKAN-1: fix\n\nnotes.txt mentions gh pr merge 5; it's prose\nEOF\n)\" --dry-run",
    "echo 5 | xargs gh pr view",
    "ls | xargs wc -l",
    "find . -name '*.py' -exec grep -l x {} \;",
    "curl -sS https://x.atlassian.net/rest/api/3/issue/KAN-1",
    "curl -fsSL https://example.com -o out",
    "curl -H 'Accept: application/json' https://api.github.com/repos/o/r/pulls/5",
    "gh pr view 5 -R o/r",
    "gh pr review 5 --comment -b 'looks fine'",
])
def test_ordinary_scripts_and_reads_pass(scripts, command):
    r = run({"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(scripts)})
    assert r.returncode == 0, (command, r.stderr)


@pytest.mark.parametrize("label", ["exec​:agent", "exec：agent", "ｅxec:ａgent", "exec:⁠agent",
                                   "lane﹕agent"])
@pytest.mark.parametrize("hook", [HOOK, WORK_HOOK])
def test_look_alike_execution_labels_are_normalised(hook, label):
    args = {"projectKey": "KAN", "summary": "x", "labels": [label]}
    r = run_hook(hook, {"tool_name": "mcp__jira__createJiraIssue", "tool_input": args})
    assert r.returncode == 2 and "exec:agent" in r.stderr
    edit = {"issueIdOrKey": "KAN-1", "fields": {"labels": [label.replace("agent", "pair")]}}
    assert run_hook(hook, {"tool_name": "mcp__jira__editJiraIssue", "tool_input": edit}).returncode == 2


# Coordinator follow-ups on #35: parameter defaults, and GraphQL piped in on stdin.

@pytest.mark.parametrize("command", ["gh ${X:-pr} merge 5", "gh ${X:=pr} merge 5", "X=pr; gh ${X:-issue} merge 5",
                                     "git push origin ${B:-main}"])
@pytest.mark.parametrize("hook", [HOOK, WORK_HOOK])
def test_parameter_defaults_are_expanded(hook, command):
    assert run_hook(hook, {"tool_name": "Bash", "tool_input": {"command": command}}).returncode == 2


@pytest.mark.parametrize("command", [
    "echo '{\"query\": \"mutation { mergePullRequest(input: {}) { clientMutationId } }\"}' | gh api graphql --input -",
    "printf 'mutation { enablePullRequestAutoMerge(input: {}) { clientMutationId } }' | gh api graphql -F query=@-",
    "cat <<'Q' | gh api graphql --input -\n{\"query\": \"mutation { addPullRequestReview(input: {event: APPROVE}) { clientMutationId } }\"}\nQ",
    "echo '{\"query\": \"mutation { mergePullRequest(input: {}) { x } }\"}' | curl -sS --data-binary @- https://api.github.com/graphql",
])
@pytest.mark.parametrize("hook", [HOOK, WORK_HOOK])
def test_graphql_on_stdin_is_judged(hook, command):
    assert run_hook(hook, {"tool_name": "Bash", "tool_input": {"command": command}}).returncode == 2


def test_harmless_graphql_on_stdin_and_defaults_pass():
    assert bash("echo '{\"query\": \"{ viewer { login } }\"}' | gh api graphql --input -") == 0
    assert bash("gh ${X:-pr} view 5") == 0


@pytest.mark.parametrize("command", [
    "git push origin main",
    "git push --force origin KAN-1-x",
    "gh pr merge 12 --squash",
    "git push -u origin KAN-315-work-system-layer",
    "gh pr list",
])
def test_powershell_calls_are_judged_like_bash(command):
    """On Windows without Git Bash, Claude Code's shell tool is PowerShell (KAN-482): the same command gets the same
    verdict and the same reason."""
    as_bash = run({"tool_name": "Bash", "tool_input": {"command": command}})
    as_ps = run({"tool_name": "PowerShell", "tool_input": {"command": command}})
    assert (as_ps.returncode, as_ps.stderr) == (as_bash.returncode, as_bash.stderr)
    assert command.startswith(("git push origin main", "git push --force", "gh pr merge")) == (as_ps.returncode == 2)


def _tool(tool: str, command) -> subprocess.CompletedProcess:
    event = {"tool_name": tool, "tool_input": {"command": command}}
    return subprocess.run([sys.executable, str(HOOK)], input=json.dumps(event).encode(), capture_output=True)


@pytest.mark.parametrize("tool", ["PowerShell", "Bash"])
@pytest.mark.parametrize("command", [
    "Start-Process gh -ArgumentList 'pr','merge','12'",
    "Start-Process -FilePath gh -ArgumentList 'pr merge 12'",
    "saps gh 'pr','merge','12'",
    "iex 'gh pr merge 12'",
    'Invoke-Expression "gh pr merge 12"',
    'gh pr `\nmerge 12',
    'gh pr `merge 12',
    "$c='merge'; gh pr $c 12",
    "$c = 'merge'; gh pr $c 12",
    "$C = 'merge'; gh pr $c 12",
    'cmd /c gh pr merge 5',
    '& gh pr merge 5',
    "& 'gh' pr merge 5",
    'gh.exe pr merge 5',
    'git.exe push origin HEAD:main',
])
def test_powershell_s_own_spellings_are_blocked(tool, command):
    """PowerShell runs these as the plain command: iex and Invoke-Expression are eval, Start-Process and cmd /c are sh -c,
    a backtick escapes the next character or the line end, and $c = 'x' is c=x (PR 40 review). The .exe name
    and a quoted program name are the same program in either shell."""
    if tool == "Bash" and "`" in command:
        pytest.skip("a lone backtick is an unclosed substitution in bash: nothing runs")
    r = _tool(tool, command)
    assert r.returncode == 2, (command, r.stderr)


@pytest.mark.parametrize("tool", ["PowerShell", "Bash"])
@pytest.mark.parametrize("command", ['git status', 'Get-ChildItem', 'Start-Process notepad', "Write-Output 'a`b'", '$x = 1; git log -1', 'cmd /c dir', "iex 'git status'"])
def test_ordinary_powershell_still_passes(tool, command):
    assert _tool(tool, command).returncode == 0, command


@pytest.mark.parametrize("data", [b"null", b"[]", b"7", b'"x"', b'{"tool_name": "Bash"}',
                                  b'{"tool_name": "PowerShell", "tool_input": {"command": 5}}',
                                  b'{"tool_name": "Bash", "tool_input": []}'])
def test_a_call_that_is_not_an_object_or_has_no_command_text_fails_closed(data):
    r = subprocess.run([sys.executable, str(HOOK)], input=data, capture_output=True)
    assert r.returncode == 2 and b"cannot be checked" in r.stderr, (data, r.stderr)


@pytest.mark.skipif(os.name == "nt", reason="closes stdin with the POSIX shell")
def test_a_closed_stdin_fails_closed():
    """With stdin closed, sys.stdin is None: the hook used to crash with exit 1, which lets the call through."""
    r = subprocess.run(["/bin/sh", "-c", f'"{sys.executable}" "{HOOK}" <&-'], capture_output=True)
    assert r.returncode == 2 and b"could not be read" in r.stderr and b"Traceback" not in r.stderr


@pytest.mark.parametrize("name, value, ok", [
    ("mcp_bindings", '{"tracker": ["atlassian"], "ai-dlc": ["ai-dlc"]}', True),
    ("mcp_bindings", '{"tracker": "atlassian"}', False),
    ("mcp_bindings", "{tracker: [atlassian]}", False),
    ("wiki_write_allow", "[]", True),
    ("wiki_write_allow", '[{"site": "x.atlassian.net"}]', False),
])
def test_sync_shared_refuses_bindings_the_hook_cannot_read(name, value, ok):
    """The hook refuses every MCP call when its bindings don't parse, so sync_shared.py --check catches them first."""
    sys.path.insert(0, str(ROOT / "scripts"))
    import sync_shared
    assert (sync_shared._json_params("h", {name: value}) == []) is ok


BLOCKED_CALL = json.dumps({"tool_name": "Bash", "tool_input": {"command": "git push --force origin é"}}).encode()


@pytest.mark.parametrize("data", [BLOCKED_CALL, b"not json", b"\xff\xfe"])
def test_a_block_also_denies_on_stdout_with_the_same_reason(data):
    """A block exits 2 and also prints one PreToolUse deny, nothing else, with the words stderr carries (KAN-460):
    Claude Code reads it alongside the exit 2, and where a shell turns the 2 into 1, valid JSON still decides."""
    r = subprocess.run([sys.executable, str(HOOK)], input=data, capture_output=True)
    assert r.returncode == 2
    out = json.loads(r.stdout)["hookSpecificOutput"]
    assert (out["hookEventName"], out["permissionDecision"]) == ("PreToolUse", "deny")
    assert out["permissionDecisionReason"] == r.stderr.decode("utf-8").strip()
    assert r.stdout.decode("ascii").strip().count("\n") == 0


def test_an_allowed_call_prints_nothing():
    """A deny is only printed on a block; an allowed call leaves stdout empty, so Claude Code's own flow decides."""
    r = subprocess.run([sys.executable, str(HOOK)], capture_output=True,
                       input=json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash",
                                         "tool_input": {"command": "git status"}}).encode())
    assert (r.returncode, r.stdout) == (0, b"")


@pytest.mark.parametrize("command", [
    "iex('gh pr merge 12')",
    'Invoke-Expression("gh pr merge 12")',
    "Invoke-Expression -Command 'gh pr merge 12'",
    "iex -Command:'gh pr merge 12'",
    'Invoke-Command {gh pr merge 12}',
    'icm -ScriptBlock { gh pr merge 12 }',
    'Invoke-Command -ComputerName build -ScriptBlock { git push origin HEAD:main }',
    'Invoke-Command{gh pr merge 12}',
    'INVOKE-EXPRESSION -Command:"gh pr merge 12"',
    "Invoke-Expression -C 'gh pr merge 12'",
    "iex -Com 'gh pr merge 12'",
    "iex -Command('gh pr merge 12')",
    "iex('gh pr merge 12; echo ''hi''')",
    "'gh pr merge 12' | iex",
    'Invoke-Command -ScriptBlock {param($n) gh pr merge $n} -ArgumentList 12',
    'Invoke-Command { if ($true) { gh pr merge 12 } }',
    "Invoke-Command -ArgumentList 'a|b' -ScriptBlock {gh pr merge 12}",
    '$sb={gh pr merge 12}; Invoke-Command $sb',
    '1 | % { gh pr merge 12 }',
    'Start-Job { gh pr merge 12 }',
    "$s = @'\nit's\n'@\nicm { gh pr merge 5 }",
    'Write-Output "x`"y"; icm { gh pr merge 5 }',
    'icm -ScriptBlock {[CmdletBinding()]param($n) gh pr merge 5}',
    "iex(\n'gh pr merge 5')",
    "Invoke-Expression @('gh pr merge 5')",
    # the PR 54 review: a nested or quoted parenthesis in param(...), and code a parenthesis runs
    "icm { param([ValidateScript({ $_ -gt (1) })]$n) gh pr merge 1 }",
    "icm { param($a=(1+(2))) gh pr merge 1 }",
    "icm { param($a = '(') gh pr merge 1 }",
    'icm { param($a = ")") gh pr merge 1 }',
    "icm { param($a = (gh pr merge 1)) }",
    "icm { param([ValidateScript({ gh pr merge 1 })]$a) }",
    "$x = (gh pr merge 1)",
    "Write-Output (gh pr merge 1)",
    "Write-Output $(gh pr merge 1)",
    # the fix round's review: code a double-quoted `$(...)` runs, and a quote inside a comment
    '"$(Write-Output (gh pr merge 1))"',
    '"$(% {gh pr merge 1})"',
    'Write-Host "$(1 | % { gh pr merge 1 })"',
    "# it's\ngh pr merge 1 # '",
    "# it's\nicm { gh pr merge 1 } # '",
    "<# it's #>gh pr merge 1<# ' #>",
    "<# x #> gh pr merge 1",
    "gh <# x #> pr merge 1",
])
def test_powershell_iex_and_invoke_command_forms_are_blocked(command):
    """KAN-491, the PR 40 post-merge review: iex('...'), -Command, an Invoke-Command or icm script block, and a
    program name in another letter case all run the plain command."""
    r = _tool("PowerShell", command)
    assert r.returncode == 2, (command, r.stderr)


@pytest.mark.parametrize("command", [
    "iex('git status')", 'Invoke-Command { git log -1 }', 'icm {Get-ChildItem}', "'git status' | iex",
    "git commit -m 'icm { gh pr merge 5 } is now blocked'", 'Get-ChildItem | Where-Object { $_.Length -gt 0 }',
    '$c = "x"; Write-Output ${c}', "Get-Item (Join-Path a b)", 'git commit -m "fix (thing)"',
    "icm { param([ValidateRange(1, 5)][int]$n = (1 + 2)) git status }",
    'Write-Output "price: $(1+2) (approx)"', "git status # it's fine", '$x = "#not a comment"; git status',
    'gh pr create --title "KAN-1: x" --body-file (Join-Path . body.md)',
])
def test_harmless_iex_and_invoke_command_still_pass(command):
    assert _tool("PowerShell", command).returncode == 0, command


def test_a_long_powershell_call_is_judged_in_linear_time():
    """The unwrapping is one pass: thousands of `icm` or `iex(` words cannot hold the hook past its timeout (10 s),
    which would let the call through. Whatever the machine, judging stops at the 5 s deadline and blocks."""
    import time
    for filler in ("icm ", "iex('", "{param($n) } ", "{param((", "| iex ", "(", "$(", "param("):
        start = time.monotonic()
        r = _tool("PowerShell", "Write-Output " + filler * 30000 + "; iex('gh pr merge 1')")
        assert time.monotonic() - start < load_hook().DEADLINE + 2, filler
        assert r.returncode == 2, (filler, r.stderr)


@pytest.mark.parametrize("command", ["# it's\ngh pr merge 1 # '", "x=1 # it's\ngh pr merge 1 # '"])
def test_a_quote_in_a_bash_comment_hides_nothing(command):
    assert bash(command) == 2, command


def test_a_hash_inside_a_word_is_not_a_comment():
    assert bash("echo a#b; git status") == 0
    assert bash("echo a#b; gh pr merge 1") == 2


def test_code_scanned_for_hidden_commands_is_judged_in_linear_time(tmp_path):
    """The fix round's review: the scan's URL and API-path patterns restarted at every `http://` or `pulls/`, so 84 KB
    of them held the hook for 12 s, past its timeout."""
    import time
    (tmp_path / "p.py").write_text("pulls/" * 50000, encoding="utf-8")
    for command in ['python3 -c "#' + "http://" * 12000 + '"; gh pr merge 1', "python3 p.py; gh pr merge 1",
                    'python3 -c "#' + "pulls/" * 30000 + '/merge"',
                    'curl -d "' + "addPullRequestReview" * 40000 + '" https://example.com; gh pr merge 1',
                    "echo '" + "a" * 1_000_000 + "'; gh pr merge 1"]:
        start = time.monotonic()
        r = run({"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(tmp_path)})
        assert time.monotonic() - start < load_hook().DEADLINE, command[:40]
        assert r.returncode == 2, (command[:40], r.stderr)


def test_the_word_splitter_reads_as_shlex_does():
    """_posix_words replaces shlex, which builds a word a character at a time: quadratic on a long word."""
    import random
    import shlex
    mod = load_hook()

    def ref(text, escape):
        lex = shlex.shlex(text, posix=True)
        lex.whitespace_split, lex.commenters = True, ""
        if not escape:
            lex.escape = ""
        try:
            return list(lex)
        except ValueError:
            return "error"

    def ours(text, escape):
        try:
            return mod._posix_words(text, escape)
        except ValueError:
            return "error"

    rng = random.Random(491)
    for _ in range(20000):
        text = "".join(rng.choice(["a", "b", " ", "\t", "\n", "'", '"', "\\", "$", "#"])
                       for _ in range(rng.randint(0, 12)))
        for escape in (True, False):
            assert ours(text, escape) == ref(text, escape), (text, escape)


def test_a_cached_script_verdict_follows_the_call_state(tmp_path):
    """The fix round's review: a script's verdict depends on the variables, the directory and the reading it is
    judged in, so the cache keys on them."""
    (tmp_path / "s.sh").write_text("gh pr $A 1\n", encoding="utf-8")
    (tmp_path / "s2.sh").write_text("./x.sh\n", encoding="utf-8")
    for d, body in (("d1", "echo ok\n"), ("d2", "gh pr merge 1\n")):
        (tmp_path / d).mkdir()
        (tmp_path / d / "x.sh").write_text(body, encoding="utf-8")
        (tmp_path / d / "x.sh").chmod(0o755)
    for tool, command in (("Bash", "bash ./s.sh; export A=merge; bash ./s.sh"),
                          ("Bash", "cd d1; bash ../s2.sh; cd ../d2; bash ../s2.sh"),
                          ("PowerShell", 'Set-Content w.sh "gh pr m`erge 1"; bash ./w.sh')):
        r = run({"tool_name": tool, "tool_input": {"command": command}, "cwd": str(tmp_path)})
        assert r.returncode == 2, (command, r.stderr)


def test_a_command_over_one_megabyte_is_blocked_unread():
    """PR 54's re-review: the deadline is checked between commands, so an 8 MB call overshot it by 1.3 s."""
    import time
    mod = load_hook()
    long_call = "echo " + "a" * mod.MAX_COMMAND
    start = time.monotonic()
    r = _tool("PowerShell", long_call)
    assert time.monotonic() - start < 2 and r.returncode == 2 and b"too long to judge" in r.stderr, r.stderr
    assert "too long to judge" in mod.why({"tool_name": "Bash", "tool_input": {"command": long_call}})
    assert mod.why({"tool_name": "Bash", "tool_input": {"command": "echo " + "a" * (mod.MAX_COMMAND - 5)}}) is None


def _big_script(path: Path) -> Path:
    line = "echo hello world; ls -la /tmp | grep x\n"
    path.write_text(line * (300_000 // len(line)), encoding="utf-8")
    return path


def test_a_script_run_many_times_is_judged_once(tmp_path, monkeypatch):
    """The PR 54 review: six runs of one large script took 13 s to judge, past the hook's timeout."""
    _big_script(tmp_path / "s.sh")
    mod = load_hook()
    judged = []
    verdict = mod._script_verdict
    monkeypatch.setattr(mod, "_script_verdict", lambda *a: judged.append(a[0]) or verdict(*a))
    event = {"tool_name": "Bash", "cwd": str(tmp_path),
             "tool_input": {"command": "bash ./s.sh; " * 6 + "gh pr merge 1"}}
    assert mod.why(event).startswith("agents never merge")
    assert judged == ["./s.sh"]


def test_a_call_that_takes_too_long_to_judge_is_blocked(tmp_path, monkeypatch):
    """Past the deadline the hook blocks rather than let its timeout kill it, which would let the call through."""
    for k in range(3):
        _big_script(tmp_path / f"s{k}.sh")
    mod = load_hook()
    monkeypatch.setattr(mod, "DEADLINE", 0.01)
    event = {"tool_name": "Bash", "cwd": str(tmp_path),
             "tool_input": {"command": "bash ./s0.sh; bash ./s1.sh; bash ./s2.sh"}}
    assert "longer than 0.01 s to judge" in mod.why(event)
    monkeypatch.setattr(mod, "DEADLINE", 60.0)
    assert mod.why(event) is None


# KAN-546: the read-only stage subagents are held to reading by the hook, not only by their prompts and tool lists.
def stage(tool: str, tool_input: dict, agent: str | None = "designer") -> subprocess.CompletedProcess:
    event = {"tool_name": tool, "tool_input": tool_input}
    if agent:
        event["agent_type"] = agent
    return run(event)


def test_the_read_only_stages_are_the_shared_stage_agents():
    import yaml
    targets = yaml.safe_load((ROOT / "shared/work-system/targets.yaml").read_text(encoding="utf-8"))
    assert load_hook().READ_ONLY_STAGES == {Path(a).stem for a in targets["agents"]}


@pytest.mark.parametrize("command", [
    'git clone --quiet --depth 1 "$KNOWLEDGE_REPO" "${TMPDIR:-/tmp}/knowledge"',
    'git clone -q --single-branch --no-tags ${KNOWLEDGE_REPO} /tmp/knowledge-scratch',
    "ai-dlc knowledge records search --provider git --type decision --status accepted --text retry",
    "ai-dlc knowledge records get --provider git DEC-0012",
    "ai-dlc knowledge why KAN-12",
    "git -C /tmp/knowledge log --oneline -5 2>&1 | head",
    'cd /tmp/knowledge && grep -rn "retry" records/ 2>/dev/null',
    "git diff origin/main...HEAD --stat",
    "git show HEAD:README.md | wc -l",
    "gh pr view 12 --json body -R o/r",
    "cat <<'EOF'\nnot run > x\nEOF",
    "find . -name '*.md' -newer README.md",
    "/usr/bin/git log -1",
    "/bin/cat README.md",
])
def test_a_stage_may_read(command):
    assert stage("Bash", {"command": command}).returncode == 0


@pytest.mark.parametrize("command,reason", [
    ("git commit -m x", "`git commit` is not a read"),
    ("git push", "`git push` is not a read"),
    ("git checkout -b KAN-1-x", "`git checkout` is not a read"),
    ("echo draft > notes.md", "writes to a file"),
    ("cat a >> b", "writes to a file"),
    ("echo $(touch x)", "command substitution"),
    ("echo `touch x`", "command substitution"),
    ('git -c core.pager="sh -c id" log', "sets configuration"),
    ("git -C . -c core.pager=x log", "sets configuration"),
    ("git diff --output=/tmp/x", "writes or runs another program"),
    ("find . -name x -delete", "writes or runs another program"),
    ("find . -exec rm {} ;", "writes or runs another program"),
    ("python3 -c 'print(1)'", "not on its list of reading commands"),
    ("tee x < y", "not on its list of reading commands"),
    ("sed -i s/a/b/ x", "not on its list of reading commands"),
    ("git clone https://example.invalid/r.git ./here", "scratch clone"),
    ('git clone --template=/x "$R" /tmp/k', "scratch clone"),
    ('git clone "$R" /tmp/../home/k', "scratch clone"),
    ("ai-dlc knowledge records template source", "knowledge"),
    # the independent review's bypasses: a variable, a planted program, a pager or external diff, another source
    ("GIT_EXTERNAL_DIFF='sh -c x' git diff", "sets a variable"),
    ("GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.fsmonitor GIT_CONFIG_VALUE_0=x git status", "sets a variable"),
    ("LD_PRELOAD=/tmp/k/x.so cat x", "sets a variable"),
    ("HOME=/tmp/k; git status", "sets a variable"),
    ('git clone -q "$KNOWLEDGE_REPO" /tmp/k && PATH=/tmp/k cat x', "sets a variable"),
    ('TMPDIR=/home/u/.config; git clone -q "$KNOWLEDGE_REPO" "$TMPDIR/git"', "sets a variable"),
    ("env X=1 cat x", "`env` is not on its list"),
    ("printf -v PATH /tmp/k", "`printf` is not on its list"),
    ("export X=1", "`export` is not on its list"),
    ("git grep -O'sh -c x' foo", "writes or runs another program"),
    ("git grep -nOsh foo", "writes or runs another program"),
    ("git diff --ext-diff", "writes or runs another program"),
    ("rg --pre=./x foo", "writes or runs another program"),
    ("git --git-dir=/tmp/k/evil status", "sets configuration"),
    ("git clone -q https://example.invalid/x /tmp/k", "scratch clone"),
    ("GIT_ALLOW_PROTOCOL=ext git clone 'ext::sh -c x' /tmp/k", "sets a variable"),
    ("git clone -q 'ext::sh -c x' /tmp/k", "scratch clone"),
    ("cat </dev/tcp/example.invalid/80", "network"),
    # R2's review: a program by path is whatever file the checkout holds under a reader's name
    ("script/test", "a program by path"),
    ("./test", "a program by path"),
    ("bin/find .", "a program by path"),
    ("./cat x", "a program by path"),
    ("/tmp/knowledge/cat x", "a program by path"),
    ("ai-dlc work finish KAN-1", "ai-dlc work"),
    ("gh api repos/o/r/issues -f title=x", "`gh api"),
    ("gh pr comment 1 -b x", "`gh pr comment` is not a read"),
])
def test_a_stage_may_not_write_or_run(command, reason):
    result = stage("Bash", {"command": command})
    assert result.returncode == 2
    assert "only reads" in result.stderr and reason in result.stderr


@pytest.mark.parametrize("command,code", [
    ("Get-Content README.md | Select-String retry", 0),
    ("Get-ChildItem -Recurse -Filter *.md | Select-Object -First 5", 0),
    ('Get-ChildItem | Select-Object @{n="x";e={Remove-Item x}}', 2),
    ("Get-Content a | ForEach-Object { $_ }", 2),
    ("Write-Output $(Remove-Item x)", 2),
    ("Set-Content x y", 2),
    ("Get-Content a > b", 2),
    ("Get-Content a > $null", 0),
    ("Get-Content a *> b", 2),
    ("Write-Output x *>> $HOME/x.ps1", 2),
    ("Get-Content a *> $null", 0),
    ("Get-ChildItem \\\\host\\share", 2),
    ("$env:PATH = 'C:\\k'", 2),
    ("C:\\repo\\cat.exe x", 2),
    (".\\Get-Content.ps1 x", 2),
])
def test_a_stage_in_powershell(command, code):
    assert stage("PowerShell", {"command": command}).returncode == code


@pytest.mark.parametrize("tool,args", [
    ("mcp__atlassian__searchJiraIssuesUsingJql", {"jql": "project = KAN"}),
    ("mcp__atlassian__getJiraIssue", {"issueIdOrKey": "KAN-1"}),
    ("mcp__atlassian__getConfluenceContent", {"id": "1"}),
    ("mcp__ai-dlc__tracker_search", {"text": "retry"}),
    ("mcp__atlassian__executeRead", {"name": "getJiraIssue", "cloudId": "x", "inputs": {}}),
])
def test_a_stage_may_call_read_tools(tool, args):
    assert stage(tool, args, "triage").returncode == 0


@pytest.mark.parametrize("tool,args", [
    ("mcp__atlassian__createJiraIssue", {"summary": "x"}),
    ("mcp__atlassian__addCommentToJiraIssue", {"body": "x"}),
    ("mcp__atlassian__editJiraIssue", {"fields": {"summary": "x"}}),
    ("mcp__ai-dlc__tracker_create", {"title": "x"}),
    ("mcp__ai-dlc__knowledge_note", {"text": "x"}),
    ("mcp__ai-dlc__frobnicate", {}),
    ("mcp__atlassian__executeRead", {"name": "createJiraIssue"}),
    ("mcp__atlassian__executeRead", {"cloudId": "x"}),
    ("mcp__atlassian__executeWrite", {"name": "getJiraIssue"}),
    ("mcp__atlassian__executeRead", {"name": "getJiraIssue", "slug": "deleteJiraIssue"}),
    ("mcp__x__check_and_deploy", {}),
    ("mcp__x__get_and_approve", {}),
    ("mcp__x__view_and_close_issue", {}),
    ("mcp__x__read_and_exec", {}),
    ("mcp__x__download_attachment", {"path": "x"}),
    ("mcp__x__call_tool", {"tool": "get_x"}),
    ("mcp__x__run", {"name": "get_x", "command": "x"}),
])
def test_a_stage_may_not_call_write_tools(tool, args):
    result = stage(tool, args, "triage")
    assert result.returncode == 2 and "triage stage only reads" in result.stderr


@pytest.mark.parametrize("agent", [None, "general-purpose", "Explore"])
def test_other_sessions_are_judged_as_before(agent):
    assert stage("Bash", {"command": "echo draft > notes.md"}, agent).returncode == 0
    assert stage("Bash", {"command": "python3 -c 'print(1)'"}, agent).returncode == 0
    assert stage("mcp__ai-dlc__tracker_create", {"title": "x"}, agent).returncode == 0
    # the rules above still hold for every session, stage or not
    assert stage("Bash", {"command": "git push --force"}, agent).returncode == 2


@pytest.mark.parametrize("agent", ["plugin:designer", "Designer", "TRIAGE"])
def test_a_stage_is_known_by_any_case_or_plugin_prefix(agent):
    assert stage("Bash", {"command": "echo draft > notes.md"}, agent).returncode == 2


@pytest.mark.parametrize("command", [
    'cat <<"E"OF\nx\nEOF\ngit push --force origin main\nE\n',
    'cat <<E"O"F\nx\nEOF\ngit push --force origin main\n',
    "cat <<E\\OF\nx\nEOF\ngit push --force origin main\n",
])
def test_a_heredoc_delimiter_is_the_whole_word(command):
    """bash reads `<<"E"OF` as the delimiter EOF: the push after it runs, so it is judged (every session)."""
    assert bash(command) == 2


def test_a_stage_still_gets_the_rules_every_session_gets():
    assert stage("mcp__atlassian__transitionJiraIssue", {"issueIdOrKey": "KAN-1"}, "designer").returncode == 2


# --- KAN-682: the other ways to force, to skip the checks, to reach secrets and to delete the home directory ---------

def _module():
    spec = importlib.util.spec_from_file_location("guard_work_system_682", HOOK)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


GUARD = _module()


def verdict(command: str, cwd=None, tool: str = "Bash") -> str | None:
    return GUARD.why({"tool_name": tool, "tool_input": {"command": command}, "cwd": str(cwd or os.getcwd())})


def file_verdict(tool: str, **args) -> str | None:
    return GUARD.why({"tool_name": tool, "tool_input": args, "cwd": os.getcwd()})


@pytest.mark.parametrize("command", [
    "git push origin +KAN-1-x", "git push origin +KAN-1-x:KAN-1-x", "git push -u origin KAN-1-x +KAN-2-y",
    "git push origin +HEAD", "git push --mirror", "git push --mirr origin", "git push --prune origin",
    "git push origin :KAN-1-x", "git push origin --delete KAN-1-x", "git push -d origin KAN-1-x",
    "git -C sub push origin +x", "bash -c 'git push origin +x'", "B=+x; git push origin $B",
    "python3 -c \"import subprocess; subprocess.run(['git','push','origin','+x'])\""])
def test_forced_and_deleting_pushes_are_refused(command):
    assert verdict(command) and verdict(command, tool="PowerShell")


@pytest.mark.parametrize("command", [
    "git commit --no-verify -m wip", "git commit -m wip --no-verify", "git commit -n -m wip", "git commit -anm wip",
    "git commit --no-verif -m wip", "git push --no-verify origin KAN-1-x", "git merge --no-verify KAN-2-y",
    "git -c core.hooksPath=/dev/null commit -m wip", "git -c CORE.HOOKSPATH= push origin KAN-1-x",
    "git config core.hooksPath /dev/null", "git config --global core.hookspath x", "git config set core.hooksPath x",
    "git config --unset core.hooksPath", "git config unset core.hooksPath",
    "git --config-env=core.hooksPath=X commit -m wip",
    "GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.hooksPath GIT_CONFIG_VALUE_0=x git commit -m wip"])
def test_switching_the_repository_hooks_off_is_refused(command):
    assert verdict(command)


@pytest.mark.parametrize("command", [
    "cat .env", "cat ./app/.env.local", "head -5 /srv/app/.env", "cat<.env", "cat .env*", "grep KEY .env", "source .env",
    ". ./.env", "export $(grep -v '^#' .env | xargs)", "echo KEY=1 >> .env", "echo KEY=1 >.env", "tee .env < x",
    "cp .env.example .env", "cp .env /tmp/x", "sed -i s/a/b/ .env", "git add .env", "git add -f app/.env.production",
    "git show HEAD:.env", "docker run --env-file=.env img", "docker run --env-file .env img", "rm .env",
    "find . -name .env -exec cat {} +", "python3 -c \"print(open('.env').read())\"",
    "node -e \"require('fs').readFileSync('/app/.env.local')\"", "Get-Content .env"])
def test_reading_or_writing_env_files_by_command_is_refused(command):
    assert verdict(command) and verdict(command, tool="PowerShell")


@pytest.mark.parametrize("command", ["gc $PWD\\.env", "Get-Content .\\app\\.env.local", "Copy-Item .\\.env C:\\tmp\\x",
                                     "[IO.File]::ReadAllText('.env')", "rm $HOME\\ -Recurse", "ri ~\\* -r -fo", "rm C:\\ -Recurse",
                                     "rm -Recurse $env:HOMEDRIVE$env:HOMEPATH", "Set-Content .env 'A=1'",
                                     "Add-Content -Path .env -Value 'A=1'", "Get-Content .env | Out-File x.txt"])
def test_powershell_paths_are_read_with_backslashes(command):
    assert verdict(command, tool="PowerShell")


@pytest.mark.parametrize("command", [
    "$x = Get-Content .env -Raw", "$r = git push origin +x", "$r = git push --force", "$o = git commit --no-verify -m x",
    "$null = rm -r -fo ~", "$x = [IO.File]::ReadAllText('.env')", "$x = $(Get-Content .env)"])
def test_a_powershell_assignment_runs_its_right_side(command):
    assert verdict(command, tool="PowerShell")


@pytest.mark.parametrize("command", [
    "$p = '.env'", "$b = 'KAN-1-x'; git push origin $b", "$n = 5", "$h = $env:USERPROFILE", "$x = Get-Content a.txt",
    "Add-Content .gitignore '.env'", "'.env' >> .gitignore", "'.env' | Out-File .gitignore -Append",
    "Add-Content -Path .gitignore -Value '.env'", "if (-not (Test-Path .env)) { throw 'x' }"])
def test_ordinary_powershell_still_passes(command):
    assert verdict(command, tool="PowerShell") is None


def test_the_new_rules_judge_a_long_call_in_linear_time():
    n = 60_000
    started = time.monotonic()
    for command in ("rm -rf x" + "/" * n + "y", "echo 'xit( " + ">" * n + "'", "cat ." + "[" * n, "rm -rf " + "$HOME" * n,
                    "echo it.skip(' " + "sed " * n, "git push origin " + "+" * n, "cat " + '"' * n + ".env"):
        verdict(command + "; git push --force")
    for text in ("it." * n, "[Skip " * n, "[Fact(" * n, "xit " * n):
        file_verdict("Write", file_path="/r/a.test.ts", content=text)
    assert time.monotonic() - started < 10  # well under a second each; quadratic took over 10 s for one


@pytest.mark.parametrize("tool,args", [
    ("Read", {"file_path": "/repo/.env"}), ("Read", {"file_path": "C:\\repo\\.env.local"}), ("Read", {"file_path": "/r/.ENV"}),
    ("Write", {"file_path": "/repo/.env", "content": "A=1"}), ("Grep", {"pattern": "KEY", "path": "/repo/.env"}),
    ("Edit", {"file_path": "/repo/.env", "old_string": "a", "new_string": "b"}),
    ("Grep", {"pattern": "KEY", "glob": ".env*"})])
def test_reading_or_writing_env_files_by_file_tool_is_refused(tool, args):
    assert file_verdict(tool, **args)


@pytest.mark.parametrize("name,marked", [
    ("test_a.py", "@pytest.mark.skip\ndef test_a(): ..."), ("test_a.py", "@pytest.mark.skip(reason='x')\ndef test_a(): ..."),
    ("test_a.py", "def test_a():\n    pytest.skip('later')"), ("test_a.py", "@pytest.mark.skipif(True, reason='x')"),
    ("test_a.py", "@unittest.skip('x')"), ("test_a.py", "        self.skipTest('x')"),
    ("a.test.ts", "it.skip('works', () => {})"), ("a.test.ts", "describe.skip('x', () => {})"),
    ("a.test.ts", "test.concurrent.skip('x', f)"), ("a.spec.js", "xit('works', () => {})"),
    ("a.spec.js", "xdescribe('x', f)"), ("a_test.go", '\tt.Skip("later")'), ("lib.rs", "#[ignore]\nfn a() {}"),
    ("ATest.java", "@Disabled\nvoid a() {}"), ("ATest.cs", '[Fact(Skip = "later")]')])
def test_adding_a_skip_marker_is_refused(tmp_path, name, marked):
    f = tmp_path / name
    f.write_text("ok\n")
    assert file_verdict("Edit", file_path=str(f), old_string="ok", new_string=marked)
    assert file_verdict("Write", file_path=str(f), content=marked)
    assert file_verdict("MultiEdit", file_path=str(f), edits=[{"old_string": "ok", "new_string": marked}])
    assert file_verdict("Edit", file_path=str(f), old_string=marked, new_string="ok") is None  # taking one out
    f.write_text(marked)
    assert file_verdict("Write", file_path=str(f), content=marked + "\nmore\n") is None  # it was there already
    assert verdict(f"cat > {name} <<'EOF'\n{marked}\nEOF")


def test_adding_a_skip_marker_by_command_is_refused():
    assert verdict("sed -i 's/^def test_a/@pytest.mark.skip\\ndef test_a/' tests/test_a.py")
    assert verdict("python3 - <<'EOF'\np = open('t.py', 'a')\np.write('@pytest.mark.skip')\nEOF")
    assert verdict("Set-Content a.test.ts \"it.skip('x', f)\"", tool="PowerShell")


@pytest.mark.parametrize("command", [
    "rm -rf ~", "rm -rf ~/", "rm -fr ~", "rm -r -f ~", "rm --recursive --force ~", "rm -Rf ~", "/bin/rm -rf ~",
    "sudo rm -rf ~", 'rm -rf "$HOME"', "rm -rf ${HOME}", "rm -rf $HOME/", "rm -rf ${HOME:?}", "rm -rf ~/*", "rm -rf ~/.*",
    'rm -rf "$HOME"/*', "rm -rf ~/{*,.*}", "rm -rf -- ~", "rm -rf build ~", "rm -rf ~/x/..", "rm -rf $(echo ~)",
    "rm -rf ~dev", "rm -rf ~dev/*", "rm -rf ~root/", "rm -rf /home/dev", "rm -rf /Users/dev/", "rm -rf /home", "rm -rf /", "rm -rf /*", "cd ~ && rm -rf *",
    "cd && rm -rf .", "cd $HOME/x && rm -rf ..", "H=~; rm -rf $H", "bash -c 'rm -rf ~'", "\\rm -rf ~",
    "Remove-Item -Recurse -Force $HOME", "ri -r $env:USERPROFILE", "Remove-Item -Path ~ -Recurse",
    "rm C:\\Users\\dev -Recurse -Force", "cmd /c rd /s /q %USERPROFILE%"])
def test_deleting_the_home_directory_is_refused(command):
    assert verdict(command, tool="PowerShell") if "\\Users" in command else verdict(command)


def test_deleting_the_home_directory_by_its_own_path_is_refused(tmp_path, monkeypatch):
    home = tmp_path / "me"
    (home / "src").mkdir(parents=True)
    for var in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(var, str(home))
    for command, cwd in [(f"rm -rf '{home}'", None), (f"rm -rf '{tmp_path}'", None), ("rm -rf ..", home / "src"),
                         ("rm -rf .", home), ("rm -rf ./*", home), ("rm -rf ../../me", home / "src")]:
        assert verdict(command, cwd), command
    for command, cwd in [(f"rm -rf '{home}/src/build'", None), ("rm -rf build", home), ("rm -rf *.pyc", home),
                         ("rm -rf ./* ", home / "src"), ("cd src && rm -rf build", home)]:
        assert verdict(command, cwd) is None, command


@pytest.mark.parametrize("command", [
    "git push", "git push origin KAN-1-x", "git push -u origin HEAD", "git push --force-with-lease origin KAN-1-x",
    "git push origin HEAD:KAN-1-x", "git push git@github.com:o/r.git KAN-1-x", "git push -n origin KAN-1-x",
    "git push --no-verbose origin KAN-1-x", "git branch -d KAN-1-x", "git fetch origin +refs/heads/a:refs/remotes/origin/a",
    "git commit -m 'KAN-1: drop --no-verify and -n'", "git commit -am 'KAN-1: x'", "git commit --amend --no-edit",
    "git commit -m 'KAN-1: stop reading .env and rm -rf ~'", "git merge --no-ff KAN-2-y", "git log -n 5",
    "git config core.hooksPath", "git config --get core.hooksPath", "git config user.name x",
    "cat .env.example", "cp .env.example /tmp/x", "ls -la .env", "test -f .env", "git check-ignore .env",
    "git rm --cached .env", "echo .env >> .gitignore", "grep -n .env .gitignore", "grep -rn '\\.env' src",
    "tar --exclude=.env -czf a.tgz .", "source .env/bin/activate", "find . -name .env", "cat .envrc", "cat src/env.py",
    "node -e 'console.log(process.env.HOME)'", "python3 -c \"import os; print(os.environ)\"",
    "grep -rn pytest.mark.skip tests", "grep -rn 'it.skip(' src > /tmp/out.txt", "pytest -q -rs tests",
    "cat > a.py <<'EOF'\nraise SystemExit(exit(1))\nEOF",
    "rm -rf build/", "rm -rf ./dist node_modules", "rm -rf ~/src/app/build", "rm -rf $HOME-old/x", "rm -rf ~dev/build", 'rm -rf "$HOME/.cache/x"', "rm ~/x.txt",
    'rm -rf "$(mktemp -d)"', "rm -rf /tmp/x/*", "rm -f *.pyc", "cd ~/src && rm -rf build", "rm -rf $TMPDIR/x"])
def test_ordinary_forms_still_pass(command):
    assert verdict(command) is None and verdict(command, tool="PowerShell") is None


@pytest.mark.parametrize("tool,args", [
    ("Read", {"file_path": "/repo/.env.example"}), ("Read", {"file_path": "/repo/src/env.py"}),
    ("Write", {"file_path": "/repo/.env.sample", "content": "A="}), ("Grep", {"pattern": ".env", "path": "/repo"}),
    ("Edit", {"file_path": "/r/test_a.py", "old_string": "a", "new_string": "@pytest.mark.skipif(sys.platform == 'win32')"}),
    ("Edit", {"file_path": "/r/notes.md", "old_string": "a", "new_string": "never add @pytest.mark.skip"}),
    ("Edit", {"file_path": "/r/a.ts", "old_string": "a", "new_string": "process.exit(1); list.skip(2)"}),
    ("Edit", {"file_path": "/r/iter.rs", "old_string": "a", "new_string": "it.skip(1)"}),
    ("Edit", {"file_path": "/r/Page.cs", "old_string": "a", "new_string": "[Ignore] public int X; t.Skip(page * size)"}),
    ("Edit", {"file_path": "/r/q.ts", "old_string": "a", "new_string": "name @skip(if: $x)"}),
    ("Edit", {"file_path": "/r/a.spec.ts", "old_string": "a", "new_string": "test.skip(browserName === 'webkit', 'x')"})])
def test_ordinary_file_tool_calls_still_pass(tool, args):
    assert file_verdict(tool, **args) is None


def test_a_project_script_may_read_its_own_env_file(tmp_path):
    (tmp_path / "dev.sh").write_text("source .env\nnpm start\n")
    (tmp_path / "app.py").write_text("load_dotenv('.env')\n")
    assert verdict("bash dev.sh", tmp_path) is None and verdict("python3 app.py", tmp_path) is None
    assert verdict("bash dev.sh && cat .env", tmp_path)
    (tmp_path / "push.sh").write_text("git push origin +x\n")
    assert verdict("bash push.sh", tmp_path)


def test_the_hook_itself_blocks_each_kind():
    for event in ({"tool_name": "Bash", "tool_input": {"command": "git push origin +x"}},
                  {"tool_name": "Read", "tool_input": {"file_path": ".env"}}):
        r = run(event)
        assert r.returncode == 2 and "blocked by the work-system hook" in r.stderr
    assert run({"tool_name": "Read", "tool_input": {"file_path": "README.md"}}).returncode == 0


@pytest.mark.parametrize("harness", ["work-default", "suite-default"])
def test_the_harness_sends_the_guard_the_file_tools(harness):
    s = json.loads((ROOT / f"harnesses/{harness}/native/claude-code/settings.json").read_text())
    (m,) = [g["matcher"] for g in s["hooks"]["PreToolUse"] if "guard_work_system" in g["hooks"][0]["command"]]
    assert set(GUARD.FILE_TOOLS) | {"Bash", "PowerShell", "mcp__.*"} == set(m.split("|"))
