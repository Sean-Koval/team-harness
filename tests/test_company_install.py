"""KAN-681: one install page, and a project install that gives a company its own flow or refuses.

The company copy is a clone of this checkout with a fictional overlay (`placeholder: false`), as `merge-team-flow` leaves
it. Installing from it before the build is committed used to print `clean` over the public placeholder flow."""

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from test_install_local import run

ROOT = Path(__file__).resolve().parents[1]
GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
MARK = "Acme's own flow: KAN-681 test line."
INSTALL_PAGE = ROOT / "docs/team-install.md"


def git(repo: Path, *args: str) -> None:
    subprocess.run([*GIT, *args], cwd=repo, check=True, capture_output=True)


def build_and_commit(repo: Path) -> None:
    """The install page's step 5, its own commands but for the branch switch and the push."""
    block = INSTALL_PAGE.read_text(encoding="utf-8").split("### 5. ", 1)[1].split("```sh\n", 1)[1].split("```", 1)[0]
    lines = [ln for ln in block.splitlines() if not ln.startswith(("git switch", "git push"))]
    assert lines[0] == "python3 scripts/build_generated.py" and lines[-1].startswith("git commit -m "), lines
    subprocess.run([sys.executable, *lines[0].split()[1:]], cwd=repo, check=True, capture_output=True)
    git(repo, *lines[1].split()[1:])
    git(repo, "commit", "-qm", "build")
    status = subprocess.run(["git", "status", "--porcelain"], cwd=repo, capture_output=True, text=True).stdout
    assert status == "", f"step 5 leaves files uncommitted: {status}"


@pytest.fixture(scope="module")
def company(tmp_path_factory) -> Path:
    repo = tmp_path_factory.mktemp("company") / "team-harness"
    subprocess.run(["git", "clone", "-q", "--no-local", str(ROOT), str(repo)], check=True, capture_output=True)
    for f in (ROOT / "scripts").glob("*.py"):  # the scripts as this checkout has them, committed or not
        shutil.copyfile(f, repo / "scripts" / f.name)
    subprocess.run([sys.executable, "scripts/build_generated.py"], cwd=repo, check=True, capture_output=True)
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "as main is after a merge", "--allow-empty")
    shutil.copytree(repo / "orgs/example-co", repo / "orgs/acme")
    org = repo / "orgs/acme/org.yaml"
    text = org.read_text(encoding="utf-8").replace("name: example-co", "name: acme", 1)
    text = text.replace("placeholder: true", "placeholder: false", 1)
    org.write_text(re.sub("COMPANY|WORKPROJ|SECPROJ|ESSPROJ|ARCHPROJ|CHGPROJ", lambda m: "AC" + m[0][:2], text),
                   encoding="utf-8")
    skill = repo / "orgs/acme/skills/org-process/SKILL.md"
    skill.write_text(skill.read_text(encoding="utf-8") + f"\n{MARK}\n", encoding="utf-8")
    targets = repo / "shared/work-system/targets.yaml"
    targets.write_text(targets.read_text(encoding="utf-8").replace("org: orgs/example-co", "org: orgs/acme"),
                       encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "overlay")
    return repo


@pytest.fixture
def work(tmp_path) -> Path:
    d = tmp_path / "svc"
    d.mkdir()
    git(d, "init", "-q")
    return d


def install(company: Path, work: Path, *mode: str, channel: str = "candidate") -> int:
    return run(company / "harnesses/work-default", "--scope", "project", "--target", work, "--channel", channel, *mode)


def test_the_install_carries_the_company_flow_or_refuses(company, work, capsys):
    assert install(company, work, "--apply") == 2  # the overlay is committed, its build isn't
    err = capsys.readouterr().err
    assert "orgs/acme" in err and "build_generated.py" in err and not (work / ".claude").exists()

    build_and_commit(company)
    assert install(company, work, "--apply") == 0 and install(company, work, "--check") == 0
    skills = work / ".claude/skills"
    assert MARK in (skills / "org-process/SKILL.md").read_text(encoding="utf-8")
    assert "orgs/acme/org.yaml" in (skills / "release-approvals/SKILL.md").read_text(encoding="utf-8")

    capsys.readouterr()
    assert install(company, work, "--apply", channel="stable") == 2  # stable is the public placeholder's
    assert "placeholder flow" in capsys.readouterr().err

    skill = company / "orgs/acme/skills/org-process/SKILL.md"  # the flow changes and nobody rebuilds
    skill.write_text(skill.read_text(encoding="utf-8") + "\nA new step.\n", encoding="utf-8")
    git(company, "commit", "-qam", "flow change")
    capsys.readouterr()
    assert install(company, work, "--check") == 1
    assert "before the last change" in capsys.readouterr().out
    build_and_commit(company)
    assert install(company, work, "--apply") == 0 and install(company, work, "--check") == 0


@pytest.mark.skipif(os.name == "nt", reason="the page's block is POSIX sh; Windows readers use the install page's")
def test_first_loop_check_passes_on_a_fresh_install_and_fails_without_the_skills(company, work):
    build = subprocess.run(["git", "log", "--format=%s", "-1"], cwd=company, capture_output=True, text=True).stdout
    if build.strip() != "build":
        build_and_commit(company)
    assert install(company, work, "--apply") == 0
    section = (ROOT / "docs/first-loop.md").read_text(encoding="utf-8").split("## Check the install", 1)[1]
    block = section.split("```sh\n", 1)[1].split("```", 1)[0]
    assert "$HOME/src/team-harness" in block

    def check() -> subprocess.CompletedProcess:
        return subprocess.run(["sh", "-eu", "-c", block.replace("$HOME/src/team-harness", str(company))], cwd=work,
                              capture_output=True, text=True, timeout=120)
    ok = check()
    assert ok.returncode == 0 and "clean: work-default@candidate" in ok.stdout, ok.stdout + ok.stderr
    for name in ("org-process", "release-approvals"):  # the files the page names, where the install writes them
        assert f".claude/skills/{name}/SKILL.md" in section and (work / f".claude/skills/{name}/SKILL.md").is_file()
    shutil.rmtree(work / ".claude/skills/org-process")
    bad = check()
    assert bad.returncode == 1 and "missing: skills/org-process/SKILL.md" in bad.stdout


def test_only_the_install_page_gives_install_steps():
    step = re.compile(r"install_local\.py\"?.*--apply|--scope project.*--apply|claude plugin install|"
                      r"claude mcp add .*\batlassian\b")
    def text(p: Path) -> str:
        return re.sub(r"\\\n\s*", "", p.read_text(encoding="utf-8"))  # one line per command
    assert step.search("py -3 $installer $workHarness --scope project --channel candidate --apply")  # the runbook's, once
    assert step.search(text(INSTALL_PAGE))
    pages = [ROOT / "README.md", ROOT / "orgs/README.md", *(ROOT / "docs").rglob("*.md"),
             *(ROOT / "evals/three-tool-pilot").glob("*.md")]
    found = [p.relative_to(ROOT).as_posix() for p in pages if step.search(text(p))]
    assert found == [INSTALL_PAGE.relative_to(ROOT).as_posix()]
