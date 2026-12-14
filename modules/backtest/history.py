"""Read bounded first-parent sequences from local immutable Git objects.

No checkout, archive expansion, pathspec interpretation, author metadata or
commit messages. A single raw diff stream includes merges against parent one
and commits that leave all supported sources unchanged.
"""

from __future__ import annotations

import hashlib
import re
import subprocess
from collections.abc import Iterator
from pathlib import Path, PurePosixPath

from modules.config import SUPPORTED_EXTENSIONS, git_command_prefix
from modules.evolution.bodies import read_blobs
from modules.inventory import JAVASCRIPT_DIALECT_CONFIG_NAMES as CONFIG
from modules.local_source import local_git_environment
from modules.revision_source import (
    ResolvedRevision,
    RevisionUnavailable,
    _is_revision_repository,
    _is_shallow,
    _resolve_one,
    _run_git,
    first_parent_revisions,
    resolve_revision_pair,
    revision_metadata,
)
from modules.source_frontend import GRAMMAR_IDENTITIES

from .settings import MAX_STEPS

MAX_ENTRIES = 1_000_000
PARSER_PACKAGES = tuple(
    sorted({"tree-sitter", *(package for _, package in GRAMMAR_IDENTITIES.values())})
)


def valid_path(path):
    if not isinstance(path, str) or not path or "\\" in path or "\0" in path:
        return False
    return (
        not path.startswith("/")
        and not re.match("^[a-zA-Z]:", path)
        and all(part not in ("", ".", "..") for part in path.split("/"))
    )


def selected(path, include, exclude):
    def under(roots):
        return any(path == r or path.startswith(r + "/") for r in roots)

    return (not include or under(include)) and not under(exclude)


def _path(raw: bytes) -> str:
    try:
        p = raw.decode("utf-8")
    except UnicodeError as exc:
        raise RevisionUnavailable("non_utf8_git_path") from exc
    if not valid_path(p):
        raise RevisionUnavailable("unsupported_git_path")
    return p


def _resolve(repo, base, head, limit, timeout):
    if not head.strip() or base is not None and not base.strip():
        raise ValueError("Provide nonempty Git references")
    if type(limit) is not int or not 1 <= limit <= MAX_STEPS:
        raise ValueError(f"History limit must be between 1 and {MAX_STEPS} transitions")
    if base is not None:
        pair = resolve_revision_pair(repo, base, head, timeout=timeout, inspect_worktree=False)
        return first_parent_revisions(
            pair, max_steps=limit, timeout=timeout
        ), pair.shallow_repository
    if not repo.is_dir() or not _is_revision_repository(repo, timeout):
        raise RevisionUnavailable("source_not_git_repository")
    shallow = _is_shallow(repo, timeout)
    end = _resolve_one(repo, head, "head", shallow=shallow, timeout=timeout)
    raw = _run_git(
        repo,
        ["rev-list", "--first-parent", f"--max-count={limit + 1}", end.sha, "--"],
        timeout=timeout,
        check=True,
    ).stdout
    ids = raw.decode("ascii", "replace").splitlines()
    if (
        not ids
        or ids[0] != end.sha
        or len(ids) != len(set(ids))
        or any(len(s) != len(end.sha) or not re.fullmatch("[0-9a-f]+", s) for s in ids)
    ):
        raise RevisionUnavailable("history_unavailable")
    return tuple(ResolvedRevision("revision", s, s) for s in reversed(ids)), shallow


def _tracked(path, include, exclude):
    p = PurePosixPath(path)
    return p.name.lower() in CONFIG or (
        p.suffix.lower() in SUPPORTED_EXTENSIONS and selected(path, include, exclude)
    )


def _file_kind(mode):
    # Inventory scope distinguishes links and submodules. Ordinary permission
    # bits never affect eligibility, file measurements or body fingerprints.
    return {"120000": "symlink", "160000": "submodule"}.get(mode, "file")


def _tree(repo, sha, include, exclude, timeout):
    raw = _run_git(repo, ["ls-tree", "-r", "-z", sha, "--"], timeout=timeout, check=True).stdout
    entries = {}
    for entry in raw.split(b"\0"):
        if not entry:
            continue
        meta, sep, path = entry.partition(b"\t")
        if not sep or len(meta.split()) != 3:
            raise RevisionUnavailable("invalid_tree_record")
        mode, _, oid = meta.decode("ascii").split()
        p = _path(path)
        if _tracked(p, include, exclude):
            if p in entries:
                raise RevisionUnavailable("duplicate_tree_path")
            entries[p] = _file_kind(mode), oid
            if len(entries) > MAX_ENTRIES:
                raise RevisionUnavailable("history_file_limit_exceeded")
    return entries


def _diffs(repo, ids, include, exclude, timeout):
    if len(ids) == 1:
        return []
    raw = _run_git(
        repo,
        [
            "log",
            "--first-parent",
            "--diff-merges=first-parent",
            "--no-renames",
            "--no-abbrev",
            "--no-color",
            "--no-decorate",
            "--no-notes",
            "--no-show-signature",
            "--no-ext-diff",
            "--no-textconv",
            "--raw",
            "-z",
            "--format=@@%H",
            ids[0] + ".." + ids[-1],
            "--",
        ],
        timeout=timeout,
        check=True,
    ).stdout
    updates = []
    deleted, added = {}, {}

    def finish_commit():
        # A unique, unchanged file crossing an explicit scope boundary is
        # stronger evidence than mere absence. Retain only the in-scope name.
        if not updates:
            return
        _, entering, leaving = updates[-1]
        for oid in deleted.keys() & added.keys():
            old_path, new_path = deleted[oid], added[oid]
            if old_path is None or new_path is None:
                continue
            before = selected(old_path, include, exclude)
            after = selected(new_path, include, exclude)
            if before != after:
                path = old_path if before else new_path
                if PurePosixPath(path).suffix.lower() in SUPPORTED_EXTENSIONS:
                    (leaving if before else entering).append(path)
        deleted.clear()
        added.clear()

    tokens = iter(raw.split(b"\0"))
    for entry in tokens:
        entry = entry.lstrip(b"\r\n")
        if not entry:
            continue
        if entry.startswith(b"@@"):
            if len(updates) >= len(ids) - 1 or entry[2:] != ids[-1 - len(updates)].encode("ascii"):
                raise RevisionUnavailable("inconsistent_history_diff")
            finish_commit()
            updates.append(({}, [], []))
            continue
        if not updates or not entry.startswith(b":") or len(entry.split()) != 5:
            raise RevisionUnavailable("invalid_history_diff")
        a, b, old, new, action = entry[1:].decode("ascii").split()
        p = _path(next(tokens, b""))
        if action not in ("M", "A", "D", "T") or p in updates[-1][0]:
            raise RevisionUnavailable("invalid_history_change")
        if include or exclude:
            if action == "D" and _file_kind(a) == "file":
                deleted[old] = p if old not in deleted else None
            if action == "A" and _file_kind(b) == "file":
                added[new] = p if new not in added else None
        if _tracked(p, include, exclude):
            previous = None if action == "A" else (_file_kind(a), old)
            current = None if action == "D" else (_file_kind(b), new)
            if previous != current:
                updates[-1][0][p] = previous, current
    finish_commit()
    if len(updates) != len(ids) - 1:
        raise RevisionUnavailable("history_diff_incomplete")
    return list(reversed(updates))


def timeline(repo, base, head, limit, include, exclude, timeout):
    revisions, shallow = _resolve(repo, base, head, limit, timeout)
    metadata = revision_metadata(repo, revisions, timeout=timeout)
    ids = [r.sha for r in revisions]
    commits = [
        {"commit_sha": sha, **metadata[sha], "scope_entries": [], "scope_exits": []} for sha in ids
    ]
    state = _tree(repo, ids[0], include, exclude, timeout)
    changes = [state.copy()]
    items = len(state)
    for i, (patch, entering, leaving) in enumerate(_diffs(repo, ids, include, exclude, timeout)):
        if commits[i + 1]["first_parent_sha"] != ids[i]:
            raise RevisionUnavailable("first_parent_chain_inconsistent")
        commits[i + 1].update(scope_entries=sorted(entering), scope_exits=sorted(leaving))
        changes.append({})
        for path, (old, new) in patch.items():
            if state.pop(path, None) != old:
                raise RevisionUnavailable("inconsistent_tree_change")
            if new is not None:
                state[path] = new
            changes[-1][path] = new
        items += len(patch)
        if items > MAX_ENTRIES:
            raise RevisionUnavailable("history_file_limit_exceeded")
    if len(ids) > 1 and _tree(repo, ids[-1], include, exclude, timeout) != state:
        raise RevisionUnavailable("final_tree_inconsistent")
    return commits, changes, shallow


def object_sizes(repo: Path, objects: set[str], timeout: int) -> dict[str, int]:
    """Bound each read before requesting bytes from the object database."""
    sizes = {}
    ids = sorted(objects)
    for start in range(0, len(ids), 8192):
        chunk = ids[start : start + 8192]
        if any(not re.fullmatch("[0-9a-f]{40}|[0-9a-f]{64}", oid) for oid in chunk):
            raise RevisionUnavailable("invalid_blob_id")
        try:
            result = subprocess.run(
                [*git_command_prefix(), "-C", str(repo), "cat-file", "--batch-check"],
                input="".join(oid + "\n" for oid in chunk).encode("ascii"),
                capture_output=True,
                check=True,
                timeout=timeout,
                env=local_git_environment(),
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise RevisionUnavailable("git_blob_inventory_unavailable") from exc
        lines = result.stdout.splitlines()
        if len(lines) != len(chunk):
            raise RevisionUnavailable("git_blob_inventory_incomplete")
        for oid, line in zip(chunk, lines, strict=True):
            fields = line.split()
            if len(fields) != 3 or fields[:2] != [oid.encode(), b"blob"] or not fields[2].isdigit():
                raise RevisionUnavailable("git_blob_unavailable")
            sizes[oid] = int(fields[2])
    return sizes


def verified_blobs(repo: Path, sizes: dict[str, int], timeout: int) -> Iterator[tuple[str, bytes]]:
    pending = set(sizes)
    for oid, raw in read_blobs(repo, sizes, timeout):
        digest = hashlib.new("sha1" if len(oid) == 40 else "sha256", usedforsecurity=False)
        digest.update(f"blob {len(raw)}\0".encode("ascii"))
        digest.update(raw)
        if oid not in pending or sizes[oid] != len(raw) or digest.hexdigest() != oid:
            raise RevisionUnavailable("inconsistent_git_blob")
        pending.remove(oid)
        yield oid, raw
    if pending:
        raise RevisionUnavailable("git_blob_unavailable")
