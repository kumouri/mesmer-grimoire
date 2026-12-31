"""Shared helpers for the Zethus scripts: repo root, config, slugs, templates.

Stdlib only. The scripts are installed as a set — into ``.github/zethus/scripts/`` in a consuming
repo, or ``~/.copilot/zethus/scripts/`` for a user-level install — so each one imports this module
from its own directory.

Config resolution mirrors Amphion's: the project's own answer first, then the user's defaults,
then repository evidence, then ask. The first file found wins (``--config`` beats all of them):

1. ``.github/zethus.config.json`` — committed, shared with the team.
2. ``$ZETHUS_CONFIG`` — a path (relative paths are taken from the repo root).
3. ``.copilot/zethus.config.json`` — per-repo but untracked: for repos whose ``.github/`` you may
   not change. Keep it out of git with ``.git/info/exclude``, not ``.gitignore``.
4. ``.claude/amphion.config.json`` — Amphion's config; the key names match wherever they overlap
   (``gates``, ``branchModel``, ``docSync``) — one project, one set of answers.
5. ``~/.copilot/zethus/config.json`` — the user's defaults for every repo.

Two keys are read the other way, from every file, most personal first
(:func:`personal_config_candidates`): ``identity`` (``_identity.py``) and ``docs.localDir``
(:func:`docs_root`). A team's committed config must not hide a person's own answer to either.

**Where specs and ADRs live: :func:`docs_root`.** ``docs.localDir`` names a git-excluded folder
inside the repo (``docs/local-docs.md``). Set, ``spec.dir`` and ``adr.dir`` are read relative to it;
unset or ``""``, relative to the repo root, as they always were. In a linked worktree the folder is
the **main checkout's**, so one store outlives every short-lived worktree, and the main checkout's
untracked ``.copilot/zethus.config.json`` is read after the worktree's own (for this key only). A
value that is absolute or climbs out of the repo is a :class:`UsageError`. Every script that reads
or writes a spec or ADR asks this one resolver, so none of them can miss a spec that moved.
"""
from __future__ import annotations

import contextlib
import datetime as _dt
import hashlib
import json
import os
import posixpath
import re
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath, PureWindowsPath

KIT_DIR = Path(__file__).resolve().parent.parent   # .../zethus, .github/zethus or ~/.copilot/zethus
TEMPLATES_DIR = KIT_DIR / "templates"

CONFIG_ENV = "ZETHUS_CONFIG"


def user_home() -> Path:
    """The user-level Zethus home: ``~/.copilot/zethus``. It is where Copilot's user files live."""
    return Path.home() / ".copilot" / "zethus"


def config_candidates(repo: Path) -> list[Path]:
    """Every place a config may live, in resolution order (see the module docstring)."""
    paths = [repo / ".github" / "zethus.config.json"]
    env = os.environ.get(CONFIG_ENV, "").strip()
    if env:
        paths.append(Path(env) if Path(env).is_absolute() else repo / env)
    paths += [repo / ".copilot" / "zethus.config.json",
              repo / ".claude" / "amphion.config.json",
              user_home() / "config.json"]
    return paths


def personal_config_candidates(repo: Path, explicit: str | None = None,
                               main: Path | None = None) -> list[Path]:
    """Every config, most personal first: ``--config``, ``$ZETHUS_CONFIG``,
    ``.copilot/zethus.config.json``, ``~/.copilot/zethus/config.json``, then the shared
    ``.github/zethus.config.json`` and ``.claude/amphion.config.json``.

    ``main`` is a linked worktree's main checkout: its untracked ``.copilot/zethus.config.json``
    goes right after this checkout's own. Only :func:`docs_root` passes it.
    """
    paths: list[Path] = []
    if explicit:
        paths.append(Path(explicit) if Path(explicit).is_absolute() else repo / explicit)
    env = os.environ.get(CONFIG_ENV, "").strip()
    if env:
        paths.append(Path(env) if Path(env).is_absolute() else repo / env)
    paths.append(repo / ".copilot" / "zethus.config.json")
    if main is not None:
        paths.append(main / ".copilot" / "zethus.config.json")
    paths += [user_home() / "config.json",
              repo / ".github" / "zethus.config.json",
              repo / ".claude" / "amphion.config.json"]
    seen, unique = set(), []
    for path in paths:
        key = str(path.resolve()) if path.exists() else str(path)
        if key not in seen:
            seen.add(key)
            unique.append(path)
    return unique


SESSION_ENV = "COPILOT_AGENT_SESSION_ID"   # what a shell command under the Copilot CLI sees


def _id_hash(path: str) -> str:
    """A 12-character hash of an absolute root, so a log can match runs without naming the path."""
    text = os.path.normcase(os.path.normpath(path))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def _read(path: str) -> str:
    """A small file's text, or ``""``. ``os.open`` rather than ``open``: a third of the cost."""
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        return ""
    try:
        return os.read(fd, 65536).decode("utf-8", "replace").strip()
    except OSError:
        return ""
    finally:
        os.close(fd)


CHECKPOINT_MINUTES = 60   # how long a checkpoint's fetch, or a resolved gate list, is reused


def git_dirs(start: Path | str | None = None) -> tuple[str, str, str] | None:
    """``(top, git_dir, common_dir)`` for the work tree holding ``start``, read from the files under
    ``.git`` with no git process; ``None`` outside a work tree. ``git_dir`` is the worktree's own
    (what ``git rev-parse --git-path`` puts a per-worktree file under), ``common_dir`` the clone's.
    """
    try:
        here = os.path.abspath(str(start) if start is not None else os.getcwd())
        top = here
        while not os.path.exists(os.path.join(top, ".git")):
            parent = os.path.dirname(top)
            if parent == top:
                return None
            top = parent
        git_dir = os.path.join(top, ".git")
        if os.path.isfile(git_dir):
            line = _read(git_dir)
            if not line.startswith("gitdir:"):
                return None
            git_dir = os.path.normpath(os.path.join(top, line[len("gitdir:"):].strip()))
        common = git_dir
        pointer = _read(os.path.join(git_dir, "commondir"))
        if pointer:
            common = os.path.normpath(os.path.join(git_dir, pointer))
        return top, git_dir, common
    except (OSError, ValueError):
        return None


def worktree_file(start: Path | str | None, name: str) -> Path | None:
    """``<worktree git dir>/<name>``: a file of this worktree's that is never committed, such as
    ``zethus/gate-list.json``; ``None`` outside a work tree."""
    dirs = git_dirs(start)
    return Path(dirs[1]) / name if dirs else None


def read_json(path: Path | None) -> dict | None:
    """A JSON object from ``path``, or ``None`` if it is missing, unreadable or not an object."""
    if path is None:
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def write_json_atomic(path: Path | None, data: dict) -> bool:
    """Write ``data`` to ``path`` through a temporary file and a rename, so a reader never sees half
    of it. Never raises: what is stored here is a saving, never a result. ``True`` if written."""
    if path is None:
        return False
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(tmp, path)
        return True
    except OSError:
        try:
            tmp.unlink()
        except OSError:
            pass
        return False


def run_identifiers(start: Path | None = None) -> dict[str, str]:
    """The identifiers a repeat is found by: ``repo`` (the clone, shared by its worktrees) and
    ``worktree``, each a hash of its resolved root; ``head`` (12 characters); ``branch``; and
    ``session`` when the host gives one (``$COPILOT_AGENT_SESSION_ID``, first 12 characters).

    Read from the files under ``.git`` rather than by running git, so a run log costs no process,
    and with plain ``os.path`` rather than ``Path.resolve``, which costs milliseconds on Windows:
    ``-`` where a value can't be read (not a repo, a ref format it doesn't know). Never raises.
    """
    ids = {"repo": "-", "worktree": "-", "head": "-", "branch": "-",
           "session": os.environ.get(SESSION_ENV, "").strip()[:12] or "-"}
    try:
        dirs = git_dirs(start)
        if dirs is None:
            return ids
        top, git_dir, common = dirs
        ids["worktree"] = _id_hash(top)
        ids["repo"] = _id_hash(common)
        head = _read(os.path.join(git_dir, "HEAD"))
        if head.startswith("ref:"):
            ref = head[4:].strip()
            ids["branch"] = ref[len("refs/heads/"):] if ref.startswith("refs/heads/") else ref
            sha = _read(os.path.join(common, ref)) or _read(os.path.join(git_dir, ref))
            if not sha:
                for row in _read(os.path.join(common, "packed-refs")).splitlines():
                    parts = row.split(" ", 1)
                    if len(parts) == 2 and parts[1] == ref:
                        sha = parts[0]
                        break
            ids["head"] = sha[:12] or "-"
        elif re.fullmatch(r"[0-9a-f]{40,64}", head):
            ids["branch"], ids["head"] = "HEAD", head[:12]
    except (OSError, RuntimeError, ValueError):
        pass
    return ids


def _field(value) -> str:
    """One ``key=value`` value: no spaces, so a reader can split the line on them."""
    text = str(value).strip() or "-"
    return re.sub(r"\s+", "_", text)


class RunLog:
    """A line-buffered run log. Never raises: a log that can't be written must not cost a run.

    Every line is ``<time to the ms> [<run id>] <message>``; the run id is the start time, to the
    millisecond, and the pid. A script's run reads ``<script>: start …`` (:meth:`start`), its
    steps, then ``<script>: exit <code> in <seconds>s`` (:meth:`exit`), timed from when the log
    opened. ``docs/check-cost.md`` §3 is the shape, and ``check-cost.py`` the reader.
    """

    def __init__(self, path: Path | None):
        self._t0 = time.perf_counter()
        self.path = path
        now = _dt.datetime.now()
        self.run_id = f"{now.strftime('%Y%m%dT%H%M%S')}.{now.microsecond // 1000:03d}-{os.getpid()}"
        self._fh = None
        self.error = ""
        if path is not None:
            try:
                try:                       # the folder is there on every run but the first
                    self._fh = open(path, "a", encoding="utf-8", buffering=1, newline="\n")
                except FileNotFoundError:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    self._fh = open(path, "a", encoding="utf-8", buffering=1, newline="\n")
            except OSError as exc:
                self.error = f"run log not written ({path.name}: {exc.strerror or exc})"

    @property
    def enabled(self) -> bool:
        return self._fh is not None

    def __call__(self, message: str) -> None:
        if self._fh is None:
            return
        stamp = _dt.datetime.now().isoformat(timespec="milliseconds")
        try:
            self._fh.write(f"{stamp} [{self.run_id}] {message}\n")
            self._fh.flush()
        except OSError:
            pass

    def elapsed(self) -> float:
        """Seconds since the log opened."""
        return time.perf_counter() - self._t0

    def start(self, script: str, where: Path | None = None, **fields) -> None:
        """The common start line: ``<script>: start [mode=…] repo=… worktree=… head=… branch=…
        session=…`` and then ``fields``. ``where`` is the repo (default: the working directory).
        Nothing is read when the log is off, so an off log costs nothing."""
        if self._fh is None:
            return
        mode = fields.pop("mode", None)
        parts = [f"mode={_field(mode)}"] if mode is not None else []
        parts += [f"{k}={_field(v)}" for k, v in run_identifiers(where).items()]
        parts += [f"{k}={_field(v)}" for k, v in fields.items()]
        self(f"{script}: start " + " ".join(parts))

    def exit(self, script: str, code) -> None:
        """``<script>: exit <code> in <seconds>s``, seconds to the millisecond."""
        self(f"{script}: exit {code} in {self.elapsed():.3f}s")

    @contextlib.contextmanager
    def step(self, label: str):
        """Time a step: logs ``  step <label>: <ms> ms`` when it ends, even by an exception."""
        t0 = time.perf_counter()
        try:
            yield
        finally:
            self(f"  step {label}: {(time.perf_counter() - t0) * 1000:.1f} ms")

    def close(self) -> None:
        if self._fh is not None:
            try:
                self._fh.close()
            except OSError:
                pass
            self._fh = None


def run_log_path(explicit: str | None, env_var: str, filename: str) -> Path | None:
    """Where a script's run log goes: ``--log``, else ``$<env_var>``, else
    ``~/.copilot/zethus/logs/<filename>``. ``off`` (either way) means no log file."""
    value = explicit if explicit is not None else os.environ.get(env_var, "").strip()
    if value.lower() == "off":
        return None
    if value:
        return Path(value).expanduser()
    return user_home() / "logs" / filename


def logged(script: str, log: RunLog, where: Path | None, body, **fields) -> int:
    """Run ``body()`` between ``log.start`` and ``log.exit``, for a script whose own ``main``
    keeps no log: the exit code is ``body``'s, unchanged. A crash logs its traceback and elapsed
    time, then re-raises, so the script fails exactly as it did before it had a log."""
    log.start(script, where, **fields)
    try:
        code = body()
    except SystemExit as exc:
        log.exit(script, exc.code if isinstance(exc.code, int) else 2)
        log.close()
        raise
    except BaseException:
        import traceback
        log(f"{script}: unexpected error\n" + traceback.format_exc().rstrip())
        log.exit(script, "crash")
        log.close()
        raise
    log.exit(script, code)
    log.close()
    return code


def scrubbed(text: str, repo: Path | None = None) -> str:
    """``text`` for a log, with the repo root shown as ``<repo>`` and the home folder as ``~``, so a
    message that names a path the person passed (a usage error) never puts a login name in a log.
    """
    roots = []
    if repo is not None:
        roots.append((os.path.abspath(str(repo)), "<repo>"))
    roots.append((os.path.abspath(str(Path.home())), "~"))
    for root, label in roots:
        for form in {root, root.replace("\\", "/")}:
            if len(form) > 3:
                text = re.sub(re.escape(form), label, text, flags=re.I if os.name == "nt" else 0)
    return text


def shown_argv(argv: list[str], repo: Path) -> str:
    """A command for a log: an absolute path inside ``repo`` becomes repo-relative, and one outside
    it becomes ``…/<name>``, so a log never holds a host path (``docs/check-cost.md``, Test plan)."""
    shown = []
    for arg in argv:
        if os.path.isabs(arg):
            try:
                arg = Path(arg).resolve().relative_to(repo.resolve()).as_posix()
            except (ValueError, OSError, RuntimeError):
                arg = "…/" + Path(arg).name
        shown.append(arg)
    return " ".join(shown)


DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class UsageError(Exception):
    """A problem the user must fix; printed without a traceback, exit code 2."""


def find_repo_root(start: Path | None = None) -> Path:
    """Nearest ancestor holding ``.git`` (a dir, or a file in a worktree); else ``start``."""
    here = Path(start or Path.cwd()).resolve()
    for candidate in (here, *here.parents):
        if (candidate / ".git").exists():
            return candidate
    return here


def load_config(repo: Path, explicit: str | None = None) -> tuple[dict, Path | None]:
    """Return ``(config, path)``. No config is a valid answer: ``({}, None)``."""
    if explicit:
        paths = [Path(explicit) if Path(explicit).is_absolute() else repo / explicit]
        if not paths[0].is_file():
            raise UsageError(f"config not found: {explicit}")
    else:
        paths = config_candidates(repo)
    for path in paths:
        if path.is_file():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                raise UsageError(f"{rel(path, repo)} is not valid JSON: {exc}") from exc
            if not isinstance(data, dict):
                raise UsageError(f"{rel(path, repo)} must hold a JSON object")
            return data, path
    return {}, None


def cfg(config: dict, dotted: str, default=None):
    """Read ``a.b.c`` from nested dicts, returning ``default`` for any missing hop."""
    node = config
    for part in dotted.split("."):
        if not isinstance(node, dict) or part not in node:
            return default
        node = node[part]
    return node


def slugify(title: str, max_len: int = 60) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
    slug = slug[:max_len].rstrip("-")
    if not slug:
        raise UsageError(f"title {title!r} has no letters or digits to build a file name from")
    return slug


def today() -> str:
    return _dt.date.today().isoformat()


def check_date(value: str) -> str:
    if not DATE_RE.match(value):
        raise UsageError(f"date must be YYYY-MM-DD, got {value!r}")
    try:
        _dt.date.fromisoformat(value)
    except ValueError as exc:
        raise UsageError(f"not a real date: {value}") from exc
    return value


def fill(template: str, values: dict[str, str]) -> str:
    """Substitute ``{{key}}`` placeholders. Unknown placeholders are left for the author."""
    for key, value in values.items():
        template = template.replace("{{" + key + "}}", value)
    return template


def read_template(name: str, override: str | None, repo: Path) -> str:
    path = Path(override) if override else TEMPLATES_DIR / name
    if override and not path.is_absolute():
        path = repo / path
    if not path.is_file():
        raise UsageError(f"template not found: {path.name} (looked in {rel(path.parent, repo)})")
    return path.read_text(encoding="utf-8")


def rel(path: Path, repo: Path) -> str:
    """Repo-relative POSIX path for display; never print an absolute host path we can avoid."""
    resolved = Path(path).resolve()
    try:
        return resolved.relative_to(repo.resolve()).as_posix()
    except ValueError:
        pass
    try:
        return "~/" + resolved.relative_to(Path.home().resolve()).as_posix()
    except (ValueError, RuntimeError):
        return Path(path).as_posix()


def git(repo: Path, *args: str) -> subprocess.CompletedProcess | None:
    """Run git; ``None`` when git is missing. Never raises on a non-zero exit."""
    try:
        return subprocess.run(
            ["git", "-C", str(repo), *args],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
    except (FileNotFoundError, OSError):
        return None


LOCAL_DOCS_KEY = "docs.localDir"


def main_checkout(repo: Path) -> Path | None:
    """The main checkout's root when ``repo`` is a linked worktree; else ``None``.

    A linked worktree's ``--git-dir`` is ``<common>/worktrees/<name>``, apart from
    ``--git-common-dir``. The main checkout is the common dir's parent when that dir is ``.git``;
    a bare repo or a separate git dir has no main working tree to name, so that is ``None`` too.
    """
    proc = git(repo, "rev-parse", "--git-dir", "--git-common-dir")
    if proc is None or proc.returncode != 0:
        return None
    lines = [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()]
    if len(lines) != 2:
        return None
    git_dir, common = ((Path(p) if Path(p).is_absolute() else repo / p).resolve() for p in lines)
    if git_dir == common or common.name != ".git":
        return None
    return common.parent


def local_dir_refusal(value: str) -> str:
    """Why ``value`` can't be ``docs.localDir``, or ``""`` when it can: it must name a folder
    inside the repo, so an absolute path, a drive, or a ``..`` that climbs out is refused. A
    Windows drive or share (``C:/x``, ``\\\\host\\share``) is refused on every OS, since one config
    can be read on both."""
    if not value:
        return ""
    posix = value.replace("\\", "/")
    if PurePosixPath(posix).is_absolute() or PureWindowsPath(value).drive \
            or PureWindowsPath(value).is_absolute() or Path(value).is_absolute():
        return "an absolute path; docs.localDir is a folder inside the repo"
    depth = 0
    for part in PurePosixPath(posix).parts:
        depth += -1 if part == ".." else (0 if part == "." else 1)
        if depth < 0:
            return "climbs out of the repo with '..'; docs.localDir is a folder inside the repo"
    if depth == 0:
        return "names the repo root itself; docs.localDir is a folder inside the repo"
    return ""


@dataclass
class DocsRoot:
    """Where specs and ADRs live, and why. ``root`` is what ``spec.dir`` and ``adr.dir`` are
    relative to: the repo root (committed docs) or the local folder (``local``)."""

    repo: Path                   # the checkout the script runs in
    checkout: Path               # the checkout holding the folder: ``repo``, or the main checkout
    root: Path
    local: bool
    value: str = ""              # docs.localDir, normalised; "" means committed
    source: str = ""             # the config that set it, as shown
    overridden: list[str] = field(default_factory=list)

    def spec_dir(self, config: dict, override: str | None = None) -> Path:
        return self.root / (override or cfg(config, "spec.dir", "docs/specs"))

    def adr_dir(self, config: dict, override: str | None = None) -> Path:
        return self.root / (override or cfg(config, "adr.dir", "docs/adr"))

    def show(self, path: Path) -> str:
        """A path for output: repo-relative, or ``main checkout <path>`` in a linked worktree."""
        if self.checkout != self.repo:
            try:
                inside = Path(path).resolve().relative_to(self.checkout.resolve()).as_posix()
                return f"main checkout {inside}"
            except ValueError:
                pass
        return rel(path, self.repo)

    def describe(self) -> str:
        """One line: where docs go and which config said so."""
        if not self.local:
            return "specs and ADRs are committed in the repo (docs.localDir is not set)"
        line = (f"specs and ADRs are local, under {self.show(self.root)} (docs.localDir "
                f"{self.value!r}, from {self.source})")
        if self.overridden:
            line += "; it overrides " + ", ".join(self.overridden)
        return line


def docs_root(repo: Path, explicit: str | None = None, log=None) -> DocsRoot:
    """Resolve ``docs.localDir`` (see the module docstring). ``log`` is a :class:`RunLog` or
    ``None``; each config read and the choice are logged, never any other key's value."""
    log = log or (lambda _msg: None)
    main = main_checkout(repo)
    main_own = main / ".copilot" / "zethus.config.json" if main is not None else None

    def shown(path: Path) -> str:
        return f"main checkout {rel(path, main)}" if path == main_own else rel(path, repo)

    found: list[tuple[str, str]] = []
    for path in personal_config_candidates(repo, explicit, main):
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            log(f"docs root: config {shown(path)}: unreadable, skipped ({type(exc).__name__})")
            continue
        value = cfg(data, LOCAL_DOCS_KEY) if isinstance(data, dict) else None
        if value is None:
            continue
        if not isinstance(value, str):
            log(f"docs root: config {shown(path)}: {LOCAL_DOCS_KEY} is not a string, ignored")
            continue
        found.append((value.strip(), shown(path)))
        log(f"docs root: config {shown(path)}: {LOCAL_DOCS_KEY} = {value.strip()!r}")
    if not found or not found[0][0]:
        source = found[0][1] if found else ""
        log(f"docs root: committed (repo root){', set empty by ' + source if source else ''}")
        return DocsRoot(repo, repo, repo, False, "", source,
                        [f"{w} = {v!r}" for v, w in found[1:]])
    value, source = found[0]
    why = local_dir_refusal(value)
    if why:
        log(f"docs root: refused {value!r} from {source}: {why}")
        raise UsageError(f"{LOCAL_DOCS_KEY} {value!r} (from {source}) is {why}. Set it to a path "
                         "relative to the repo root, such as .copilot/zethus")
    value = posixpath.normpath(value.replace("\\", "/"))
    checkout = main if main is not None else repo
    result = DocsRoot(repo, checkout, checkout / value, True, value, source,
                      [f"{w} = {v!r}" for v, w in found[1:]])
    log(f"docs root: local {result.show(result.root)} from {source}"
        + (" (main checkout's folder, from a linked worktree)" if main is not None else "")
        + (f"; overrides {', '.join(result.overridden)}" if result.overridden else ""))
    return result


def ignored_paths(checkout: Path, paths: list[str]) -> set[str] | None:
    """Which of ``paths`` (relative to ``checkout``, POSIX) git ignores; ``None`` when git can't
    say (no git, not a work tree). Tracked files are never ignored, as git itself has it."""
    if not paths:
        return set()
    try:
        proc = subprocess.run(["git", "-C", str(checkout), "check-ignore", "-z", "--stdin"],
                              input="\0".join(paths) + "\0", capture_output=True, text=True,
                              encoding="utf-8", errors="replace")
    except (FileNotFoundError, OSError):
        return None
    if proc.returncode not in (0, 1):
        return None
    return {p for p in proc.stdout.split("\0") if p}


def exclude_file(checkout: Path) -> Path:
    """The clone's private exclude file, ``git rev-parse --git-path info/exclude``: the same file
    for every worktree of a clone."""
    proc = git(checkout, "rev-parse", "--git-path", "info/exclude")
    if proc is None or proc.returncode != 0 or not proc.stdout.strip():
        return checkout / ".git" / "info" / "exclude"
    path = Path(proc.stdout.strip())
    return path if path.is_absolute() else checkout / path


def exclude_line(where: DocsRoot) -> str:
    """The line that keeps the local docs folder out of git: anchored, directory-only."""
    return f"/{where.value}/"


def require_ignored(where: DocsRoot, target: Path) -> None:
    """Refuse to write a local doc git would see. In committed mode there is nothing to check.

    A path the folder holds is asked of git directly (``check-ignore``), not inferred from the
    exclude file, so a ``.gitignore`` or a global excludes file counts too. Raises
    :class:`UsageError` naming the exclude file and the line to add.
    """
    if not where.local:
        return
    try:
        inside = Path(os.path.abspath(target)).relative_to(
            Path(os.path.abspath(where.checkout))).as_posix()
    except ValueError:
        raise UsageError(f"{target.name} is outside the checkout that holds the local docs folder")
    ignored = ignored_paths(where.checkout, [inside])
    if ignored is None:
        raise UsageError("git can't say whether the local docs folder is ignored, so nothing is "
                         "written there: run this inside the repo's checkout")
    if inside not in ignored:
        raise UsageError(
            f"{where.show(target)} would be seen by git: the local docs folder {where.value!r} is "
            f"not ignored. Add the line {exclude_line(where)} to "
            f"{rel(exclude_file(where.checkout), where.checkout)} (run docs-location.py --exclude, "
            "which does that and nothing else), then re-run. Nothing written.")


def where_line(where: DocsRoot, path: Path) -> str:
    """How a writer names what it wrote: the path, and ``(local, not tracked)`` in local mode."""
    return where.show(path) + (" (local, not tracked)" if where.local else "")


def ensure_local_repo(where: DocsRoot, log=None) -> str:
    """Make the local docs folder a git repo of its own, with no remote (``docs/local-docs.md``,
    question 5): it then keeps history and survives ``git clean -fdx``. Returns what happened, as
    one line, or ``""`` in committed mode. Never raises: history is a backup, not a gate."""
    log = log or (lambda _msg: None)
    if not where.local:
        return ""
    if (where.root / ".git").exists():
        return "the local docs folder is already a git repo of its own"
    try:
        where.root.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        log(f"local docs repo: could not create {where.show(where.root)} ({exc})")
        return f"the local docs folder could not be created ({exc.strerror or exc})"
    proc = git(where.root, "init", "-q")
    if proc is None or proc.returncode != 0:
        why = "git is not available" if proc is None else (proc.stderr.strip() or "git init failed")
        log(f"local docs repo: git init failed in {where.show(where.root)}: {why}")
        return f"the local docs folder is not a git repo: {why}"
    log(f"local docs repo: git init in {where.show(where.root)} (no remote)")
    return (f"made {where.show(where.root)} a git repo of its own, with no remote, so it keeps "
            "history and survives git clean -fdx")


def commit_local(where: DocsRoot, paths: list[Path] | None, message: str, log=None) -> str:
    """Commit ``paths`` (``None``: everything) in the local docs repo; return one line saying what
    happened, or ``""`` when there is no local repo. Fail-open: a commit that can't be made is
    reported, never raised, since the doc itself is already written.

    The commit uses the person's git identity. Where git has none (a fresh machine), it falls back
    to ``Zethus`` with an empty email rather than failing: the repo has no remote, so nothing
    published carries it.
    """
    log = log or (lambda _msg: None)
    if not where.local or not (where.root / ".git").exists():
        return ""
    names = (["-A"] if paths is None else
             ["--", *(Path(os.path.abspath(p)).relative_to(Path(os.path.abspath(where.root)))
                      .as_posix() for p in paths)])
    add = git(where.root, "add", *names)
    if add is None or add.returncode != 0:
        why = "git is not available" if add is None else add.stderr.strip()
        log(f"local docs repo: git add failed: {why}")
        return f"not committed in the local docs repo: {why}"
    staged = git(where.root, "diff", "--cached", "--quiet")
    if staged is not None and staged.returncode == 0:
        log("local docs repo: nothing to commit")
        return "the local docs repo had nothing new to commit"
    ident: list[str] = []
    for key, fallback in (("user.name", "Zethus"), ("user.email", "")):
        got = git(where.root, "config", "--get", key)
        if got is None or got.returncode != 0 or not got.stdout.strip():
            ident += ["-c", f"{key}={fallback}"]
    proc = git(where.root, *ident, "commit", "-q", "-m", message)
    if proc is None or proc.returncode != 0:
        why = "git is not available" if proc is None else (proc.stderr.strip().splitlines()
                                                          or ["git commit failed"])[-1]
        log(f"local docs repo: commit failed: {why}")
        return f"not committed in the local docs repo: {why}"
    head = git(where.root, "rev-parse", "--short", "HEAD")
    sha = head.stdout.strip() if head is not None and head.returncode == 0 else "?"
    log(f"local docs repo: committed {sha}: {message}")
    return f"committed in the local docs repo ({sha})"


HLA_HINT_RE = re.compile(r"high[- ]level architecture|^\s*(?:default stored-procedure disposition"
                         r"|auth strategy)\s*:", re.I | re.M)


def hla_candidates(repo: Path, limit: int = 5) -> list[str]:
    """Tracked docs that look like a target HLA: its title, one of its required lines, or "hla" in
    the file name. An HLA check lists these so the agent finds the document itself before it asks.
    """
    proc = git(repo, "ls-files", "--", "*.md", "*.txt", "*.adoc")
    if proc is None or proc.returncode != 0:
        return []
    found = []
    for name in proc.stdout.splitlines():
        path = repo / name
        try:
            if path.stat().st_size > 1_000_000:
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if "hla" in path.stem.lower() or HLA_HINT_RE.search(text):
            found.append(name)
            if len(found) == limit:
                break
    return found


def hla_lookup(repo: Path, problem: str) -> str:
    """The next step when the configured HLA is missing: look in the repo first, then ask."""
    found = hla_candidates(repo)
    if found:
        return (f"{problem} The repo has HLA-looking docs: {', '.join(found)}. Read them; if one "
                "is the target HLA, set modernization.hlaDoc to it (or pass --hla) and re-run. Ask "
                "the person only if none of them is.")
    return (f"{problem} No tracked doc looks like an HLA (searched *.md, *.txt and *.adoc for "
            "'High-Level Architecture' and the required lines), so ask the person where it is, "
            "with the question tool. Not assuming a default.")


def write_new(path: Path, text: str) -> None:
    """Create ``path``; refuse to overwrite. Newlines are always LF."""
    if path.exists():
        raise UsageError(f"refusing to overwrite existing file: {path.name}")
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "x", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
