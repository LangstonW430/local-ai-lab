"""The leak check, run in throwaway repositories. All "private" text here is invented."""

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import zipfile
from io import BytesIO
from pathlib import Path

import pytest

SOURCE = Path(__file__).parents[1]
spec = importlib.util.spec_from_file_location("precommit_leak", SOURCE / "scripts" / "precommit.py")
precommit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(precommit)

SECRET = "The purple kettle only whistles after the gardener has counted seventeen blue marbles."
QUESTION = "How many blue marbles must the gardener count?"
CATEGORY = "kettle whistle arrives before counting ends"


def git(repo, *args, check=True, **kwargs):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com",
         "-c", "core.autocrlf=false", *args],
        check=check, capture_output=True, env=env, **kwargs,
    )


def write(repo, name, data):
    path = Path(repo) / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data.encode() if isinstance(data, str) else data)
    return path


def commit(repo, name, data, message="change"):
    write(repo, name, data)
    git(repo, "add", "-f", name)
    git(repo, "commit", "-qm", message)
    return git(repo, "rev-parse", "HEAD").stdout.decode().strip()


@pytest.fixture
def repo(tmp_path, monkeypatch):
    path = tmp_path / "repo"
    path.mkdir()
    git(path, "init", "-q", "-b", "main")
    shutil.copytree(SOURCE / "scripts", path / "scripts", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(SOURCE / ".githooks", path / ".githooks")
    write(path, ".gitignore", "__pycache__/\nlocked/\ndata/\n")
    git(path, "add", ".")
    git(path, "commit", "-qm", "start")
    monkeypatch.setattr(precommit, "ROOT", path)
    return path


def private(root):
    write(root, "locked/bugfix/x/report.md", SECRET + "\n")
    write(root, "locked/bugfix/x/task.toml",
          f'id = "x1"\ncategory = "{CATEGORY}"\ndifficulty = "hard"\n')
    write(root, "data/study/questions.json", json.dumps([{
        "question": QUESTION, "answer": "seventeen", "variants": ["no"], "document": "d.md", "page": 1}]))
    write(root, "data/internships/labels.json", json.dumps({"p_0": {
        "eligible": "no", "deadline": "December 22, 2026", "fit": "strong",
        "reason": "wants a person who already finished the lighthouse apprenticeship"}}))
    write(root, "data/study/documents/a.json", json.dumps({"sha256": "0" * 64, "pages": [
        "Chapter one.\nThe ferry to the northern orchard leaves whenever the bell has rung thrice."]}))


def run(repo, script, *args, **kwargs):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return subprocess.run([sys.executable, str(Path(repo) / "scripts" / script), *args],
                          capture_output=True, cwd=repo, env=env, **kwargs)


def problems(repo, data, name="docs/a.md"):
    data = data.encode() if isinstance(data, str) else data
    return precommit.check(name, data, precommit.private_fingerprints())


# -- A: worktrees


def test_private_folders_of_the_main_checkout_are_found_from_a_worktree(repo, tmp_path):
    private(repo)
    tree = tmp_path / "tree"
    git(repo, "worktree", "add", "-q", str(tree), "-b", "side")
    write(tree, "notes.md", SECRET)
    git(tree, "add", "notes.md")
    done = run(tree, "precommit.py")
    assert done.returncode == 1 and b"private folder locked/" in done.stderr


def test_a_missing_private_folder_is_said_out_loud(repo):
    done = run(repo, "precommit.py", "--all")
    assert done.returncode == 0 and b"no private folders found" in done.stderr


# -- B: stored forms


@pytest.mark.parametrize("leak", [
    SECRET,
    "> The purple kettle only whistles\n> after the gardener has\n> counted seventeen blue marbles.\n",
    "x = \u201cthe PURPLE kettle only whistles after the gardener has counted\u201d",
    json.dumps({"note": "line\n" + QUESTION}),
    "kettle whistle arrives before counting ends",
    "Reason: wants a person who already finished the lighthouse apprenticeship.",
    "The ferry to the northern orchard leaves\nwhenever the bell has rung thrice.",
    ("\ufeff" + SECRET).encode("utf-16-le"),
    SECRET.encode("utf-16"),
    SECRET.encode("utf-32"),
])
def test_copied_private_text_is_caught_in_other_shapes(repo, leak):
    private(repo)
    assert problems(repo, leak)


@pytest.mark.parametrize("fine", [
    "strong", "no", "seventeen", "December 22, 2026", '{"fit": "strong", "eligible": "no"}',
    "The gardener counts marbles.", "hard",
])
def test_short_common_strings_are_not_fingerprints(repo, fine):
    private(repo)
    assert problems(repo, fine) == []


def test_public_sample_text_is_not_private(repo):
    write(repo, "samples/study/s.md", SECRET)
    write(repo, "data/study/documents/b.json", json.dumps({"pages": [SECRET]}))
    assert problems(repo, SECRET) == []


def _zip():
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("a.txt", "hello")
    return buffer.getvalue()


@pytest.mark.parametrize("data", [
    _zip(), b"\x1f\x8b\x08\x00abc", b"7z\xbc\xaf\x27\x1c\x00", b"SQLite format 3\x00" + b"\0" * 40,
    b"\x00\x01\x02\x03binary\x00\xff", b"%PDF-1.7\n",
])
def test_archives_and_unknown_binaries_are_refused(repo, data):
    assert problems(repo, data, "assets/thing.bin")


def test_a_real_image_is_allowed(repo):
    assert problems(repo, b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR", "docs/a.png") == []


# -- C: messages, pushes, history


def test_commit_msg_hook_blocks_private_text(repo, tmp_path):
    private(repo)
    message = write(tmp_path, "msg", "Fix\n\n" + SECRET + "\n")
    done = run(repo, "precommit.py", "commit-msg", str(message))
    assert done.returncode == 1 and b"commit message" in done.stderr
    assert b"precommit.py\" commit-msg" in (SOURCE / ".githooks" / "commit-msg").read_bytes()
    message.write_text("Fix\n\n# ------------------------ >8 ------------------------\n-" + SECRET)
    assert run(repo, "precommit.py", "commit-msg", str(message)).returncode == 0


def push_check(repo, local, remote="0" * 40):
    line = f"refs/heads/main {local} refs/heads/main {remote}\n".encode()
    return run(repo, "precommit.py", "pre-push", "origin", input=line)


@pytest.mark.parametrize("name,data,message", [
    ("a.md", SECRET, "add"),
    ("a.md", "harmless", SECRET),
    ("x.db", "harmless", "add"),
    ("a.txt", "sk-ant-" + "a" * 30, "add"),
])
def test_pre_push_checks_everything_in_the_range(repo, name, data, message):
    private(repo)
    base = git(repo, "rev-parse", "HEAD").stdout.decode().strip()
    commit(repo, name, data, message)
    git(repo, "rm", "-q", name)
    git(repo, "commit", "-qm", "remove again")
    head = git(repo, "rev-parse", "HEAD").stdout.decode().strip()
    assert push_check(repo, head, base).returncode == 1
    assert push_check(repo, head).returncode == 1
    assert push_check(repo, base).returncode == 0


def test_pre_push_checks_tag_messages(repo):
    private(repo)
    git(repo, "tag", "-a", "v1", "-m", SECRET)
    tag = git(repo, "rev-parse", "v1").stdout.decode().strip()
    assert push_check(repo, tag).returncode == 1


def test_pre_push_hook_runs_both_checks():
    hook = (SOURCE / ".githooks" / "pre-push").read_text()
    assert "attribution.py" in hook and "precommit.py" in hook


def test_history_checks_every_path_of_a_blob(repo):
    commit(repo, "a.txt", "same bytes\n")
    commit(repo, "x.db", "same bytes\n")
    done = run(repo, "precommit.py", "--history")
    assert done.returncode == 1 and b"x.db: database" in done.stderr


def test_history_checks_messages(repo):
    private(repo)
    commit(repo, "a.txt", "fine\n", SECRET)
    assert run(repo, "precommit.py", "--history").returncode == 1


# -- D: paths and keys


@pytest.mark.parametrize("path", [
    "x.db-journal", "x.db.bak", "x.sqlite3", "lab.toml.bak", "runs/a.jsonl", "a.docx", "a.pptx",
    "a.zip", "a.pfx", "a.p12", "run.log", "sub/locked/q.md", "locked/q.md",
])
def test_forbidden_paths_and_their_ignore_rules(repo, path):
    assert precommit.check(path, b"x", precommit.Prints())
    shutil.copy(SOURCE / ".gitignore", repo / ".gitignore")
    assert git(repo, "check-ignore", "-q", "--no-index", path, check=False).returncode == 0


def test_the_example_settings_are_allowed(repo):
    assert precommit.check("lab.example.toml", b"x = 1", precommit.Prints()) == []


@pytest.mark.parametrize("prefix", ["sk-svcacct-", "sk-proj-"])
def test_service_account_keys(repo, prefix):
    assert precommit.check("a.txt", (prefix + "Ab1_-" * 10).encode(), precommit.Prints())


def test_no_tracked_file_is_ignored():
    done = git(SOURCE, "ls-files", "-ci", "--exclude-standard")
    assert done.stdout == b""


def test_a_common_job_title_is_not_a_fingerprint(repo):
    write(repo, "data/internships/manifest.jsonl", json.dumps({"title": "Software Engineering Intern"}) + "\n")
    assert problems(repo, "A Software Engineering Intern posting.") == []
