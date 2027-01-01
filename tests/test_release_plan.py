"""The release rule (scripts/release_plan.py): its decisions on scratch git repositories with the
repository's real commitizen configuration, the gate's verdicts, the package manifest against the
real tree, the Dockerfile and the computed closures, and pipeline.yml's wiring against the rule.
The seal, the one job that writes a version, is tests/test_release_seal.py's."""

import ast
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from contracts.release import IMAGES
from scripts import release_plan
from scripts.module_closure import first_party_packages
from scripts.release_plan import (
    ALWAYS_JOBS,
    BUILD_JOBS,
    DIGESTED,
    DOCKERFILE,
    NOT_SHIPPED,
    PACKAGES,
    PUBLISH_JOBS,
    RELEASE_JOBS,
    SUITES,
    Commitizen,
    DockerfileError,
    NoReuse,
    Plan,
    PlanError,
    PullRequestRun,
    ReleaseRun,
    Suite,
    changed_paths,
    check_commits,
    claimed_by,
    dockerfile_stages,
    due_suites,
    gate,
    image_inputs,
    matches,
    passed_run,
    passed_suites,
    plan_head,
    pyproject_digest,
    refuse_a_taken_tag,
)
from scripts.release_seal import RELEASE_BRANCH
from scripts.verify_netboot_initrd import stage1_files

REPO = Path(__file__).resolve().parents[1]
WORKFLOWS = REPO / ".github/workflows"
ACTION = REPO / ".github/actions/python-uv/action.yml"

# commitizen runs through uvx. CI installs uv (.github/actions/python-uv), so there a missing uvx
# fails these tests instead of skipping them.
needs_uvx = pytest.mark.skipif(shutil.which("uvx") is None and not os.environ.get("CI"),
                               reason="uvx (uv) is not on PATH")

# The squash commit that shipped #28 with no release, verbatim.
PR28_SQUASH = "Netboot: every boot stage reaches the configured Central (0014) (#28)"


@pytest.fixture(autouse=True)
def _hermetic_git(monkeypatch):
    for key, value in {"GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "test@example.invalid",
                       "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "test@example.invalid",
                       "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}.items():
        monkeypatch.setenv(key, value)
    for key in ("GITHUB_OUTPUT", "GITHUB_STEP_SUMMARY"):
        monkeypatch.delenv(key, raising=False)


class Scratch:
    """A scratch repository seeded with the real pyproject.toml ([tool.commitizen]) and one
    file in a shipped package, a doc and a test."""

    def __init__(self, root: Path, *, tag: str | None = "v0.8.0",
                 pyproject: str | None = None) -> None:
        self.root = root
        root.mkdir(parents=True)
        self.git("init", "-q", "-b", "main")
        self.commit("chore: seed", {
            "pyproject.toml": pyproject or (REPO / "pyproject.toml").read_text(),
            "player/service.py": "VALUE = 0\n", "central/app.py": "APP = 0\n",
            "docs/guide.md": "# Guide\n", "tests/test_x.py": "def test_x(): pass\n"})
        if tag:
            self.git("tag", tag)

    def git(self, *args: str) -> str:
        return subprocess.run(["git", "-C", str(self.root), "-c", "commit.gpgsign=false", *args],
                              check=True, capture_output=True, text=True).stdout.strip()

    def commit(self, message: str, files: dict[str, str] | None = None) -> str:
        for name, text in (files or {}).items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", message)
        return self.git("rev-parse", "HEAD")

    def plan(self):
        return plan_head(self.root, Commitizen(self.root))

    def push(self) -> ReleaseRun:
        return ReleaseRun(self.plan())

    def main(self, *args: str, output: Path) -> dict[str, str]:
        """release_plan's command line on this repository, and the outputs it wrote."""
        assert release_plan.main(["--repo", str(self.root), *args]) == 0
        return dict(line.split("=", 1) for line in output.read_text().splitlines())


@pytest.fixture
def scratch(tmp_path):
    return Scratch(tmp_path / "repo")


# --- the rule on scratch repositories ----------------------------------------------------------

@needs_uvx
def test_a_package_change_with_fix_releases_a_patch(scratch):
    scratch.commit("fix(player): steady frames", {"player/service.py": "VALUE = 1\n"})
    plan = scratch.plan()
    assert (plan.tag, plan.increment, plan.source) == ("v0.8.1", "PATCH", "commitizen")
    assert plan.since == "v0.8.0"
    assert {"node-debs", "release-roots", "central-image"} <= set(plan.packages)
    assert set(RELEASE_JOBS) <= set(ReleaseRun(plan).jobs)


@needs_uvx
def test_feat_releases_a_minor(scratch):
    scratch.commit("feat(central): a new view", {"central/app.py": "APP = 1\n"})
    plan = scratch.plan()
    assert (plan.tag, plan.increment, plan.source) == ("v0.9.0", "MINOR", "commitizen")
    assert plan.packages == ("central-image", "media-worker-image")
    # The composition root mounts the node routes, so it runs the node scenarios; a pull request
    # still needs no base-image rebuild.
    assert plan.suites == ("checks", "e2e", "node-pid1")
    assert PullRequestRun(plan).jobs == ("checks", "e2e", "node-pid1")
    assert "base-image" in ReleaseRun(plan).jobs


@needs_uvx
def test_a_base_check_change_runs_the_built_base_gate(scratch):
    scratch.commit("fix(base): refuse a stray unit",
                   {"scripts/device_root_checks.py": "CHECK = 1\n"})
    plan = scratch.plan()
    assert "base-bundle" in plan.packages
    assert "base-image" in plan.suites


@needs_uvx
def test_a_breaking_change_is_capped_to_minor_while_major_version_zero_holds(scratch):
    """pyproject's `major_version_zero = true`: a breaking change bumps the minor within 0.x --
    even on a fix, which would otherwise be a patch."""
    scratch.commit("fix(player)!: the handshake changes", {"player/service.py": "VALUE = 2\n"})
    plan = scratch.plan()
    assert (plan.tag, plan.increment) == ("v0.9.0", "MINOR")


@needs_uvx
def test_a_breaking_change_releases_a_major_without_major_version_zero(tmp_path):
    pyproject = (REPO / "pyproject.toml").read_text().replace("major_version_zero = true",
                                                               "major_version_zero = false")
    repo = Scratch(tmp_path / "repo", tag="v1.2.3", pyproject=pyproject)
    repo.commit("feat(player)!: a new wire format", {"player/service.py": "VALUE = 3\n"})
    plan = repo.plan()
    assert (plan.tag, plan.increment, plan.source) == ("v2.0.0", "MAJOR", "commitizen")


@needs_uvx
def test_a_package_change_with_only_non_bumping_commits_releases_an_automated_patch(scratch):
    scratch.commit("chore(deps): relock", {"uv.lock": "version = 1\n"})
    scratch.commit("ci: faster checks", {".github/workflows/checks.yml": "on: {}\n"})
    scratch.commit("test: one more case", {"tests/test_y.py": "def test_y(): pass\n"})
    plan = scratch.plan()
    assert plan.should_release
    assert (plan.tag, plan.increment) == ("v0.8.1", "PATCH")
    assert plan.source.startswith("automated")
    assert "central-image" in plan.packages


@needs_uvx
@pytest.mark.parametrize("files", [{"docs/guide.md": "# More\n"},
                                   {"tests/test_x.py": "def test_x(): assert 1\n"},
                                   {"README.md": "hello\n", ".claude/notes.md": "n\n"}])
def test_docs_or_tests_alone_release_nothing_whatever_the_commit_type(scratch, files):
    scratch.commit("feat: a documented feature", files)
    plan = scratch.plan()
    assert not plan.should_release
    assert plan.packages == () and plan.tag == ""
    assert ReleaseRun(plan).jobs == ("checks", "e2e")


@needs_uvx
def test_the_first_release_starts_from_zero(tmp_path):
    repo = Scratch(tmp_path / "repo", tag=None)
    repo.commit("feat: the first feature", {"player/service.py": "VALUE = 4\n"})
    plan = repo.plan()
    assert plan.since is None and plan.tag == "v0.1.0"


@needs_uvx
def test_the_real_history_releases_0_9_0(scratch):
    """PR #28 landed as a non-conventional squash (d7b19bd) after v0.8.0, and commitizen found
    nothing to bump, so 106 shipped files went out with no release. Under the rule those
    changed packages release on their own (an automated patch); with this branch's feat
    commit the release is v0.9.0."""
    scratch.commit(PR28_SQUASH, {"appliance/netboot_init.py": "STAGE = 1\n",
                                 "uplink/locate.py": "ORIGIN = 1\n"})
    assert scratch.plan().tag == "v0.8.1"
    scratch.commit("ci(release): a non-conventional commit can no longer skip a release "
                   "silently", {".github/workflows/pipeline.yml": "on: {}\n"})
    scratch.commit("feat(netboot): every boot stage reaches the configured Central (0014, #28)")
    plan = scratch.plan()
    assert (plan.tag, plan.increment, plan.source) == ("v0.9.0", "MINOR", "commitizen")
    assert {"base-bundle", "node-debs"} <= set(plan.packages)
    assert "release-assets" not in plan.packages          # pipeline.yml is not a release input
    assert "base-image" in plan.suites


@needs_uvx
def test_a_pull_request_refuses_a_non_conventional_commit_and_names_it(scratch):
    base = scratch.git("rev-parse", "HEAD")
    bad = scratch.commit(PR28_SQUASH, {"player/service.py": "VALUE = 5\n"})
    head = scratch.commit("fix(player): a conventional one")
    with pytest.raises(PlanError) as refused:
        check_commits(scratch.root, Commitizen(scratch.root), base, head)
    assert bad in str(refused.value) and PR28_SQUASH in str(refused.value)
    assert "fix(player)" not in str(refused.value)


@needs_uvx
def test_a_pull_request_allows_merge_commits(scratch):
    base = scratch.git("rev-parse", "HEAD")
    scratch.git("checkout", "-q", "-b", "topic")
    scratch.commit("feat(player): a topic", {"player/service.py": "VALUE = 6\n"})
    scratch.git("checkout", "-q", "main")
    scratch.commit("docs: meanwhile", {"docs/guide.md": "# Meanwhile\n"})
    scratch.git("checkout", "-q", "topic")
    scratch.git("merge", "-q", "--no-edit", "main")          # "Merge branch 'main' into topic"
    head = scratch.git("rev-parse", "HEAD")
    check_commits(scratch.root, Commitizen(scratch.root), base, head)


@needs_uvx
def test_pr_mode_plans_the_merge_ref_and_reports_what_merging_releases(scratch, tmp_path,
                                                                       monkeypatch, capsys):
    base = scratch.git("rev-parse", "HEAD")
    scratch.git("checkout", "-q", "-b", "topic")
    head = scratch.commit("feat(player): a topic", {"player/service.py": "VALUE = 7\n"})
    # GitHub's refs/pull/N/merge: base merged with head, checked out detached.
    scratch.git("checkout", "-q", "--detach", "main")
    scratch.git("merge", "-q", "--no-ff", "-m", f"Merge {head} into {base}", "topic")
    output, summary = tmp_path / "output", tmp_path / "summary"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    values = scratch.main("pr", "--base", base, "--head", head, output=output)
    # The report: what merging releases.
    assert ("merging releases v0.9.0 (packages: central-image, media-worker-image, node-debs, "
            "release-roots, increment: MINOR (commitizen), from commits: 2 "
            "since v0.8.0)") in summary.read_text()
    assert "::notice title=Release plan::merging releases v0.9.0" in capsys.readouterr().out
    # The action: this run tests the merge ref and releases nothing.
    assert values["revision"] == scratch.git("rev-parse", "HEAD")
    assert (values["should_release"], values["tag"], values["version"], values["since"]) == (
        "false", "", "", "")
    # The Player is a binary package of the one source package the base build installs from,
    # and the app root the node scenarios boot.
    assert json.loads(values["jobs"]) == ["base-image", "checks", "e2e", "node-pid1"]
    assert "Jobs: base-image, checks, e2e, node-pid1\n" in summary.read_text()


@needs_uvx
def test_pr_mode_fails_on_a_non_conventional_commit(scratch, capsys):
    base = scratch.git("rev-parse", "HEAD")
    head = scratch.commit("tidy things up", {"player/service.py": "VALUE = 8\n"})
    assert release_plan.main(["--repo", str(scratch.root), "pr", "--base", base,
                              "--head", head]) == 1
    assert f"::error title=release plan::commit \"{head}\": \"tidy things up\"" \
        in capsys.readouterr().out


@needs_uvx
def test_push_mode_reports_releasing_nothing(scratch, tmp_path, monkeypatch):
    scratch.commit("docs: clarify", {"docs/guide.md": "# Clear\n"})
    output = tmp_path / "output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    assert release_plan.main(["--repo", str(scratch.root), "push"]) == 0
    values = dict(line.split("=", 1) for line in output.read_text().splitlines())
    assert values["should_release"] == "false" and values["tag"] == ""
    assert json.loads(values["jobs"]) == ["checks", "e2e"]


# --- only a push to main releases -------------------------------------------------------------

EVERY_SUITE = tuple(sorted(suite.job for suite in SUITES))


def test_a_pull_request_run_lists_no_publishing_job_whatever_its_plan_forecasts():
    """The type, not a flag: a PullRequestRun of a plan that releases (every package changed,
    every suite due, a version computed) still starts only that plan's test suites."""
    plan = Plan("0" * 40, "v0.8.0", tuple(package.name for package in PACKAGES), EVERY_SUITE,
                version="0.9.0", increment="MINOR", source="commitizen")
    assert plan.should_release and plan.tag == "v0.9.0"
    run = PullRequestRun(plan)
    assert run.jobs == EVERY_SUITE and not run.releases
    assert not set(PUBLISH_JOBS) & set(run.jobs)
    assert {key: release_plan.outputs(run)[key] for key in ("tag", "version", "since")} == {
        "tag": "", "version": "", "since": ""}
    assert set(RELEASE_JOBS) <= set(ReleaseRun(plan).jobs)


def test_no_suite_publishes_and_no_plan_names_a_job_that_is_not_a_suite():
    """So a PullRequestRun, which lists its plan's suites, cannot list a publishing job."""
    for job in PUBLISH_JOBS:
        with pytest.raises(ValueError):
            Suite(job, always=True)
        with pytest.raises(ValueError):
            Plan("0" * 40, None, (), ("checks", job))
    assert not set(PUBLISH_JOBS) & set(EVERY_SUITE)
    assert set(RELEASE_JOBS) - set(PUBLISH_JOBS) == {"base-image"}


@needs_uvx
def test_pr_mode_never_lists_a_publishing_job_even_when_merging_releases(scratch, tmp_path,
                                                                         monkeypatch):
    base = scratch.git("rev-parse", "HEAD")
    head = scratch.commit("feat(player): ships", {"player/service.py": "VALUE = 10\n",
                                                  "central/app.py": "APP = 10\n"})
    output = tmp_path / "output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    assert scratch.plan().tag == "v0.9.0"                       # merging would release
    values = scratch.main("pr", "--base", base, "--head", head, output=output)
    jobs = json.loads(values["jobs"])
    assert not {"seal", "service-base", "images"} & set(jobs), jobs
    assert values["should_release"] == "false" and values["tag"] == "" and values["since"] == ""


@needs_uvx
def test_push_mode_lists_every_release_job_when_a_release_is_due(scratch, tmp_path, monkeypatch):
    scratch.commit("fix(player): ships", {"player/service.py": "VALUE = 11\n"})
    output = tmp_path / "output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    values = scratch.main("push", output=output)
    assert {"seal", "service-base", "images", "base-image"} <= set(json.loads(values["jobs"]))
    # `since` is what the seal's compare-and-swap requires to still be the highest published.
    assert (values["should_release"], values["tag"], values["version"], values["since"]) == (
        "true", "v0.8.1", "0.8.1", "v0.8.0")


@needs_uvx
def test_push_refuses_at_once_a_next_version_whose_tag_already_exists(scratch, tmp_path,
                                                                       monkeypatch, capsys):
    """A tag off main's history (here v0.8.1 on a side branch) is invisible to commitizen, which
    numbers from the last tag it can reach: the push would build for an hour and then collide
    at publish, on every push. The plan refuses before any build."""
    scratch.git("checkout", "-q", "-b", "side", "v0.8.0")
    side = scratch.commit("fix: elsewhere", {"central/app.py": "APP = 12\n"})
    scratch.git("tag", "v0.8.1")
    scratch.git("checkout", "-q", "main")
    scratch.commit("fix(player): ships", {"player/service.py": "VALUE = 12\n"})
    plan = scratch.plan()
    assert plan.tag == "v0.8.1"                                  # the collision is real
    with pytest.raises(PlanError, match=f"v0.8.1, but that tag already exists \\(at {side}\\)"):
        refuse_a_taken_tag(scratch.root, plan)
    output = tmp_path / "output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    assert release_plan.main(["--repo", str(scratch.root), "push"]) == 1
    assert "::error title=release plan::this push would release v0.8.1" in capsys.readouterr().out
    assert not output.exists()                                   # no job is started
    scratch.commit("feat(player): bumps past it", {"player/service.py": "VALUE = 13\n"})
    assert refuse_a_taken_tag(scratch.root, scratch.plan()).tag == "v0.9.0"


# --- only the build tables of pyproject.toml, and no pipeline.yml, are release inputs ----------

RUFF = "line-length = 100"


@needs_uvx
@pytest.mark.parametrize("edit", [
    lambda text: text.replace(RUFF, "line-length = 101"),
    lambda text: text.replace("[tool.ruff]", "# a comment\n[tool.ruff]  # and another"),
    lambda text: text.replace('addopts = "-ra"', 'addopts = "-ra -q"'),
], ids=["ruff-setting", "comments", "pytest-setting"])
def test_a_tooling_or_comment_edit_to_pyproject_releases_nothing(scratch, edit):
    text = (scratch.root / "pyproject.toml").read_text()
    assert RUFF in text
    scratch.commit("style: tooling only", {"pyproject.toml": edit(text)})
    plan = scratch.plan()
    assert not plan.should_release and plan.packages == ()
    assert changed_paths(scratch.root, plan.since, plan.revision) == []


ON_THE_LOCK = tuple(package.name for package in PACKAGES if package.claims("uv.lock"))


@needs_uvx
@pytest.mark.parametrize("files", [
    lambda text: {"pyproject.toml": text.replace('"httpx==0.28.1"', '"httpx==0.28.2"')},
    lambda text: {"uv.lock": "version = 2\n"},
    lambda text: {"pyproject.toml": text + "\n[tool.uv]\ncompile-bytecode = true\n"},
], ids=["project-dependency", "lock", "tool-uv"])
def test_a_dependency_change_releases_every_package_on_the_lock(scratch, files):
    text = (scratch.root / "pyproject.toml").read_text()
    assert '"httpx==0.28.1"' in text
    scratch.commit("chore(deps): bump", files(text))
    plan = scratch.plan()
    assert plan.packages == ON_THE_LOCK
    assert (plan.tag, plan.source) == ("v0.8.1", "automated: shipped packages changed and no "
                                                 "commit bumps")


def test_the_lock_is_read_by_every_package_but_the_release_packaging():
    assert set(ON_THE_LOCK) == {package.name for package in PACKAGES} - {"release-assets"}
    assert all(package.claims("pyproject.toml") for package in PACKAGES
               if package.name in ON_THE_LOCK)


@needs_uvx
def test_a_pipeline_edit_releases_nothing(scratch):
    scratch.commit("ci: build differently", {".github/workflows/pipeline.yml": "on: {}\n"})
    assert not scratch.plan().should_release


def test_pyproject_counts_only_through_its_build_tables():
    text = (REPO / "pyproject.toml").read_text()
    digest = pyproject_digest(text)
    assert digest and pyproject_digest(None) is None
    for same in (text.replace(RUFF, "line-length = 120"),
                 text.replace("[tool.pytest.ini_options]", "# tests\n[tool.pytest.ini_options]"),
                 text.replace("major_version_zero = true", "major_version_zero = false"),
                 text.replace('name = "Kernel is vocabulary only"', 'name = "Kernel"'),
                 text.replace('"pytest==8.3.5"', '"pytest==8.3.6"')):
        assert same != text and pyproject_digest(same) == digest
    for different in (text.replace('"fastapi==0.115.12"', '"fastapi==0.115.13"'),
                      text.replace('version = "0.1.0"', 'version = "0.1.1"'),
                      text.replace('requires-python = ">=3.12,<3.14"',
                                   'requires-python = ">=3.12"'),
                      text.replace('"hatchling==1.27.0"', '"hatchling==1.28.0"'),
                      text.replace('packages = ["central", "contracts", "media", "player", "rules", '
                                   '"uplink"]', 'packages = ["central"]'),
                      text + "\n[tool.uv]\npackage = false\n"):
        assert different != text and pyproject_digest(different) != digest
    with pytest.raises(PlanError, match="not valid TOML"):
        pyproject_digest("[project\n")


def test_new_words_in_the_setup_file_alone_are_no_release():
    path = "central/frame_setup/setup.json"
    assert claimed_by(path), "the next release ships it"
    assert DIGESTED[path]("one") == DIGESTED[path]("other") != DIGESTED[path](None)


def test_how_a_release_is_written_is_unshipped_and_what_it_contains_is_release_assets():
    """pipeline.yml and the seal (how a release is written) cut no version; the declaration of
    what a release contains and the packager that writes it do."""
    for path in (".github/workflows/pipeline.yml", "scripts/release_seal.py",
                 "scripts/release_plan.py"):
        assert claimed_by(path) == () and any(matches(pattern, path) for pattern in NOT_SHIPPED)
    assert _package("release-assets").paths == ("scripts/package_release_artifacts.py",
                                                "contracts/release.py",
                                                "contracts/node_release.py",
                                                "scripts/node_release_artifacts.py",
                                                "scripts/galleria_zip.py",
                                                "custom_components/**", "hacs.json")
    assert "release-assets" in claimed_by("contracts/release.py")
    # Galleria ships as the release's galleria.zip: a change to it, or to how HACS installs it,
    # releases.
    for path in ("custom_components/galleria/manifest.json", "hacs.json"):
        assert claimed_by(path) == ("release-assets",)


# --- the gate ----------------------------------------------------------------------------------

def _needs(jobs, **results):
    needs = {"plan": {"result": results.pop("plan", "success"),
                      "outputs": {"jobs": json.dumps(jobs)}}}
    needs.update({job: {"result": result, "outputs": {}} for job, result in results.items()})
    return needs


def test_the_gate_passes_when_every_listed_job_succeeded_and_the_rest_skipped():
    assert gate(_needs(["checks", "e2e"], checks="success", e2e="success", tested="success",
                       **{"base-image": "skipped", "node-pid1": "skipped",
                          "seal": "skipped"})) == []


@pytest.mark.parametrize("result", ["skipped", "failure", "cancelled"])
def test_the_gate_fails_when_a_listed_job_did_not_succeed(result):
    assert gate(_needs(["checks", "base-image"], checks="success", tested="success",
                       **{"base-image": result})) == [f"base-image: {result}, but this run "
                                                      "requires it"]


@pytest.mark.parametrize("result", ["failure", "cancelled"])
def test_the_gate_fails_when_an_unlisted_job_failed_or_was_cancelled(result):
    assert gate(_needs(["checks"], checks="success", tested="success", seal=result)) == [
        f"seal: {result}"]


def test_the_gate_fails_when_the_plan_or_the_barrier_failed():
    assert gate(_needs([], plan="failure", tested="failure", checks="skipped")) == [
        "plan: failure", "checks: skipped, but this run requires it",
        "tested: failure, but this run requires it"]
    assert gate(_needs(["checks"], checks="success", tested="skipped")) == [
        "tested: skipped, but this run requires it"]


@pytest.mark.parametrize("outputs", [{}, {"jobs": ""}, {"jobs": "[]"}, {"jobs": "checks"},
                                     {"jobs": '{"checks": 1}'}, {"jobs": "[1]"}])
def test_the_gate_fails_when_the_plan_succeeded_without_a_jobs_list(outputs):
    """Else a plan that wrote nothing would require only `tested`, and a run that ran no test
    at all could pass."""
    needs = {"plan": {"result": "success", "outputs": outputs},
             **{job: {"result": "success"} for job in ALWAYS_JOBS}}
    problems = gate(needs)
    assert len(problems) == 1 and problems[0].startswith("plan: succeeded but its `jobs` output")


def test_the_gate_always_requires_the_suites_that_always_run():
    assert {"checks", "e2e", "tested"} == set(ALWAYS_JOBS)
    assert gate(_needs(["base-image"], tested="success", checks="skipped", e2e="success",
                       **{"base-image": "success"})) == [
        "checks: skipped, but this run requires it"]


def _reusing(jobs, reused, **results):
    needs = _needs(jobs, **results)
    needs["plan"]["outputs"]["reused"] = json.dumps(reused)
    return needs


def test_the_gate_accepts_an_always_run_suite_the_plan_reused():
    assert gate(_reusing([], ["checks", "e2e"], checks="skipped", e2e="skipped",
                         tested="success")) == []
    assert gate(_reusing(["base-image", "seal"], ["checks", "e2e", "node-pid1"],
                         checks="skipped", e2e="skipped", tested="success",
                         **{"base-image": "success", "seal": "success"})) == []
    # Only what was reused is excused, and a failed or cancelled job still fails the run.
    assert gate(_reusing([], ["checks"], checks="skipped", e2e="skipped", tested="success")) == [
        "e2e: skipped, but this run requires it"]
    assert gate(_reusing([], ["checks", "e2e"], checks="cancelled", e2e="skipped",
                         tested="success")) == ["checks: cancelled"]


@pytest.mark.parametrize("reused", [["seal"], ["checks", "tested"], ["e2e"], "checks"])
def test_the_gate_fails_when_the_plan_reused_what_is_not_a_suite_or_what_it_lists(reused):
    needs = _needs(["e2e"], checks="skipped", e2e="success", tested="success")
    needs["plan"]["outputs"]["reused"] = json.dumps(reused)
    problems = gate(needs)
    assert len(problems) >= 1 and problems[0].startswith("plan: ")


def test_the_gate_command_reads_needs(monkeypatch, capsys):
    monkeypatch.setenv("NEEDS", json.dumps(_needs(["checks"], checks="failure")))
    assert release_plan.main(["gate"]) == 1
    assert "::error title=gate::checks: failure, but this run requires it" in \
        capsys.readouterr().out


# --- a push reuses its pull request's pass -----------------------------------------------------

RUN_URL = "https://github.com/o/r/actions/runs/7"
PASSED_JOBS = (("plan", "success"), ("checks / unit (1)", "success"),
               ("checks / service-base / prepare", "success"), ("e2e / photo-sources", "success"),
               ("node-pid1 / components", "skipped"), ("node-pid1 / scenario (join)", "success"),
               ("base-image", "skipped"), ("tested", "success"), ("seal", "skipped"))


class History:
    """A RunHistory answering from fields: a merged pull request (head commit, same repository),
    the head's newest run and its jobs."""

    def __init__(self, scratch: Scratch, head: str, *, same_repository=True,
                 run=release_plan.PipelineRun(7, RUN_URL, "success"), jobs=PASSED_JOBS,
                 merged=True):
        self.head, self.same_repository = head, same_repository
        self.run, self.job_list, self.merged = run, jobs, merged

    def merged_pull(self, revision):
        return release_plan.MergedPull(42, self.head, self.same_repository) if self.merged \
            else None

    def latest_pull_request_run(self, head):
        assert head == self.head
        return self.run

    def jobs(self, run_id):
        assert run_id == self.run.id
        return self.job_list


@pytest.fixture
def merged(scratch):
    """A pull request branched from main's tip, merged with a merge commit: (before, head, merge)."""
    before = scratch.git("rev-parse", "HEAD")
    scratch.git("checkout", "-q", "-b", "topic")
    head = scratch.commit("fix(player): ships", {"player/service.py": "VALUE = 20\n"})
    scratch.git("checkout", "-q", "main")
    scratch.git("-c", "commit.gpgsign=false", "merge", "-q", "--no-ff", "-m", "Merge topic", head)
    return before, head, scratch.git("rev-parse", "HEAD")


def test_passed_suites_needs_a_success_and_no_failure_per_suite():
    assert passed_suites(PASSED_JOBS) == ("checks", "e2e", "node-pid1")
    assert passed_suites((("checks / unit (1)", "success"), ("checks / unit (2)", "failure"),
                          ("e2e / photo-sources", "cancelled"), ("node-pid1", "skipped"),
                          ("e2e / x", "success"))) == ()
    assert passed_suites((("seal", "success"), ("tested", "success"))) == ()


def test_a_merge_of_a_head_with_its_tree_reuses_the_suites_its_run_passed(scratch, merged):
    before, head, merge = merged
    assert scratch.git("rev-parse", f"{head}^{{tree}}") == scratch.git("rev-parse",
                                                                       f"{merge}^{{tree}}")
    passed = passed_run(scratch.root, History(scratch, head), merge, before)
    assert passed == release_plan.PassedRun(RUN_URL, ("checks", "e2e", "node-pid1"))


@pytest.mark.parametrize(("change", "reason"), [
    ({"merged": False}, "is not a pull request's merge into main"),
    ({"same_repository": False}, "comes from a fork"),
    ({"head": "f" * 40}, "is not in this checkout (a rebase merge whose branch is already deleted)"),
    ({"run": None}, "has no pipeline.yml run"),
    ({"run": release_plan.PipelineRun(7, RUN_URL, "failure")}, "concluded failure"),
    ({"run": release_plan.PipelineRun(7, RUN_URL, None)}, "concluded nothing yet"),
    ({"jobs": (("checks / unit (1)", "failure"), ("e2e / x", "cancelled"))}, "passed no suite"),
])
def test_any_doubt_reuses_nothing(scratch, merged, change, reason):
    before, head, merge = merged
    history = History(scratch, change.pop("head", head), **change)
    with pytest.raises(NoReuse, match=re.escape(reason)):
        passed_run(scratch.root, history, merge, before)


def _merge(scratch: Scratch, branch: str) -> str:
    scratch.git("checkout", "-q", "main")
    scratch.git("merge", "-q", "--no-ff", "-m", f"Merge {branch}", branch)
    return scratch.git("rev-parse", "HEAD")


def test_main_moving_first_gives_the_merge_another_tree(scratch):
    before = scratch.git("rev-parse", "HEAD")
    scratch.git("checkout", "-q", "-b", "topic")
    head = scratch.commit("fix(player): ships", {"player/service.py": "VALUE = 21\n"})
    scratch.git("checkout", "-q", "main")
    before = scratch.commit("docs: first", {"docs/guide.md": "# Moved\n"})
    merge = _merge(scratch, "topic")
    with pytest.raises(NoReuse, match="has another tree: main moved before the merge"):
        passed_run(scratch.root, History(scratch, head), merge, before)


def test_a_branch_continued_after_its_first_merge_reuses(scratch):
    """PR 107's shape: the branch of a merged pull request goes on from its own head, so main's
    merge commit is not in its history but adds nothing the head lacks."""
    scratch.git("checkout", "-q", "-b", "topic")
    scratch.commit("fix(player): first", {"player/service.py": "VALUE = 22\n"})
    before = _merge(scratch, "topic")
    scratch.git("checkout", "-q", "topic")
    head = scratch.commit("fix(player): second", {"player/service.py": "VALUE = 23\n"})
    merge = _merge(scratch, "topic")
    assert passed_run(scratch.root, History(scratch, head), merge, before).url == RUN_URL


def test_a_base_whose_merge_is_the_head_reuses_without_shared_history(scratch):
    """main's change reached the head as an equal edit, not through history: git's merge of the
    head into main's commit, the tree that run checked out, is the head's tree, so it reuses."""
    scratch.git("checkout", "-q", "-b", "topic")
    scratch.git("checkout", "-q", "main")
    before = scratch.commit("docs: on main", {"docs/guide.md": "# Same\n"})
    scratch.git("checkout", "-q", "topic")
    head = scratch.commit("docs: same edit", {"docs/guide.md": "# Same\n",
                                              "player/service.py": "VALUE = 24\n"})
    merge = _merge(scratch, "topic")
    assert passed_run(scratch.root, History(scratch, head), merge, before).url == RUN_URL


def test_a_base_whose_merge_differs_from_the_head_is_refused(scratch):
    scratch.git("checkout", "-q", "-b", "topic")
    scratch.git("checkout", "-q", "main")
    before = scratch.commit("docs: on main", {"docs/guide.md": "# Main\n"})
    scratch.git("checkout", "-q", "topic")
    head = scratch.commit("fix(player): ships", {"player/service.py": "VALUE = 25\n"})
    with pytest.raises(NoReuse, match=f"based on {before[:12]} would have merged in changes"):
        release_plan.tested_tree(scratch.root, head, before)


def test_a_criss_cross_base_is_judged_by_its_real_merge(scratch):
    """Two merge bases: git merges through a virtual base, so a base whose tree equals the one
    merge base `git merge-base` picks can still merge to another tree. The reviewer's history:
    main reverts b after the topic merged it in, so a run based on Mm tested b=0, not the head's
    b=1, and the walk refuses at Mm itself."""
    scratch.commit("chore: b", {"b.txt": "0\n"})
    scratch.git("checkout", "-q", "-b", "topic")
    t1 = scratch.commit("chore: a", {"a.txt": "1\n"})
    scratch.git("checkout", "-q", "main")
    m1 = scratch.commit("chore: b on", {"b.txt": "1\n"})
    scratch.commit("chore: b off", {"b.txt": "0\n"})
    mm = _merge(scratch, "topic")
    scratch.git("checkout", "-q", "topic")
    scratch.git("merge", "-q", "--no-ff", "-m", "Merge b on", m1)
    head = scratch.commit("chore: c", {"c.txt": "1\n"})
    assert len(scratch.git("merge-base", "--all", mm, head).split()) == 2
    assert scratch.git("rev-parse", f"{mm}^{{tree}}") == scratch.git("rev-parse", f"{t1}^{{tree}}")
    with pytest.raises(NoReuse, match=f"based on {mm[:12]} would have merged in changes"):
        release_plan.tested_tree(scratch.root, head, mm)


def test_a_rebase_merge_whose_head_is_still_fetched_reuses(scratch):
    """A rebase merge lands copies of the head's commits; while the branch exists the head is in
    the checkout, and with the same tree and main not moved the run tested this tree."""
    before = scratch.git("rev-parse", "HEAD")
    scratch.git("checkout", "-q", "-b", "topic")
    head = scratch.commit("fix(player): ships", {"player/service.py": "VALUE = 26\n"})
    scratch.git("checkout", "-q", "main")
    scratch.git("cherry-pick", "-x", head)
    rebased = scratch.git("rev-parse", "HEAD")
    assert rebased != head
    assert passed_run(scratch.root, History(scratch, head), rebased, before).url == RUN_URL


def test_a_before_off_the_pushed_history_reuses_nothing(scratch, merged):
    _, head, merge = merged
    scratch.git("checkout", "-q", "-b", "elsewhere")
    stray = scratch.commit("chore: stray")
    with pytest.raises(NoReuse, match="is not an ancestor of"):
        passed_run(scratch.root, History(scratch, head), merge, stray)


@pytest.mark.parametrize("before", ["", "0" * 40, "main"])
def test_a_push_without_an_earlier_commit_reuses_nothing(scratch, merged, before):
    _, head, merge = merged
    with pytest.raises(NoReuse, match="names no earlier commit"):
        passed_run(scratch.root, History(scratch, head), merge, before)


def test_a_release_run_lists_what_was_not_reused_and_every_release_job():
    plan = Plan("0" * 40, "v0.8.0", ("node-debs",), ("base-image", "checks", "e2e", "node-pid1"),
                version="0.8.1", increment="PATCH", source="commitizen")
    passed = release_plan.PassedRun(RUN_URL, ("base-image", "checks", "e2e"))
    run = ReleaseRun(plan, passed)
    # base-image is the release's build: it runs whatever the pull request's run proved.
    assert run.jobs == ("base-image", "images", "node-pid1", "seal", "service-base")
    assert run.reused == ("checks", "e2e")
    assert json.loads(release_plan.outputs(run)["reused"]) == ["checks", "e2e"]
    assert f"Reused from {RUN_URL}: checks, e2e" in release_plan.summary(run)
    quiet = ReleaseRun(Plan("0" * 40, "v0.8.0", (), ("checks", "e2e")), passed)
    assert (quiet.jobs, quiet.reused) == ((), ("checks", "e2e"))
    assert gate(_reusing(list(quiet.jobs), list(quiet.reused), checks="skipped", e2e="skipped",
                         tested="success")) == []
    assert PullRequestRun(plan).reused == () and ReleaseRun(plan).reused == ()


@needs_uvx
def test_push_with_before_outputs_what_it_reused(scratch, merged, tmp_path, monkeypatch):
    before, head, _ = merged
    output = tmp_path / "output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    assert release_plan.main(["--repo", str(scratch.root), "push", "--before", before],
                             history=lambda: History(scratch, head)) == 0
    values = dict(line.split("=", 1) for line in output.read_text().splitlines())
    assert json.loads(values["reused"]) == ["checks", "e2e", "node-pid1"]
    assert "checks" not in json.loads(values["jobs"]) and values["should_release"] == "true"


@needs_uvx
def test_push_runs_every_suite_when_github_cannot_answer(scratch, merged, tmp_path, monkeypatch,
                                                         capsys):
    before, _, _ = merged
    output = tmp_path / "output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))

    def unavailable():
        raise release_plan.ReuseUnavailable("HTTP 502")
    assert release_plan.main(["--repo", str(scratch.root), "push", "--before", before],
                             history=unavailable) == 0
    values = dict(line.split("=", 1) for line in output.read_text().splitlines())
    assert json.loads(values["reused"]) == []
    assert {"checks", "e2e"} <= set(json.loads(values["jobs"]))
    assert "::notice title=Reuse::no reuse, this push runs its own suites: HTTP 502" in \
        capsys.readouterr().out


@needs_uvx
def test_a_merge_whose_newest_run_passed_after_cancelled_ones_reuses_it(scratch, merged,
                                                                         tmp_path, monkeypatch,
                                                                         capsys):
    """PR 112's history, as GitHub answered it: main had not moved, two runs of the branch were
    cancelled by newer pushes and the newest passed, and the commit's pull request index was
    empty. The merge reuses the passing run and says so."""
    before, head, merge = merged
    output = tmp_path / "output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    runs = f"/actions/workflows/pipeline.yml/runs?event=pull_request&head_sha={head}&per_page=100"

    def run(id_, created, conclusion):
        return {"id": id_, "html_url": f"https://github.com/o/r/actions/runs/{id_}",
                "head_sha": head, "event": "pull_request", "created_at": created,
                "status": "completed", "conclusion": conclusion,
                "head_repository": {"full_name": "o/r"}}
    answers = {
        f"/commits/{merge}/pulls": [],
        PULLS: [{"number": 112, "merged_at": "2026-10-17T23:12:58Z", "merge_commit_sha": merge,
                 "base": {"ref": "main"}, "head": {"sha": head, "repo": {"full_name": "o/r"}}}],
        runs: {"workflow_runs": [run(3, "2026-10-17T22:00:00Z", "success"),
                                 run(2, "2026-10-17T21:00:00Z", "cancelled"),
                                 run(1, "2026-10-17T20:00:00Z", "cancelled")]},
        "/actions/runs/3/jobs?filter=latest&per_page=100&page=1": {
            "total_count": len(PASSED_JOBS),
            "jobs": [{"name": name, "conclusion": result} for name, result in PASSED_JOBS]},
    }
    assert release_plan.main(["--repo", str(scratch.root), "push", "--before", before],
                             history=lambda: _github(answers)) == 0
    values = dict(line.split("=", 1) for line in output.read_text().splitlines())
    assert json.loads(values["reused"]) == ["checks", "e2e", "node-pid1"]
    assert ("::notice title=Reuse::reused from https://github.com/o/r/actions/runs/3: checks, "
            "e2e, node-pid1") in capsys.readouterr().out


@needs_uvx
def test_a_push_without_before_says_why_it_reuses_nothing(scratch, merged, capsys):
    assert release_plan.main(["--repo", str(scratch.root), "push"]) == 0
    assert "::notice title=Reuse::no reuse, this push runs its own suites: the push names no " \
        "earlier commit of the branch" in capsys.readouterr().out


def _github(answers):
    """A GitHubRunHistory whose GET answers from `answers` (path -> JSON; absent is a 404)."""
    return release_plan.GitHubRunHistory(answers.get, "o/r")


HEAD = "a" * 40
MERGE = "b" * 40


def _pull(number, *, merged=True, repo="o/r", base="main", merge=MERGE):
    return {"number": number, "merged_at": "2026-10-17T00:00:00Z" if merged else None,
            "merge_commit_sha": merge, "base": {"ref": base},
            "head": {"sha": HEAD, "repo": {"full_name": repo} if repo else None}}


PULLS = "/pulls?state=closed&base=main&sort=updated&direction=desc&per_page=100"


def test_the_github_history_finds_the_pull_request_merged_into_main():
    """Read from main's closed pull requests by their merge commit, never from GitHub's
    commit-to-pull-request index: for PR 112's merge (12106f17) that index answered an empty
    list, so the merge ran every suite."""
    pulls = PULLS
    assert _github({pulls: [_pull(1, merged=False), _pull(2, base="dev"), _pull(3, merge=HEAD),
                            _pull(4)]}).merged_pull(MERGE) == release_plan.MergedPull(4, HEAD,
                                                                                      True)
    assert _github({pulls: [_pull(5, repo="fork/r")]}).merged_pull(MERGE).same_repository is False
    assert _github({pulls: [_pull(6, repo=None)]}).merged_pull(MERGE).same_repository is False
    assert _github({pulls: []}).merged_pull(MERGE) is None


def test_the_github_history_reads_the_newest_run_of_this_repository_and_its_jobs():
    runs = f"/actions/workflows/pipeline.yml/runs?event=pull_request&head_sha={HEAD}&per_page=100"

    def run(id_, created, conclusion, repo="o/r", status="completed"):
        return {"id": id_, "html_url": f"u{id_}", "head_sha": HEAD, "event": "pull_request",
                "created_at": created, "status": status, "conclusion": conclusion,
                "head_repository": {"full_name": repo}}
    history = _github({runs: {"workflow_runs": [
        run(1, "2026-10-17T01:00:00Z", "success"), run(2, "2026-10-17T02:00:00Z", "failure"),
        run(3, "2026-10-17T03:00:00Z", "success", repo="fork/r")]}})
    assert history.latest_pull_request_run(HEAD) == release_plan.PipelineRun(2, "u2", "failure")
    running = _github({runs: {"workflow_runs": [run(4, "x", None, status="in_progress")]}})
    assert running.latest_pull_request_run(HEAD).conclusion is None
    assert _github({runs: {"workflow_runs": []}}).latest_pull_request_run(HEAD) is None
    page = "/actions/runs/9/jobs?filter=latest&per_page=100&page="
    first = [{"name": f"checks / leg {n}", "conclusion": "success"} for n in range(100)]
    jobs = _github({page + "1": {"total_count": 101, "jobs": first},
                    page + "2": {"total_count": 101, "jobs": [{"name": "e2e / x",
                                                               "conclusion": "success"}]}}).jobs(9)
    assert len(jobs) == 101 and jobs[-1] == ("e2e / x", "success")


@pytest.mark.parametrize("call", [
    lambda history: history.merged_pull(MERGE),
    lambda history: history.latest_pull_request_run(HEAD),
    lambda history: history.jobs(9),
])
def test_the_github_history_never_reads_a_404_or_a_malformed_answer_as_an_answer(call):
    with pytest.raises(release_plan.ReuseUnavailable):
        call(_github({}))
    with pytest.raises(release_plan.ReuseUnavailable):
        call(release_plan.GitHubRunHistory(lambda path: {"unexpected": True}, "o/r"))


# --- the package manifest against the real tree ------------------------------------------------

def _tracked() -> list[str]:
    """Every file the next commit would hold: tracked or new, not ignored, not deleted."""
    listed = subprocess.run(["git", "-C", str(REPO), "ls-files", "-z", "--cached", "--others",
                             "--exclude-standard"], check=True, capture_output=True,
                            text=True).stdout.strip("\0").split("\0")
    return sorted({path for path in listed if (REPO / path).is_file()})


def _not_shipped(path: str) -> bool:
    return any(matches(pattern, path) for pattern in NOT_SHIPPED)


def test_patterns_anchor_at_the_root_and_star_stays_in_one_directory():
    assert matches("appliance/*.py", "appliance/provision.py")
    assert not matches("appliance/*.py", "appliance/sub/provision.py")
    assert not matches("appliance/*.py", "x/appliance/provision.py")
    assert matches("central/**", "central/console/src/App.tsx")
    assert not matches("central/**", "centralx/app.py")
    assert matches("*.md", "README.md") and not matches("*.md", "docs/README.md")


def test_every_tracked_file_ships_in_a_package_or_is_declared_unshipped():
    """A new top-level directory or script fails here until someone decides whether it ships:
    an unclassified path can never silently change nothing."""
    unclassified = [path for path in _tracked() if not claimed_by(path) and not _not_shipped(path)]
    assert unclassified == [], "classify in scripts/release_plan.py (PACKAGES or NOT_SHIPPED)"


def test_first_party_code_and_every_dockerfile_ship_in_a_package():
    """Test fixtures aside (tests/native/Dockerfile is a local integration fixture)."""
    sources = ("central/", "player/", "uplink/", "contracts/", "appliance/", "media/")
    unclaimed = [path for path in _tracked()
                 if (path.startswith(sources) or Path(path).name.startswith("Dockerfile"))
                 and not path.startswith("tests/") and not claimed_by(path)]
    assert unclaimed == []


def test_no_path_is_both_shipped_and_declared_unshipped():
    assert [path for path in _tracked() if claimed_by(path) and _not_shipped(path)] == []


def test_every_file_stage_1_reaches_is_claimed_by_the_node_debs_and_the_base_bundle():
    """Stage 1 ships in photo-wall-netboot-init and the packages on its path (node-debs), and the
    base bundle's initrd carries it."""
    files = stage1_files(REPO)
    assert "appliance/netboot_init.py" in files
    for name in ("node-debs", "base-bundle"):
        assert [path for path in files if not _package(name).claims(path)] == [], name


def test_every_tree_file_a_debian_install_file_names_is_claimed_by_the_node_debs():
    """dh_install falls back to the source tree for a path debian/tmp lacks: each such file
    ships in a binary package of the one source package, so a change to it releases node-debs."""
    tracked = _tracked()
    sources = [line.split()[0] for install in sorted((REPO / "debian").glob("*.install"))
               for line in install.read_text().splitlines() if line.strip()]
    files = [path for source in sources for path in tracked
             if matches(source, path) or matches(f"{source}/**", path)]
    assert files
    assert [path for path in files if not _package("node-debs").claims(path)] == []


def test_every_first_party_file_the_import_check_imports_is_claimed_by_the_node_debs():
    """debian/rules runs scripts/import_check.py inside the build: it and what it imports decide
    whether the packages build."""
    files = _with_imports({"scripts/import_check.py"})
    assert {"scripts/import_check.py", "scripts/module_closure.py"} <= files
    assert [path for path in files if not _package("node-debs").claims(path)] == []


def _covered(source: str, tracked: list[str]) -> list[str]:
    """The tracked files a COPY/ADD source (a manifest path) brings into an image."""
    return [path for path in tracked if path == source or matches(f"{source}/**", path)
            or matches(source, path)]


def _image_conflicts(dockerfile_text: str, target: str, package) -> list[str]:
    """Each tracked file `target` copies that `package` does not claim or that is unshipped."""
    stages, tracked = dockerfile_stages(dockerfile_text), _tracked()
    seen, todo = set(), [target]
    while todo:
        if (name := todo.pop()) not in seen:
            seen.add(name)
            todo += stages[name].after
    problems = []
    for source in sorted({path for name in seen for path in stages[name].reads}):
        files = _covered(source, tracked)
        problems += [f"{target}: {source} copies nothing tracked"] if not files else []
        problems += [f"{target}: {path} ({'unshipped' if _not_shipped(path) else 'unclaimed'})"
                     for path in files if _not_shipped(path) or not package.claims(path)]
    return problems


def test_every_file_a_service_image_copies_is_claimed_by_it_and_ships():
    """COPY/ADD sources through the target's whole stage closure (stage copies followed, not
    read); the media-test stage, which copies tests/, ships in no image."""
    images = [package for package in PACKAGES if package.target]
    assert {package.target for package in images} == {"central", "media-worker"}
    text = (REPO / DOCKERFILE).read_text()
    for package in images:
        assert _image_conflicts(text, package.target, package) == [], package.name


def test_a_new_copy_of_an_unshipped_file_into_an_image_fails_the_manifest():
    """The probe that once left every test green: the source stage copies a NOT_SHIPPED file.
    The image now claims it by construction, which the manifest tests refuse."""
    text = (REPO / DOCKERFILE).read_text().replace(
        "COPY --link player /app/player\n",
        "COPY --link player /app/player\nCOPY scripts/configure.py /app/\n")
    central = release_plan.Package("central-image", "", image_inputs("central", text), "central")
    assert central.claims("scripts/configure.py")
    assert _image_conflicts(text, "central", central) == [
        "central: scripts/configure.py (unshipped)"]


def test_every_other_dockerfile_copies_only_what_its_package_ships():
    """Dockerfiles beyond the images' (test fixtures aside): whatever tracked file any stage
    copies ships in every package that claims the Dockerfile."""
    tracked = _tracked()
    for dockerfile in tracked:
        if not Path(dockerfile).name.startswith("Dockerfile") or dockerfile == DOCKERFILE \
                or dockerfile.startswith("tests/"):
            continue
        owners = [package for package in PACKAGES if package.claims(dockerfile)]
        assert owners, dockerfile
        stages = dockerfile_stages((REPO / dockerfile).read_text())
        for source in {path for stage in stages.values() for path in stage.reads}:
            for path in _covered(source, tracked):
                assert not _not_shipped(path), (dockerfile, path)
                assert all(package.claims(path) for package in owners), (dockerfile, path)


def test_the_image_inputs_follow_the_target_stage_closure():
    central, worker = image_inputs("central"), image_inputs("media-worker")
    for inputs in (central, worker):
        assert {"Dockerfile", ".dockerignore", "pyproject.toml", "uv.lock", "central/**",
                "central/console/package.json", "contracts/**", "media/**",
                "player/**"} <= set(inputs)
        assert not any(matches(pattern, "tests/test_prepare.py") for pattern in inputs)
    assert "docker-entrypoint.sh" in worker and "docker-entrypoint.sh" not in central


DOCKERFILE_FORMS = """\
# syntax=docker/dockerfile:1
ARG BASE=builder
FROM --platform=linux/amd64 python AS builder
COPY --chmod=0755 tool.sh /tool
FROM node AS unrelated
COPY tests ./tests
FROM ${BASE} AS mid
RUN --mount=type=bind,source=vendor,target=/v --mount=type=cache,target=/c true
FROM scratch AS Other
COPY ["with space/file", "/x"]
FROM mid AS final
COPY --from=other /x /x
COPY --from=ghcr.io/x/y:1 /bin /bin
ADD https://example.invalid/a.tgz /a
COPY ./app/ \\
     conf.toml /app/
"""


def test_the_dockerfile_reader_follows_every_form_the_manifest_depends_on():
    inputs = image_inputs("final", DOCKERFILE_FORMS)
    for path in ("tool.sh", "vendor/lib.py", "with space/file", "app/main.py", "conf.toml"):
        assert any(matches(pattern, path) for pattern in inputs), path
    assert not any(matches(pattern, "tests/x.py") for pattern in inputs)
    assert not any("example.invalid" in pattern or "ghcr.io" in pattern for pattern in inputs)
    assert image_inputs("final", "FROM python AS final\nCOPY . /app\n")[-1] == "**"


@pytest.mark.parametrize("text", [
    "FROM python AS final\nCOPY $SRC /app\n",
    "FROM python AS final\nCOPY src?.py /app\n",
    "FROM python AS final\nRUN <<EOF\nCOPY x /y\nEOF\n",
    "# escape=`\nFROM python AS final\n",
    "FROM python AS final\nCOPY lonely\n",
    "FROM python AS final\nCOPY a \\\n",
    "FROM python AS other\n",
], ids=["variable", "glob-class", "heredoc", "escape", "no-destination", "open-continuation",
        "no-target"])
def test_the_dockerfile_reader_refuses_what_it_cannot_follow(text):
    with pytest.raises(DockerfileError):
        image_inputs("final", text)


def _scripts_named(text: str) -> set[str]:
    """The scripts a workflow's non-comment lines name."""
    text = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
    found = set()
    for name, suffix in re.findall(r"scripts[./]([A-Za-z_]+)(\.py|\.sh)?", text):
        path = f"scripts/{name}{suffix or '.py'}"
        if (REPO / path).is_file():
            found.add(path)
    return found


# The first-party top-level packages an import can reach: the repository's packages and the
# scripts namespace. A bare name that is a tests/ module is a test helper (tests/ is on the path).
FIRST_PARTY = (*first_party_packages(REPO), "scripts")


def _module_files(name: str) -> list[str]:
    """The repository files importing `name` runs: each package __init__ on its way and the
    module itself; none for an attribute (`from a import f`) or a module outside the repository."""
    parts, files = name.split("."), []
    for depth in range(1, len(parts) + 1):
        base = REPO.joinpath(*parts[:depth])
        for candidate in (base / "__init__.py", base.with_suffix(".py")):
            if candidate.is_file():
                files.append(candidate.relative_to(REPO).as_posix())
                break
    return files


def _imported(path: str, tree: ast.AST) -> list[str]:
    """The module names `path`'s code imports, at module level or in a function, relative
    imports resolved; for `from m import n`, both m and m.n (n may be a submodule)."""
    package = path[:-3].split("/")[:-1]
    names = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if node.level:
                module = ".".join([*package[:len(package) - node.level + 1], *filter(None, [module])])
            names += [module, *(f"{module}.{alias.name}" for alias in node.names)]
    return names


def _with_imports(scripts: set[str]) -> set[str]:
    """`scripts` (any repository .py or .sh files) and every first-party file they import,
    transitively: a module's package __init__s, and a bare-name tests/ helper; a shell script's
    sibling scripts are those it names."""
    seen, todo = set(), list(scripts)
    while todo:
        path = todo.pop()
        if path in seen:
            continue
        seen.add(path)
        text = (REPO / path).read_text()
        if path.endswith(".sh"):
            todo += [f"scripts/{name}" for name in re.findall(r"\b([a-z_]+\.py)\b", text)
                     if (REPO / "scripts" / name).is_file()]
            continue
        for name in _imported(path, ast.parse(text)):
            if name.partition(".")[0] in FIRST_PARTY:
                todo += _module_files(name)
            elif "." not in name and (REPO / "tests" / f"{name}.py").is_file():
                todo.append(f"tests/{name}.py")
    return seen


def _package(name: str):
    return next(package for package in PACKAGES if package.name == name)


def _job(workflow: str, job: str) -> str:
    text = (WORKFLOWS / workflow).read_text()
    return re.split(r"^  [\w-]+:\n", text.split(f"\n  {job}:\n", 1)[1], maxsplit=1,
                    flags=re.MULTILINE)[0]


def test_every_script_a_release_build_runs_is_claimed_by_what_it_builds():
    base = _with_imports(_scripts_named((WORKFLOWS / "base-image.yml").read_text()))
    assert "scripts/build_netboot_bundle.sh" in base and "scripts/eeprom_update.py" in base
    assert [path for path in base if not _package("base-bundle").claims(path)] == []
    # The seal and the plan it imports decide whether and how a release is written; they shape
    # no artefact byte. The packager does, and ships as release-assets.
    seal = {path for path in _with_imports(_scripts_named(_job("pipeline.yml", "seal")))
            if path.startswith("scripts/")}
    assert seal == {"scripts/release_seal.py", "scripts/package_release_artifacts.py",
                    "scripts/node_release_artifacts.py", "scripts/release_plan.py",
                    "scripts/galleria_zip.py"}
    assert _package("release-assets").claims("scripts/package_release_artifacts.py")
    assert _package("release-assets").claims("scripts/galleria_zip.py")
    service = _with_imports(_scripts_named((WORKFLOWS / "service-base.yml").read_text()))
    assert service and all(_package("media-worker-image").claims(path) for path in service)
    # The node components base-image.yml bakes and the seal ships are node-components.yml's:
    # the release roots (built, sealed and keyed there) and the writer, release-roots' inputs.
    components = _job("node-components.yml", "build")
    assert "debian-packaging/build-root.sh" in components
    assert ".venv/bin/python -m scripts.node_release_writer write" in components
    roots = _with_imports({"scripts/seal_root.py", "scripts/node_release_writer.py"})
    assert [path for path in roots if not _package("release-roots").claims(path)] == []
    # Stage 1's uplink on the device runtime runs in the debs job (decision 0014 §11), on the
    # tree photo-wall-netboot-init's hook copies (tests/debs/test_netboot_init.py).
    debs = _job("node-components.yml", "debs")
    assert "tests/debs/test_netboot_init.py" in debs
    assert "scripts/uplink_device_harness.py" in (REPO / "tests/debs/test_netboot_init.py").read_text()
    assert _package("node-debs").claims("scripts/uplink_device_harness.py")
    # Photo Wall's Weston, built in the weston job and installed and shipped by the debs job's
    # repo build, refused by its patch check while a plane mask can alias.
    weston = _job("node-components.yml", "weston")
    assert "debian-packaging/build-weston.sh" in weston and "--weston" in debs
    assert "scripts/weston_patch_check.py" in (REPO / "debian-packaging/build-weston.sh").read_text()
    assert _package("node-debs").claims("scripts/weston_patch_check.py")


def _harness(suite: Suite) -> list[str]:
    """A suite's harness: the Python tests and scripts its own paths name."""
    return [path for path in _tracked() if path.endswith(".py")
            and path.startswith(("tests/", "scripts/"))
            and any(matches(pattern, path) for pattern in suite.paths)]


@pytest.mark.parametrize("suite", [suite for suite in SUITES if _harness(suite)],
                         ids=lambda suite: suite.job)
def test_a_suite_is_due_for_every_file_its_harness_imports(suite):
    """A suite runs the first-party code its harness imports (central.app, a test helper, a
    builder), so a change to any file of that closure makes it due -- decided by due_suites, the
    rule itself. A harness that grows an import fails here until the suite's paths cover it."""
    closure = _with_imports(set(_harness(suite)))
    assert [path for path in sorted(closure)
            if suite.job not in due_suites(release_plan.changed_packages([path]), [path])] == []


def test_the_base_cache_and_content_check_carry_no_v1_lane():
    workflow = (WORKFLOWS / "base-image.yml").read_text()
    key = next(line for line in workflow.splitlines() if "key: squashfs-" in line)
    for path in ("appliance/rpi_image_gen/**", "debian-packaging/snapshot.list",
                 "scripts/device_root_checks.py"):
        assert path in key
    for word in ("bootstrapper", "player.service", "weston", "os-agent", "payload"):
        assert word not in key, word
    assert "--base-os; then" in workflow
    assert "forbid_substring 'squashfs-root/usr/lib/photo-wall-player/'" in workflow


# --- pipeline.yml wires the rule ---------------------------------------------------------------

def _pipeline_jobs() -> dict[str, str]:
    text = (WORKFLOWS / "pipeline.yml").read_text().split("\njobs:\n", 1)[1]
    names = re.findall(r"^  ([\w-]+):\n", text, flags=re.MULTILINE)
    return {name: _job("pipeline.yml", name) for name in names}


def _needs_of(body: str) -> list[str]:
    needs = re.search(r"^    needs: (.+)$", body, flags=re.MULTILINE)[1]
    return [name.strip() for name in needs.strip("[]").split(",")]


def test_every_conditional_job_is_one_the_plan_lists_and_reads_the_plan():
    jobs = _pipeline_jobs()
    plannable = {suite.job for suite in SUITES} | set(RELEASE_JOBS)
    assert set(jobs) == plannable | set(BUILD_JOBS) | {"plan", "tested", "gate"}
    for name in plannable:
        assert f"contains(fromJSON(needs.plan.outputs.jobs), '{name}')" in jobs[name], name


def test_a_build_runs_when_a_consumer_is_listed_and_every_consumer_needs_it():
    """A build job is never listed: it runs exactly when the plan lists one of its consumers,
    each of which needs it, so a failed build fails every listed consumer and the gate."""
    jobs = _pipeline_jobs()
    for build, consumers in BUILD_JOBS.items():
        assert build not in {suite.job for suite in SUITES} | set(RELEASE_JOBS)
        condition = _condition(jobs[build])
        assert set(re.findall(r"contains\(fromJSON\(needs\.plan\.outputs\.jobs\), '([\w-]+)'\)",
                              condition)) == set(consumers), build
        for consumer in consumers:
            assert build in _needs_of(jobs[consumer]), consumer


def test_the_barrier_needs_every_test_and_every_release_job_needs_the_barrier():
    jobs = _pipeline_jobs()
    assert set(_needs_of(jobs["tested"])) == {"plan"} | {suite.job for suite in SUITES}
    for name in ("service-base", "seal"):
        assert "tested" in _needs_of(jobs[name])
        assert "!cancelled() && needs.tested.result == 'success'" in jobs[name]
    assert "service-base" in _needs_of(jobs["images"])
    assert "!cancelled() && needs.service-base.result == 'success'" in jobs["images"]
    # The seal runs only after the images are pushed: it promotes their digests.
    assert "images" in _needs_of(jobs["seal"])
    assert "&& needs.images.result == 'success'" in _condition(jobs["seal"])


def test_the_gate_is_the_one_stable_check_over_every_job():
    jobs = _pipeline_jobs()
    assert "    name: gate\n" in jobs["gate"]
    assert "    if: always()\n" in jobs["gate"] and "    if: always()\n" in jobs["tested"]
    assert set(_needs_of(jobs["gate"])) == set(jobs) - {"gate"}
    for name in ("tested", "gate"):
        assert "run: python3 scripts/release_plan.py gate" in jobs[name]
        assert "NEEDS: ${{ toJSON(needs) }}" in jobs[name]


# The event guard every job that writes outside the run carries in its own `if:`, so that
# pipeline.yml on its own keeps a release off a pull request, whatever the plan lists.
RELEASE_EVENT = "(github.event_name == 'push' && github.ref == 'refs/heads/main')"


def _workflow_jobs(workflow: str) -> dict[str, str]:
    text = (WORKFLOWS / workflow).read_text().split("\njobs:\n", 1)[1]
    names = re.findall(r"^  ([\w-]+):\n", text, flags=re.MULTILINE)
    return {name: _job(workflow, name) for name in names}


def _permissions(block: str, indent: str) -> dict[str, str]:
    """The `permissions:` mapping at `indent` in `block` (a job body or a whole workflow)."""
    found = re.search(rf"^{indent}permissions:\n((?:{indent}  .+\n)+)", block, re.MULTILINE)
    return dict(re.findall(r"^\s+([\w-]+): (\w+)$", found[1], re.MULTILINE)) if found else {}


def _condition(body: str) -> str:
    """A job's `if:`, a folded (`>-`) block joined as GitHub joins it."""
    found = re.search(r"^    if: (.*)\n((?:      .*\n)*)", body, re.MULTILINE)
    if found is None:
        return ""
    head = "" if found[1] in (">-", ">") else found[1]
    return " ".join([head, *(line.strip() for line in found[2].splitlines())]).strip()


def _writes(permissions: dict[str, str]) -> set[str]:
    return {scope for scope, level in permissions.items() if level == "write"}


def test_every_job_that_can_publish_runs_only_on_a_push_to_main():
    """Every pipeline job holding a write scope, and every publishing job, requires the event in
    its own `if:`. The one exception is proven, not named: a test job may hold `packages: write`
    only to call a workflow whose every writing job is the service-base.yml media OS cache
    (same-repository pull requests publish that content-addressed dependency by design)."""
    pipeline = (WORKFLOWS / "pipeline.yml").read_text()
    assert _permissions(pipeline, "") == {"contents": "read"}
    jobs = _workflow_jobs("pipeline.yml")
    guarded = {name for name, body in jobs.items() if RELEASE_EVENT in _condition(body)}
    assert guarded == set(PUBLISH_JOBS)
    for name, body in jobs.items():
        writes = _writes(_permissions(body, "    "))
        if name in guarded or not writes:
            continue
        assert writes == {"packages"}, (name, writes)
        called = re.search(r"^    uses: \./\.github/workflows/([\w-]+\.yml)$", body,
                           flags=re.MULTILINE)
        assert called and called[1] != "service-base.yml", name
        assert not _writes(_permissions((WORKFLOWS / called[1]).read_text(), "")), called[1]
        for nested, nested_body in _workflow_jobs(called[1]).items():
            if _writes(_permissions(nested_body, "    ")):
                assert "    uses: ./.github/workflows/service-base.yml\n" in nested_body, (
                    called[1], nested)


def _code(text: str) -> str:
    """A workflow's lines that are not comments."""
    return "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))


# What makes a job a version writer: the plan's version (its tag, or the tag it follows), an
# image tag that is not `:sha-*`, or a GitHub CLI / API call.
VERSION_WRITES = ("needs.plan.outputs.tag", "needs.plan.outputs.since", "env.TAG", "$TAG",
                  "imagetools", "gh release", "gh api", "claim")
# The one read of the plan's tag outside the seal: the images job builds each image with it as
# PHOTO_WALL_RELEASE (an environment value inside the image, never a tag) and checks the image
# states it (central/version.py).
RELEASE_BUILD_ARG = "PHOTO_WALL_RELEASE=${{ needs.plan.outputs.tag }}"
RELEASE_CHECK_ENV = "PHOTO_WALL_RELEASE: ${{ needs.plan.outputs.tag }}"


def test_only_the_seal_writes_a_version():
    """The seal is the only job, in any workflow, with `contents: write`, and the only one that
    reads the plan's version: no other job can create a tag or a release, or push an image under
    a version tag. The images job pushes each image under `:sha-<revision>` alone."""
    jobs = _pipeline_jobs()
    for workflow in sorted(WORKFLOWS.glob("*.yml")):
        scopes = [_permissions(workflow.read_text(), "")] + [
            _permissions(body, "    ") for name, body in _workflow_jobs(workflow.name).items()
            if (workflow.name, name) != ("pipeline.yml", "seal")]
        assert all("contents" not in _writes(scope) for scope in scopes), workflow.name
    assert _writes(_permissions(jobs["seal"], "    ")) == {"contents", "packages"}
    for name, body in jobs.items():
        if name != "seal":
            code = _code(body).replace(RELEASE_BUILD_ARG, "").replace(RELEASE_CHECK_ENV, "")
            assert not [word for word in VERSION_WRITES if word in code], name
    images = _code(jobs["images"])
    assert images.count(RELEASE_BUILD_ARG) == len(IMAGES) and images.count(RELEASE_CHECK_ENV) == 1
    tags = re.findall(r"^\s+tags: (.+)$", images, flags=re.MULTILINE)
    assert tags == [f"ghcr.io/${{{{ github.repository }}}}/{name}:sha-"
                    "${{ needs.plan.outputs.revision }}" for name in IMAGES]
    assert images.count("push: true") == len(IMAGES)


def test_the_images_job_hands_the_seal_exactly_the_digests_it_pushed():
    """Each declared image: built from its Dockerfile target, output as `<repository>@<digest>`
    of that very step, and passed to the seal under its name."""
    jobs = _pipeline_jobs()
    images, seal = jobs["images"], _code(jobs["seal"])
    assert {package.target for package in PACKAGES if package.target} == set(IMAGES)
    for name in IMAGES:
        step = images.split(f"        id: {name}\n", 1)[1].split("      - ", 1)[0]
        assert f"          target: {name}\n" in step, name
        repository = f"ghcr.io/${{{{ github.repository }}}}/{name}"
        assert f"          tags: {repository}:sha-" in step, name
        output = f"      {name}: {repository}@${{{{ steps.{name}.outputs.digest }}}}\n"
        assert output in images, name
        variable = name.upper().replace("-", "_")
        assert f"{variable}: ${{{{ needs.images.outputs.{name} }}}}" in seal, name
        assert f'--image "{name}=${variable}"' in seal, name


def test_the_seal_is_one_script_given_the_plan_and_the_images():
    """Every write is scripts/release_seal.py's (claim, package, verify, promote, stage,
    publish): the job itself runs no other command that reaches GitHub or the registry."""
    seal = _code(_pipeline_jobs()["seal"])
    runs = re.findall(r"^        run: (.*)$", seal, flags=re.MULTILINE)
    assert len(runs) == 2 and "docker login ghcr.io" in runs[0] and runs[1] == "|"
    for binding in ("GH_TOKEN: ${{ secrets.GITHUB_TOKEN }}",
                    "TAG: ${{ needs.plan.outputs.tag }}",
                    "SINCE: ${{ needs.plan.outputs.since }}",
                    "REVISION: ${{ needs.plan.outputs.revision }}"):
        assert binding in seal, binding
    assert ('python3 -m scripts.release_seal --tag "$TAG" --revision "$REVISION" '
            '--since "$SINCE"') in seal
    for forbidden in ("gh ", "curl", "DELETE", "imagetools", "--clobber"):
        assert forbidden not in seal, forbidden
    plan = _pipeline_jobs()["plan"]
    assert "      since: ${{ steps.plan.outputs.since }}\n" in plan
    # The branch whose tip wins an unpublished version is the one the release guard names.
    assert f"github.ref == 'refs/heads/{RELEASE_BRANCH}'" in RELEASE_EVENT
    # The plan reads GitHub's records (passed_run) and writes nothing there.
    assert _permissions(plan, "    ") == {"contents": "read", "actions": "read",
                                          "pull-requests": "read"}
    assert "python -m scripts.release_plan push --before \"$BEFORE\"" in plan
    assert "BEFORE: ${{ github.event.before }}" in plan
    assert "      reused: ${{ steps.plan.outputs.reused }}\n" in plan


def test_no_workflow_hands_its_secrets_to_a_called_workflow():
    for workflow in sorted(WORKFLOWS.glob("*.yml")):
        assert "secrets: inherit" not in workflow.read_text(), workflow.name


def test_the_pipeline_is_the_one_workflow_that_triggers_on_pull_requests_and_main():
    assert not (WORKFLOWS / "release.yml").exists() and not (WORKFLOWS / "pr-title.yml").exists()
    pipeline = (WORKFLOWS / "pipeline.yml").read_text()
    assert "\non:\n  pull_request:\n  push:\n    branches:\n      - main\n\npermissions:" \
        in pipeline
    for workflow in sorted(WORKFLOWS.glob("*.yml")):
        if workflow.name != "pipeline.yml":
            triggers = workflow.read_text().split("\non:\n", 1)[1].split("\n\n", 1)[0]
            assert "pull_request" not in triggers and "push:" not in triggers, workflow.name
            assert "paths:" not in triggers, workflow.name
    # Called only: checks.yml takes nothing, software-e2e.yml the plan's revision (the node
    # component set its Player runs from).
    assert "\non:\n  workflow_call:\n\n" in (WORKFLOWS / "checks.yml").read_text()
    e2e = (WORKFLOWS / "software-e2e.yml").read_text().split("\non:\n", 1)[1].split("\n\n", 1)[0]
    assert re.fullmatch(r"  workflow_call:\n    inputs:\n      revision:\n(        .*\n?)+", e2e), e2e


def test_nothing_releases_by_hand():
    """No manual release path: the pipeline has no dispatch trigger and the plan no dispatch mode,
    and no workflow a person can dispatch can write a tag or a release (contents: write) or push
    anything but service-base.yml's content-addressed media OS dependency."""
    pipeline = (WORKFLOWS / "pipeline.yml").read_text()
    code = "\n".join(line for line in pipeline.splitlines() if not line.lstrip().startswith("#"))
    assert "workflow_dispatch" not in code and "inputs." not in code
    with pytest.raises(SystemExit):
        release_plan.main(["dispatch", "--tag", "v0.8.0"])
    for workflow in sorted(WORKFLOWS.glob("*.yml")):
        text = workflow.read_text()
        if "\n  workflow_dispatch:" not in text.split("\njobs:\n", 1)[0]:
            continue
        scopes = [_permissions(text, "")] + [_permissions(body, "    ")
                                              for body in _workflow_jobs(workflow.name).values()]
        writes = set().union(*(_writes(scope) for scope in scopes))
        assert "contents" not in writes and "gh release" not in text, workflow.name
        assert writes <= ({"packages"} if workflow.name == "service-base.yml" else set()), (
            workflow.name, writes)


# --- the pins live once ------------------------------------------------------------------------

def _pins() -> dict[str, str]:
    return dict(re.findall(r'echo "(python|uv)=([0-9.]+)"', ACTION.read_text()))


def test_python_and_uv_are_pinned_once_in_the_composite_action():
    pins = _pins()
    assert set(pins) == {"python", "uv"}
    for workflow in sorted(WORKFLOWS.glob("*.yml")):
        text = workflow.read_text()
        assert not re.search(r"uv==[0-9]", text), workflow.name
        for repeated in ("python-version:", "uses: actions/setup-python", pins["uv"],
                         pins["python"]):
            assert repeated not in text, (workflow.name, repeated)
    dockerfile = (REPO / "Dockerfile").read_text()
    assert f"ghcr.io/astral-sh/uv:{pins['uv']}@sha256:" in dockerfile
    assert f"FROM python:{pins['python']}-slim" in dockerfile


def test_commitizen_is_pinned_once_and_only_the_plan_calls_it():
    needle = "commitizen" + "=="
    pinned = [path for path in _tracked()
              if path != "uv.lock" and needle in (REPO / path).read_text(errors="ignore")]
    assert pinned == ["scripts/release_plan.py"]
    for workflow in sorted(WORKFLOWS.glob("*.yml")):
        text = workflow.read_text()
        assert "uvx" not in text and not re.search(r"\bcz (bump|check|version)\b", text)
    assert "commitizen" not in (REPO / "uv.lock").read_text()
