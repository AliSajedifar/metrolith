"""Local source acquisition: exact revisions, worktree snapshots, plain directories.

Every mode materializes a **Metrolith-controlled snapshot** and measures that.
Nothing parses files that remain live and mutable under the user's editor, and
nothing writes to the user's repository.

A committed snapshot reads the tree and verifies each selected Git blob. This avoids
writing worktree metadata in the source and keeps export-ignore, export-subst
and checkout filters from changing what a recorded commit means.

For :data:`SourceMode.LOCAL_WORKTREE_SNAPSHOT` Metrolith copies the selected
files and then analyzes and hashes **the copy it captured**. It does not claim
that copy is an atomic point-in-time image of the filesystem: files can change
while the copy proceeds, and no ordinary filesystem API prevents that. The
honest statement — and the one made in the artifact — is that Metrolith analyzed
the snapshot it materialized, and ``analysis_scope_hash`` describes exactly that
snapshot.

Default scope for a worktree snapshot
=====================================

Tracked files, **plus** untracked files that Git is not ignoring, then the
normal Metrolith exclusion policy on top. Git-ignored content is excluded by
default, because otherwise merely having built the project locally would drag
``node_modules/``, ``dist/``, ``.venv/`` and every build cache into the
measurement — producing numbers that describe the developer's machine rather
than the software.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
import threading
from contextlib import contextmanager
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import Callable, Iterator

from modules.config import DEFAULT_GIT_TIMEOUT_SECONDS
from modules.vocabularies import SourceMode, WorkingTreeState


class LocalSourceError(RuntimeError):
    """A local source could not be prepared. Never a partial snapshot."""


@dataclass(frozen=True)
class LocalSnapshot:
    """A materialized, Metrolith-controlled copy of a local source."""

    path: Path
    source_mode: SourceMode
    working_tree_state: WorkingTreeState
    #: Commit analyzed, when the mode is an exact revision.
    analyzed_commit_sha: str | None = None
    resolved_ref: str | None = None
    #: Evidence about the working tree, for provenance.
    tracked_file_count: int = 0
    untracked_included_count: int = 0
    modified_tracked_count: int = 0
    ignored_excluded: bool = True
    #: Internal inventory authority, never serialized as a new artifact.
    git_entries: dict[str, tuple[str, str]] | None = None
    native_links: dict[str, str | None] = field(default_factory=dict)

    @property
    def inventory_options(self) -> dict:
        return {
            "git_entries": self.git_entries,
            "native_links": self.native_links,
            "directory_snapshot": self.source_mode is SourceMode.LOCAL_DIRECTORY_SNAPSHOT,
            "committed_tree": self.source_mode is SourceMode.LOCAL_GIT_REVISION,
        }


def local_git_environment() -> dict[str, str]:
    """Bind local reads to the requested repository and original Git objects.

    An invocation from a hook may have inherited the caller's repository,
    index or object store. A local replacement ref can otherwise make the
    same recorded SHA denote different bytes on two machines.
    """
    env = dict(os.environ)
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE",
                "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES",
                "GIT_SHALLOW_FILE", "GIT_NAMESPACE", "GIT_PREFIX"):
        env.pop(key, None)
    env.update(GIT_NO_LAZY_FETCH="1", GIT_OPTIONAL_LOCKS="0", GIT_NO_REPLACE_OBJECTS="1", LC_ALL="C")
    return env


def _git(arguments: list[str], cwd: Path, *, timeout: int):
    from modules.config import git_command_prefix

    try:
        return subprocess.run(
            [*git_command_prefix(), "-C", str(cwd), *arguments],
            env=local_git_environment(),
            check=True,
            capture_output=True,
            encoding="utf-8",
            errors="backslashreplace",
            timeout=timeout,
        )
    except subprocess.CalledProcessError as exc:
        detail = exc.stderr if isinstance(exc.stderr, str) else ""
        raise LocalSourceError(
            f"git {' '.join(arguments[:2])} failed in {cwd}: {detail.strip()[:300]}"
        ) from exc
    except (OSError, subprocess.SubprocessError) as exc:
        raise LocalSourceError(f"git is unusable: {exc}") from exc


def is_plain_directory(path: Path) -> bool:
    """Prove that a local directory can be captured without Git.

    An ancestor may own the worktree and a linked worktree may have a .git
    *file*. Unreadable metadata is inconclusive, so Git must decide it.
    """
    def present(candidate: Path) -> bool:
        try:
            candidate.lstat()
        except FileNotFoundError:
            return False
        return True

    root = Path(path).resolve()
    if not root.is_dir():
        return False
    try:
        for directory in (root, *root.parents):
            if directory.name.casefold() == ".git" or present(directory / ".git"):
                return False
            if present(directory / "HEAD") and present(directory / "objects"):
                return False
    except OSError:
        return False
    return True


def _repository_kind(path: Path, *, timeout: int = DEFAULT_GIT_TIMEOUT_SECONDS) -> str:
    if is_plain_directory(path):
        return "directory"
    result = _git(
        ["rev-parse", "--is-inside-work-tree", "--is-bare-repository"], path, timeout=timeout,
    )
    match result.stdout.splitlines():
        case ["true", "false"]:
            return "worktree"
        case ["false", "true"]:
            return "bare"
        case _:
            raise LocalSourceError("choose a Git worktree or a bare repository with --revision")


def is_git_repository(path: Path, *, timeout: int = DEFAULT_GIT_TIMEOUT_SECONDS) -> bool:
    return _repository_kind(path, timeout=timeout) == "worktree"


def classify_local_source(
    path: Path, *, revision: str | None, timeout: int = DEFAULT_GIT_TIMEOUT_SECONDS,
) -> SourceMode:
    """Decide the source mode from the path and what was asked for."""
    resolved = Path(path).resolve()
    if not resolved.is_dir():
        raise LocalSourceError(f"not a directory: {resolved}")
    kind = _repository_kind(resolved, timeout=timeout)
    if revision is not None:
        if not revision.strip():
            raise LocalSourceError("--revision must name a commit")
        if kind == "directory":
            raise LocalSourceError(
                f"--revision was requested but {resolved} is not a Git repository"
            )
        return SourceMode.LOCAL_GIT_REVISION
    if kind == "bare":
        raise LocalSourceError("a bare repository has no working tree. Supply --revision")
    if kind == "directory":
        return SourceMode.LOCAL_DIRECTORY_SNAPSHOT
    return SourceMode.LOCAL_WORKTREE_SNAPSHOT


def _resolve_revision(repository: Path, revision: str, *, timeout: int) -> tuple[str, str]:
    try:
        sha = _git(
            ["rev-parse", "--verify", "--end-of-options", f"{revision}^{{commit}}"],
            repository, timeout=timeout,
        ).stdout.strip()
    except LocalSourceError as exc:
        raise LocalSourceError(f"revision {revision!r} could not be resolved: {exc}") from exc
    if not re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", sha):
        raise LocalSourceError(f"revision could not be resolved: {revision}")
    return sha, revision


def _write_blob(stream, target: Path, oid: str) -> None:
    """Verify one cat-file frame while copying it with bounded memory."""
    header = stream.readline(128).split()
    if (
        len(header) != 3 or header[:2] != [oid.encode("ascii"), b"blob"]
        or not header[2].isdigit()
    ):
        raise LocalSourceError(f"Git blob {oid} is missing or malformed")
    size = int(header[2])
    digest = hashlib.new("sha1" if len(oid) == 40 else "sha256", usedforsecurity=False)
    digest.update(f"blob {size}\0".encode("ascii"))
    remaining = size
    # Exclusive creation also rejects two names that alias on this filesystem.
    with target.open("xb") as output:
        while remaining:
            block = stream.read(min(remaining, 1024 * 1024))
            if not block:
                raise LocalSourceError(f"Git blob {oid} is truncated")
            output.write(block)
            digest.update(block)
            remaining -= len(block)
    if stream.read(1) != b"\n" or digest.hexdigest() != oid:
        raise LocalSourceError(f"Git blob {oid} does not match the recorded tree")


def _revision_parent(
    parent: str, destination: Path, visible: dict[str, bool], nested: set[str], policy,
) -> None:
    """Create each visible directory once and retain the first pruned boundary."""
    from modules.inventory import _pruned_directory_reason

    pending = []
    while parent not in visible:
        pending.append(parent)
        parent = parent.rpartition("/")[0]
    keep = visible[parent]
    for relative in reversed(pending):
        if keep:
            target = destination / relative
            # Exclusive creation catches directory aliases on case-folding disks.
            target.mkdir()
            if relative in nested:
                (target / ".hg").touch()
                keep = False
            else:
                keep = _pruned_directory_reason(Path(relative), policy) is None
        visible[relative] = keep


def _materialize_revision(
    repository: Path, entries: dict[str, tuple[str, str]], destination: Path, config
) -> None:
    """Read the actual tree objects without archive attributes or checkout filters.

    The request stream is a temporary file so large trees cannot deadlock on
    two full pipes. Only one chunk of blob data is needed at a time. Git links
    become inert file content and submodules remain empty directory markers.
    """
    from modules.config import git_command_prefix

    targets = []
    visible = {"": True}
    # Inventory gives nested repositories precedence over exclusion rules.
    # Preserve this evidence without materializing the nested files.
    marker = re.compile(r"/\.hg(?:/|$)", re.IGNORECASE if os.name == "nt" else 0)
    nested = {name[:match.start()] for name in entries if (match := marker.search(name))}
    try:
        with tempfile.TemporaryFile(dir=destination.parent) as requests:
            for relative, (mode, oid) in entries.items():
                parts = relative.split("/")
                if (
                    Path(relative).anchor or any(p in {"", ".", ".."} for p in parts)
                    or any(p.casefold() == ".git" for p in parts)
                    or (os.name == "nt" and ("\\" in relative or os.path.isreserved(relative)))
                    or not re.fullmatch(r"[a-f0-9]{40}(?:[a-f0-9]{24})?", oid)
                ):
                    raise LocalSourceError(f"unrepresentable Git tree entry: {relative!r}")
                parent = relative.rpartition("/")[0]
                if parent not in visible:
                    _revision_parent(parent, destination, visible, nested, config.exclusion_policy)
                if not visible[parent]:
                    continue
                target = destination / relative
                if mode == "160000":
                    target.mkdir()
                else:
                    # ls-tree identifies every other leaf as a blob. Keep
                    # the original mode as evidence without making local
                    # files executable or creating native symlinks.
                    requests.write(oid.encode("ascii") + b"\n")
                    targets.append((target, oid))
            if not targets:
                return
            requests.seek(0)
            with subprocess.Popen(
                [*git_command_prefix(), "-C", str(repository), "cat-file", "--batch"],
                stdin=requests, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                env=local_git_environment(),
            ) as process:
                timer = threading.Timer(config.git_timeout_seconds, process.kill)
                timer.daemon = True
                timer.start()
                try:
                    for target, oid in targets:
                        _write_blob(process.stdout, target, oid)
                    if process.stdout.read(1) or process.wait():
                        raise LocalSourceError("Git revision object stream did not finish cleanly")
                finally:
                    timer.cancel()
                    if process.poll() is None:
                        process.kill()
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise LocalSourceError(f"revision tree could not be materialized: {exc}") from exc


def _inspect(arguments: list[str], cwd: Path, *, timeout: int) -> list[str]:
    """Read NUL-delimited Git records using the repository's own configuration.

    `git_command_prefix()` forces `core.eol=lf` and `core.autocrlf=false` so
    that materialized bytes are identical on every platform. Applying those
    overrides to an *inspection* is wrong: on a repository whose own config
    differs, `git diff` then reports every file as modified and a pristine
    checkout looks dirty. State queries must observe the repository as the
    user's own Git sees it.
    """
    try:
        completed = subprocess.run(
            ["git", "-C", str(cwd), *arguments],
            env=local_git_environment(),
            check=True,
            capture_output=True,
            timeout=timeout,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        detail = getattr(exc, "stderr", None) or str(exc)
        if isinstance(detail, bytes):
            detail = detail.decode("utf-8", errors="backslashreplace")
        raise LocalSourceError(
            f"git {' '.join(arguments[:2])} enumeration failed: {str(detail).strip()[:300]}"
        ) from exc
    stdout = completed.stdout
    if not isinstance(stdout, bytes):
        raise LocalSourceError("git enumeration returned non-binary path data")
    return [
        value
        for value in stdout.decode("utf-8", errors="surrogateescape").split("\0")
        if value
    ]


def _git_entries(
    repository: Path, revision: str | None = None, *, timeout: int,
) -> dict[str, tuple[str, str]]:
    arguments = ["ls-tree", "-r", "-z", revision] if revision else ["ls-files", "--stage", "-z"]
    entries = {}
    for entry in _inspect(arguments, repository, timeout=timeout):
        try:
            metadata, path = entry.split("\t", 1)
            parts = metadata.split()
            mode, oid = parts[0], parts[2] if revision else parts[1]
            if revision and parts[1] != ("commit" if mode == "160000" else "blob"):
                raise LocalSourceError(f"unexpected Git object type at {path!r}")
            if not revision and parts[2] != "0":
                raise LocalSourceError(f"unmerged selected path: {path}")
            entries[path] = (mode, oid)
        except (ValueError, IndexError) as exc:
            raise LocalSourceError("git returned malformed file-kind enumeration") from exc
    return entries


def _worktree_files(
    repository: Path, *, tracked_only: bool, timeout: int,
) -> tuple[dict[str, tuple[str, str]], list[str], int, str | None]:
    """Collect path kinds, non-ignored files and scoped status, even on an unborn branch."""
    tracked = _git_entries(repository, timeout=timeout)
    untracked = [] if tracked_only else _inspect(
        ["ls-files", "--others", "--exclude-standard", "-z"],
        repository,
        timeout=timeout,
    )
    # A branch header exists even before the first commit or after staging
    # deletion of the last tracked file. Restrict changes to the chosen subtree.
    status = _inspect(
        ["status", "--porcelain=v2", "--branch", "-z", "--no-renames",
         "--untracked-files=no", "--", "."],
        repository, timeout=timeout,
    )
    prefix = "# branch.oid "
    branch = next((row.removeprefix(prefix) for row in status if row.startswith(prefix)), "")
    if branch != "(initial)" and not re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", branch):
        raise LocalSourceError("Git did not identify the working snapshot's HEAD")
    modified = sum(not row.startswith("# ") for row in status)
    return tracked, untracked, modified, None if branch == "(initial)" else branch


def _is_link(info: os.stat_result) -> bool:
    # On Windows, lstat already identifies junctions. Avoid opening the same
    # filesystem entry a second time for Path.is_junction().
    return stat.S_ISLNK(info.st_mode) or (
        os.name == "nt" and info.st_reparse_tag == stat.IO_REPARSE_TAG_MOUNT_POINT
    )


def _check_parents(source: Path, repository: Path) -> None:
    """Recheck the live path at the point of a read, even for known directories."""
    for parent in source.parents:
        if parent == repository:
            break
        info = parent.lstat()
        if _is_link(info) or not stat.S_ISDIR(info.st_mode):
            raise OSError("selected parent changed to a link or non-directory")


def _run_output_filter(source: Path, config) -> Callable[[str], bool]:
    """Keep local Runs out of plain and untracked input, including a Run in progress.

    Never discard an entire output root. Users may keep ordinary sources next
    to reports or set the output root to the project itself. Git-tracked paths
    and exact revisions bypass this filter.
    """
    roots = {source / "metrolith-output", config.output_root}
    prefixes = tuple(
        root.relative_to(source).as_posix() + "/" if root != source else ""
        for root in roots if root is not None and root.is_relative_to(source)
    )

    def metadata(path: Path) -> dict:
        try:
            _check_parents(path, source)
            info = path.lstat()
            if _is_link(info) or not stat.S_ISREG(info.st_mode):
                return {}
            with path.open("rb") as stream:
                # Only small lifecycle markers are needed for recognition.
                data = json.loads(stream.read(65536))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError, RecursionError):
            return {}

    @cache
    def run_id(prefix: str, name: str) -> str | None:
        match = re.fullmatch(r"\d{8}T\d{6}Z_n\d+_(?:[^/\\]+_)?([0-9a-f]{12})", name)
        if match:
            status = metadata(source / prefix / "runs" / name / "run_status.json")
            if status.get("run_id") == match[1] and isinstance(status.get("status"), str):
                return match[1]
        return None

    def is_output(relative: str) -> bool:
        for prefix in prefixes:
            if not relative.startswith(prefix):
                continue
            child = relative[len(prefix):]
            if child.startswith("runs/") and run_id(prefix, child[5:].partition("/")[0]):
                return True
            if child == "latest_run.json":
                pointer = metadata(source / relative)
                target = pointer.get("run_directory")
                if isinstance(target, str) and target.startswith("runs/"):
                    known = run_id(prefix, target[5:])
                    if known and pointer.get("run_id") == known:
                        return True
        return False

    return is_output


def _copy_selected(repository: Path, relatives: list[str], destination: Path) -> int:
    copied = 0
    created = {destination}
    for relative in relatives:
        source = repository / relative
        target = destination / relative
        try:
            # A later disappearance or change of kind cannot become an
            # intentional deletion. Cache only the private destination.
            _check_parents(source, repository)
            info = source.lstat()
            if _is_link(info) or not stat.S_ISREG(info.st_mode):
                raise OSError("selected file changed kind during preparation")
            if target.parent not in created:
                target.parent.mkdir(parents=True, exist_ok=True)
                created.add(target.parent)
            shutil.copy2(source, target, follow_symlinks=False)
            if _is_link(target.lstat()):
                raise OSError("selected file changed to a link during copying")
        except OSError as exc:
            raise LocalSourceError(
                f"selected file {relative!r} could not be copied: {type(exc).__name__}: {str(exc)[:300]}"
            ) from exc
        copied += 1
    return copied


def _select_files(source: Path, destination: Path, relatives, entries, config):
    """Freeze existence before copying, preserving excluded kinds without targets."""
    from modules.inventory import _pruned_directory_reason

    selected = []
    links = {}
    # Inspect policy and repository boundaries once per directory in this
    # selection. All copies independently check parents just before reading.
    parents: dict[Path, bool] = {Path("."): False}

    def excluded(parent: Path) -> bool:
        if parent in parents:
            return parents[parent]
        for relative_dir in (*reversed(parent.parents), parent):
            if relative_dir in parents:
                if parents[relative_dir]:
                    parents[parent] = True
                    return True
                continue
            original = source / relative_dir
            reason = _pruned_directory_reason(relative_dir, config.exclusion_policy)
            try:
                link = _is_link(original.lstat())
            except (FileNotFoundError, NotADirectoryError):
                # The last tracked file may have gone away, or an ancestor
                # may now be a file. Decide the selected path below.
                link = False
            # A link or submodule occupies one path. Let the selection of
            # that entry create its inert evidence, even if a tracked tree
            # has become a link or the indexed link now looks like a folder.
            if link or entries.get(relative_dir.as_posix(), (None, None))[0] in {"120000", "160000"}:
                parents[relative_dir] = parents[parent] = True
                return True
            nested = not reason and (
                (original / ".git").exists() or (original / ".hg").exists()
            )
            if reason or nested:
                target = destination / relative_dir
                target.mkdir(parents=True, exist_ok=True)
                if nested:
                    (target / ".git").touch()
                parents[relative_dir] = parents[parent] = True
                return True
            parents[relative_dir] = False
        return False

    for relative in relatives:
        path = source / relative
        mode = entries.get(relative, (None, None))[0]
        try:
            if excluded(Path(relative).parent):
                continue
            info = path.lstat()
        except (FileNotFoundError, NotADirectoryError):
            # POSIX reports ENOTDIR when a directory became a file. Windows
            # reports a missing child. Both remove the tracked descendant.
            if relative in entries:
                continue
            raise LocalSourceError(f"selected path {relative!r} disappeared before copying") from None
        except OSError as exc:
            raise LocalSourceError(f"selected path {relative!r} could not be inspected: {exc}") from exc
        target = destination / relative
        native_link = _is_link(info)
        if mode in {'120000', '160000'} or native_link:
            try:
                _check_parents(path, source)
            except OSError as exc:
                raise LocalSourceError(f"selected path {relative!r} changed: {exc}") from exc
            target.parent.mkdir(parents=True, exist_ok=True)
            if mode == '160000':
                target.mkdir(exist_ok=True)
            else:
                if native_link:
                    try:
                        link_target = os.readlink(path)
                    except OSError:
                        link_target = None
                    links[relative] = link_target
                    target.write_bytes(os.fsencode(link_target or ''))
                else:
                    # A checkout with core.symlinks=false stores the target
                    # as text. Never open a replacement directory or FIFO.
                    payload = b''
                    if stat.S_ISREG(info.st_mode):
                        try:
                            with path.open('rb') as handle:
                                payload = handle.read(4097)
                        except OSError:
                            pass
                    target.write_bytes(payload)
            continue
        if stat.S_ISREG(info.st_mode):
            selected.append(relative)
        elif stat.S_ISDIR(info.st_mode) and ((path / '.git').exists() or (path / '.hg').exists()):
            target.mkdir(parents=True, exist_ok=True)
            (target / '.git').touch()
    return selected, links


def _directory_files(source: Path, destination: Path, config) -> list[str]:
    from modules.inventory import _pruned_directory_reason

    paths = []
    is_output = _run_output_filter(source, config)
    def onerror(exc):
        name = os.path.relpath(exc.filename or source, source)
        raise LocalSourceError(f"directory enumeration failed at {name!r}: {str(exc)[:300]}") from exc
    for root, dirs, files in os.walk(source, onerror=onerror, followlinks=False):
        current = Path(root)
        for name in list(dirs):
            path = current / name
            relative = path.relative_to(source)
            if path == destination.parent or is_output(relative.as_posix()):
                dirs.remove(name)
                continue
            reason = _pruned_directory_reason(relative, config.exclusion_policy)
            if path.is_symlink() or path.is_junction():
                paths.append(relative.as_posix())
                dirs.remove(name)
            elif reason or (path / '.git').exists() or (path / '.hg').exists():
                (destination / relative).mkdir(parents=True, exist_ok=True)
                if not reason:
                    (destination / relative / '.git').touch()
                dirs.remove(name)
        for name in files:
            relative = (current / name).relative_to(source).as_posix()
            if name != "latest_run.json" or not is_output(relative):
                paths.append(relative)
    return paths


@contextmanager
def acquire_local_repository(spec, config, mode="latest", progress=None):
    """Local acquisition shaped exactly like remote acquisition.

    Yields the same ``AcquiredRepository`` the remote path yields, so
    ``analyze`` routes through the *same* canonical inventory, measurement and
    artifact machinery as batch execution. Duplicating the pipeline for local
    sources would create a second measurement path free to drift from the one
    the conformance corpus protects.
    """
    from modules.acquisition import AcquiredRepository, AcquisitionRecord
    from modules.run_artifacts import utc_now

    del mode
    if progress:
        progress("preparing local snapshot")

    with prepare_local_source(
        Path(spec.local_path),
        revision=spec.revision,
        tracked_only=spec.tracked_only,
        config=config,
    ) as snapshot:
        if progress:
            progress(f"local snapshot ready ({snapshot.source_mode.value})")
        # Symbolic revisions stay in resolved_ref. Preserve abbreviations only
        # when they are prefixes of the object Git actually resolved.
        requested = (spec.revision or "").lower()
        if not (
            re.fullmatch(r"[a-f0-9]{4,64}", requested)
            and (snapshot.analyzed_commit_sha or "").startswith(requested)
        ):
            requested = None
        record = AcquisitionRecord(
            # Nullable now: a local subject may have no origin at all. Identity
            # lives in `subject_key`, not here.
            repository_url=spec.url or None,
            repository_owner=spec.owner,
            repository_name=spec.repository_name,
            requested_commit_sha=requested,
            analyzed_commit_sha=snapshot.analyzed_commit_sha or "",
            resolved_ref=snapshot.resolved_ref or "",
            default_branch=None,
            acquisition_mode=snapshot.source_mode.value,
            cache_status="not_applicable",
            remote_checked=False,
            fetch_timestamp=None,
            checkout_timestamp=utc_now(),
            commit_verification_status=(
                "verified" if snapshot.source_mode.is_exact_revision
                else "not_applicable"
            ),
            fetch_method="local_snapshot",
            network_contacted=False,
        )
        yield AcquiredRepository(snapshot.path, record), snapshot


@contextmanager
def prepare_local_source(
    path: Path,
    *,
    revision: str | None = None,
    tracked_only: bool = False,
    config=None,
) -> Iterator[LocalSnapshot]:
    """Materialize a local source into Metrolith-controlled temporary storage."""
    source = Path(path).resolve()
    from modules.config import AnalysisConfig
    config = config or AnalysisConfig.from_env()
    timeout = config.git_timeout_seconds
    mode = classify_local_source(source, revision=revision, timeout=timeout)
    if tracked_only and mode is not SourceMode.LOCAL_WORKTREE_SNAPSHOT:
        raise LocalSourceError("--tracked-only requires a working tree without --revision")

    # Use the prepared workspace for large snapshots. Never create an
    # analysis worktree inside the source being enumerated.
    storage = config.temporary_directory
    if storage is not None and (storage.is_relative_to(source) or not storage.is_dir()):
        storage = None
    holder = tempfile.TemporaryDirectory(prefix="metrolith_local_", dir=storage)
    try:
        snapshot_root = Path(holder.name) / "snapshot"
        snapshot_root.mkdir(parents=True, exist_ok=True)

        if mode is SourceMode.LOCAL_DIRECTORY_SNAPSHOT:
            # Preserve directory-pruning evidence without copying excluded trees.
            relatives = _directory_files(source, snapshot_root, config)
            selected, links = _select_files(source, snapshot_root, relatives, {}, config)
            _copy_selected(source, selected, snapshot_root)
            yield LocalSnapshot(
                path=snapshot_root,
                source_mode=mode,
                working_tree_state=WorkingTreeState.NOT_APPLICABLE,
                native_links=links,
            )
            return

        if mode is SourceMode.LOCAL_GIT_REVISION:
            sha, ref = _resolve_revision(source, str(revision), timeout=timeout)
            entries = _git_entries(source, sha, timeout=timeout)
            _materialize_revision(source, entries, snapshot_root, config)
            yield LocalSnapshot(
                path=snapshot_root,
                source_mode=mode,
                working_tree_state=WorkingTreeState.COMMITTED_REVISION,
                analyzed_commit_sha=sha,
                resolved_ref=ref,
                git_entries=entries,
            )
            return

        # LOCAL_WORKTREE_SNAPSHOT
        tracked, untracked, modified, head = _worktree_files(
            source, tracked_only=tracked_only, timeout=timeout,
        )
        if untracked:
            is_output = _run_output_filter(source, config)
            untracked = [name for name in untracked if not is_output(name)]
        relatives = [*tracked, *untracked]
        selected, links = _select_files(source, snapshot_root, relatives, tracked, config)
        _copy_selected(source, selected, snapshot_root)

        included_untracked = len(untracked)
        dirty = bool(modified) or included_untracked > 0
        yield LocalSnapshot(
            path=snapshot_root,
            source_mode=mode,
            working_tree_state=(
                WorkingTreeState.DIRTY_WORKTREE if dirty
                else WorkingTreeState.CLEAN_WORKTREE
            ),
            analyzed_commit_sha=head or None,
            resolved_ref="HEAD" if head else None,
            tracked_file_count=len(tracked),
            untracked_included_count=included_untracked,
            modified_tracked_count=modified,
            ignored_excluded=True,
            git_entries=tracked,
            native_links=links,
        )
    finally:
        holder.cleanup()
