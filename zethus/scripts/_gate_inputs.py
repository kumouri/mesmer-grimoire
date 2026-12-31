"""What a gate's result depends on, as parts a log can hash: ``docs/check-cost.md`` §5.3.

One module computes the parts, for two users, so they can't drift:

- **the input fingerprint** on every gate line of ``run-local-gates.log`` and ``baseline-gates.log``,
  and in the survey record (:meth:`RunInputs.fingerprint`). It lets a measurement count "the same
  command on the same input". Nothing reads it to decide anything: it changes no verdict;
- **the survey cache's key** (§1, Phase 3; :func:`survey_key`): these parts, plus the ``HEAD``
  commit, the gate signature and the hashes of ``baseline-gates.py`` and ``run-local-gates.py``.
  ``baseline-gates survey`` reuses a stored result only when every part matches, and a miss names
  the parts that differed. ``run-local-gates`` never reads it.

The parts:

- **tree**: ``HEAD``'s tree id, and when a tracked file changed, ``+`` a hash of
  ``git diff --binary HEAD``. ``run-local-gates`` checks the working tree, not ``HEAD``, so the
  commit alone is not the input;
- **untracked**: the count of untracked, non-ignored files, and a hash of their sorted names and
  sizes;
- **config**: a hash of the config file's bytes, or ``none``;
- **command**, per gate: its name, argv as configured, expected exit, whether it is MANUAL, and the
  timeout;
- **toolchain**, per gate: the resolved executable's path, size and modification time (one
  ``stat``, no process), and the Python version. The path is hashed in, never shown.

They are read once per run, before any gate runs: the input the run was given. Two git calls for the
tree and one for the untracked files, run at the same time. Stdlib only, and nothing here raises on a git failure: a part
that can't be read is ``none`` or ``?``, so a fingerprint can always be written.
"""
from __future__ import annotations

import hashlib
import json
import os
import platform
import subprocess
from dataclasses import dataclass
from pathlib import Path


def digest(*parts, length: int = 12) -> str:
    """A short SHA-256 of ``parts`` as canonical JSON."""
    text = json.dumps(parts, sort_keys=True, default=str, ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8", "surrogateescape")).hexdigest()[:length]


TREE_ARGS = ("rev-parse", "--verify", "--quiet", "HEAD^{tree}")
DIFF_ARGS = ("-c", "core.quotepath=false", "diff", "--binary", "--no-color", "--no-ext-diff",
             "--no-textconv", "HEAD", "--")
UNTRACKED_ARGS = ("ls-files", "-z", "--others", "--exclude-standard")


def _start(repo: Path, args: tuple[str, ...]):
    """A git process started with its stdout piped, or ``None`` if git is missing."""
    try:
        return subprocess.Popen(["git", "-C", str(repo), *args], stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL)
    except OSError:
        return None


def _finish(proc) -> bytes | None:
    """The raw stdout of a process :func:`_start` began, or ``None`` if it failed."""
    if proc is None:
        return None
    out, _ = proc.communicate()
    return out if proc.returncode == 0 else None


def _git_bytes(repo: Path, *args: str) -> bytes | None:
    """A git command's raw stdout, or ``None`` if git is missing or the command failed."""
    return _finish(_start(repo, args))


def _tree_from(tree: bytes | None, diff: bytes | None) -> str:
    if not tree:
        return "none"
    tree_id = tree.decode("ascii", "replace").strip()[:12]
    if diff is None:
        return tree_id + "+?"
    return tree_id if not diff else f"{tree_id}+{hashlib.sha256(diff).hexdigest()[:12]}"


def tree_part(repo: Path) -> str:
    """``<HEAD tree, 12>`` for a clean tree, ``<tree>+<diff hash>`` with tracked changes, ``none``
    with no commit or no git."""
    return _tree_from(_git_bytes(repo, *TREE_ARGS), _git_bytes(repo, *DIFF_ARGS))


def untracked_part(repo: Path) -> tuple[int, str]:
    """``(count, hash of sorted names and sizes)`` of the untracked, non-ignored files."""
    return _untracked_from(repo, _git_bytes(repo, *UNTRACKED_ARGS))


def _untracked_from(repo: Path, out: bytes | None) -> tuple[int, str]:
    if out is None:
        return 0, "none"
    rows = []
    for name in sorted(n for n in out.decode("utf-8", "surrogateescape").split("\0") if n):
        try:
            size = os.stat(os.path.join(repo, name)).st_size
        except OSError:
            size = -1
        rows.append([name, size])
    return len(rows), digest(rows)


def config_part(path: Path | None) -> str:
    """A hash of the config file's bytes, ``none`` with no config."""
    if path is None:
        return "none"
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()[:12]
    except OSError:
        return "unreadable"


def command_part(gate, timeout: float | None) -> list:
    """The effective command of one gate: what ``gate_signature`` hashes, for this gate alone."""
    return [gate.name, list(gate.argv), gate.expect_exit, gate.manual is not None, timeout]


def toolchain_part(exe: str | None) -> list:
    """The resolved executable's path, size and modification time; ``missing`` when not found."""
    if exe is None:
        return ["missing"]
    path = os.path.normcase(os.path.abspath(exe))
    try:
        st = os.stat(exe)
    except OSError:
        return [path, "unreadable"]
    return [path, st.st_size, st.st_mtime_ns]


@dataclass
class RunInputs:
    """The parts one run shares across its gates. :meth:`read` takes them before any gate runs."""
    tree: str
    untracked: int
    untracked_hash: str
    config: str
    python: str

    @classmethod
    def read(cls, repo: Path, config_path: Path | None) -> "RunInputs":
        """The three git calls run at once, so the parts cost about one git call's wall time."""
        procs = [_start(repo, args) for args in (TREE_ARGS, DIFF_ARGS, UNTRACKED_ARGS)]
        tree, diff, untracked = (_finish(proc) for proc in procs)
        count, names = _untracked_from(repo, untracked)
        return cls(_tree_from(tree, diff), count, names, config_part(config_path),
                   platform.python_version())

    def line(self) -> str:
        """The run's ``inputs:`` log line, so a changed fingerprint can be explained by part."""
        return (f"inputs: tree={self.tree} untracked={self.untracked}:{self.untracked_hash} "
                f"config={self.config} python={self.python}")

    def fingerprint(self, gate, timeout: float | None, exe: str | None) -> str:
        """One gate's ``input=`` value: every part, this gate's command and its toolchain."""
        return digest(self.tree, self.untracked_hash, self.config, self.python,
                      command_part(gate, timeout), toolchain_part(exe))


def file_hash(path: Path | str) -> str:
    """A hash of one file's bytes (12 characters), ``unreadable`` if it can't be read."""
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()[:12]
    except OSError:
        return "unreadable"


def survey_key(inputs: RunInputs, head: str, signature: str, toolchains: list[tuple[str, list]],
               scripts: dict[str, str]) -> tuple[str, dict]:
    """The survey cache's key and its parts (``docs/check-cost.md`` §1), so a miss can name the
    part that differed. ``toolchains`` is ``(gate name, toolchain_part)`` per gate, in order;
    ``scripts`` maps a script's name to :func:`file_hash` of it. Ignored files and state outside
    the repo are not parts: no key sees them cheaply, so the cache's age bounds them instead."""
    parts = {"head": head or "none", "tree": inputs.tree,
             "untracked": f"{inputs.untracked}:{inputs.untracked_hash}", "gates": signature,
             "config": inputs.config, "python": inputs.python}
    for name, part in toolchains:
        label, n = f"toolchain {name}", 2
        while label in parts:                   # two gates of one name keep a part each
            label, n = f"toolchain {name} #{n}", n + 1
        parts[label] = digest(part)
    parts.update(scripts)
    return digest(parts, length=24), parts
