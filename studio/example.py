"""Explicit, synthetic practice pair. All writes stay in a newly allocated folder."""
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from .errors import StudioError
from .sandbox import local_path, output_path


def _init(root, git):
    env = {"PATH": os.defpath, "LC_ALL": "C", "GIT_CONFIG_NOSYSTEM": "1",
           "GIT_CONFIG_GLOBAL": os.devnull, "GIT_ALLOW_PROTOCOL": "",
           "GIT_AUTHOR_NAME": "Studio Example", "GIT_COMMITTER_NAME": "Studio Example",
           "GIT_AUTHOR_EMAIL": "fixture@example.invalid", "GIT_COMMITTER_EMAIL": "fixture@example.invalid",
           "GIT_AUTHOR_DATE": "2025-01-01T00:00:00Z", "GIT_COMMITTER_DATE": "2025-01-01T00:00:00Z"}

    def run(*args):
        try:
            subprocess.run([git, "-c", "core.hooksPath=" + os.devnull, "-c", "commit.gpgsign=false", *args],
                           cwd=root, env=env, timeout=15, check=True, stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except subprocess.SubprocessError as exc:
            raise StudioError("Git could not create the practice pair. Use a fresh output path.") from exc
    root.mkdir()
    run("init", "--template=", "-b", "main", ".")
    (root / "README.md").write_text("Synthetic paper model build\n", encoding="utf-8")
    (root / ".gitignore").write_text("dist/\n.env*\n", encoding="utf-8")
    (root / ".worktreeinclude").write_text("dist/**\n", encoding="utf-8")
    run("add", "--", "README.md", ".gitignore", ".worktreeinclude")
    run("commit", "-m", "Set up synthetic model")
    (root / "dist").mkdir()
    (root / "checks").mkdir()
    (root / "checks" / "render.txt").write_bytes(b"12 tiles verified\n")


def create(out=None):
    # Resolve once, before reserving either an explicit or a temporary destination.
    git = shutil.which("git")
    if not git or not Path(git).is_absolute():
        raise StudioError("Install Git 2.39+ and add its absolute directory to PATH. Retry the example.")
    if out is None:
        base = local_path(tempfile.gettempdir())
        output_path(base / "handoff-example-parent-check")
        root = Path(tempfile.mkdtemp(prefix="handoff-example-", dir=base))
    else:
        root = output_path(out)
        root.mkdir(mode=0o700)
    source, receiver = root / "source", root / "receiver"
    _init(source, git)
    _init(receiver, git)
    (source / "dist" / "model.txt").write_bytes(b"fold 4\n")
    (receiver / "dist" / "model.txt").write_bytes(b"fold 3\n")
    (source / "dist" / "viewer.html").write_text(
        '<!doctype html><meta charset="utf-8"><title>Paper model</title>'
        '<h1>Paper model</h1><p>12 verified tiles, 4 folds.</p>', encoding="utf-8")
    (source / ".env.practice").write_bytes(b"SYNTHETIC PLACEHOLDER\n")
    return {"source": str(source), "receiver": str(receiver), "out": str(root / "handoff")}
