"""scripts/flow_merge.py: the checks behind the merge-team-flow skill (KAN-642).

The skill maps a team's written flow into an org overlay on the work machine. These tests hold the parts that must
not depend on judgement: a checkout that pushes to the public upstream is refused, an overlay with anything left
from the public example or an open question is not ready, and the dry run applies gates by the same code as the PR
check and only prints drafts.
"""

import shutil
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import flow_merge as fm  # noqa: E402

SKILL = ROOT / ".claude/skills/merge-team-flow"


def git(remotes: dict[str, str], shallow: str = "false", dirty: str = "", private: str = "true"):
    """A stub runner: `git remote -v` from `remotes`, and `gh api` answering `private`."""
    calls = []

    def run(cmd):
        calls.append(cmd)
        if cmd[:2] == ["git", "rev-parse"]:
            return 0, shallow + "\n"
        if cmd[:2] == ["git", "remote"]:
            return 0, "".join(f"{n}\t{u} (fetch)\n{n}\t{u} (push)\n" for n, u in remotes.items())
        if cmd[:2] == ["git", "status"]:
            return 0, dirty
        if cmd[0] == "gh":
            return (0, private + "\n") if private else (1, "not found")
        raise AssertionError(cmd)
    run.calls = calls
    return run


@pytest.mark.parametrize("url", ["https://github.com/Sean-Koval/team-harness", "https://github.com/sean-koval/team-harness.git",
                                 "git@github.com:Sean-Koval/team-harness.git", "ssh://git@github.com/Sean-Koval/team-harness"])
def test_preflight_refuses_a_push_to_the_public_upstream(url):
    problems, _ = fm.preflight(git({"origin": url}))
    assert any("public upstream" in p for p in problems)


def test_preflight_passes_a_private_copy_and_a_disabled_push():
    run = git({"origin": "DISABLED", "company": "git@github.com:acme-eng/team-harness.git"})
    problems, _ = fm.preflight(run)
    assert problems == []
    assert ["gh", "api", "repos/acme-eng/team-harness", "--jq", ".private"] in run.calls


def test_preflight_refuses_a_public_company_repository_and_a_shallow_clone():
    problems, _ = fm.preflight(git({"company": "https://github.com/acme-eng/harness"}, shallow="true", private="false"))
    assert any("public repository" in p for p in problems)
    assert any("shallow" in p for p in problems)


def test_preflight_notes_what_it_could_not_check():
    problems, notes = fm.preflight(git({"company": "https://github.com/acme-eng/harness"}, private=""))
    assert problems == [] and any("check it by hand" in n for n in notes)
    problems, notes = fm.preflight(git({}))
    assert problems == [] and any("laptop-only" in n for n in notes)


def test_status_flags_the_public_example():
    problems, _ = fm.status(ROOT / "orgs/example-co")
    text = "\n".join(problems)
    assert "placeholder is not false" in text
    assert "WORKPROJ" in text and "SECPROJ" in text
    assert "still the public placeholder" in text
    assert "flow-map.md is missing" in text


def filled_org(tmp_path: Path) -> Path:
    """A fictional company's finished overlay, in a copy of this repository's layout."""
    for rel in ("shared/work-system/targets.yaml", "shared/work-system/profiles"):
        src, dst = ROOT / rel, tmp_path / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        (shutil.copytree if src.is_dir() else shutil.copy)(src, dst)
    org = tmp_path / "orgs/acme"
    shutil.copytree(ROOT / "orgs/example-co", org)
    text = (org / "org.yaml").read_text()
    for old, new in {"example-co": "acme", "COMPANY-SITE": "acme.atlassian.net", "COMPANY-SPACE": "ENG",
                     "COMPANY-ORG": "acme-eng", "WORKPROJ": "WORK", "SREPROJ": "SRE", "SECPROJ": "SEC",
                     "ESSPROJ": "ESS", "ARCHPROJ": "ARCH", "CHGPROJ": "CHG"}.items():
        text = text.replace(old, new)
    data = yaml.safe_load(text)
    data["placeholder"] = False
    (org / "org.yaml").write_text(yaml.safe_dump(data, sort_keys=False))
    (org / "skills/org-process/SKILL.md").write_text(
        "---\nname: org-process\ndescription: How Acme runs work.\n---\n\n# How Acme runs work\n\nEvery change needs "
        "an SRE review on the work ticket.\n")
    (org / "flow-map.md").write_text(
        "# Flow map\n\n| # | Step | Source | Lands in | Status |\n| --- | --- | --- | --- | --- |\n"
        "| 1 | Open a WORK ticket | flow doc 1 | ticket_types.work | mapped |\n"
        "| 2 | SRE reviews every change | flow doc 2 | gates.sre | mapped |\n"
        "| 3 | Only a lead merges | flow doc 7 |  | not encoded |\n")
    targets = tmp_path / "shared/work-system/targets.yaml"
    targets.write_text(targets.read_text().replace("orgs/example-co", "orgs/acme"))
    return org


def test_status_passes_a_finished_overlay(tmp_path):
    org = filled_org(tmp_path)
    problems, notes = fm.status(org, root=tmp_path)
    assert problems == [], problems
    assert "flow-map: 3 steps, 3 done" in notes


@pytest.mark.parametrize("row, why", [
    ("| 4 | Message the ESS channel | flow doc 5 | org-process | ASK: which channel? |", "not one of"),
    ("| 4 | Message the ESS channel | flow doc 5 |  | mapped |", "names no place"),
    ("| 4 | <step> | <source> | <where> | mapped |", "template"),
])
def test_status_holds_an_open_flow_map_row(tmp_path, row, why):
    org = filled_org(tmp_path)
    with (org / "flow-map.md").open("a") as f:
        f.write(row + "\n")
    problems, _ = fm.status(org, root=tmp_path)
    assert any(why in p for p in problems), problems


def test_status_holds_a_tool_name_and_a_wrong_skill_name(tmp_path):
    org = filled_org(tmp_path)
    (org / "skills/ess-ops").mkdir()
    (org / "skills/ess-ops/SKILL.md").write_text("---\nname: ops\n---\n\nCall `createJiraIssue` in ESS.\n")
    problems, _ = fm.status(org, root=tmp_path)
    assert any("frontmatter name must be 'ess-ops'" in p for p in problems)
    assert any("createJiraIssue" in p for p in problems)


def test_status_holds_an_invalid_org(tmp_path):
    org = filled_org(tmp_path)
    data = yaml.safe_load((org / "org.yaml").read_text())
    data["gates"][1]["ticket"] = "no-such-type"  # infosec
    (org / "org.yaml").write_text(yaml.safe_dump(data, sort_keys=False))
    problems, _ = fm.status(org, root=tmp_path)
    assert any("no-such-type" in p for p in problems), problems


def test_dry_run_applies_gates_by_label_and_issue_type_and_files_nothing(tmp_path):
    org = filled_org(tmp_path)
    out = "\n".join(fm.dry_run(org, work_key="WORK-12", title="WORK-12: add a cache", issue_type="Story",
                               labels=["architecture"], paths=["src/cache.py"], repo="payments"))
    assert "placeholder" not in out
    assert "| architecture |" in out and "label architecture" in out
    assert "no matching issue_types" in out                       # ess waits for its issue type
    assert "Summary: Infosec review: payments" in out             # the ticket type's template, filled
    assert "Approved on the work ticket WORK-12" in out           # sre is approved on the work ticket
    assert "Infosec: <KEY>" in out and "nothing is filed or sent" in out


def test_the_skill_names_the_checks_it_runs():
    text = (SKILL / "SKILL.md").read_text()
    meta = yaml.safe_load(text.split("---")[1])
    assert meta["name"] == "merge-team-flow" == SKILL.name
    for cmd in ("flow_merge.py preflight", "flow_merge.py status", "flow_merge.py dry-run",
                "build_generated.py --restore", "sync_shared.py --check"):
        assert cmd in text
    rows = fm.flow_map_rows((SKILL / "flow-map.md").read_text())
    assert rows and set(rows[0]) == {"#", "step", "source", "lands in", "status"}


def test_cli_exit_codes(capsys):
    assert fm.main(["status", str(ROOT / "orgs/example-co")]) == 1
    assert fm.main(["dry-run", str(ROOT / "orgs/example-co"), "--work-key", "WORKPROJ-1"]) == 0
    assert "placeholder" in capsys.readouterr().out
