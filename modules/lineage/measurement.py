"""Create source-bound Lineage evidence from local, immutable Git objects."""

from __future__ import annotations

from pathlib import Path

from modules import backtest, evolution, sensitivity
from modules.backtest.evidence import from_evolution, validate_source
from modules.backtest.population import frames
from modules.backtest.settings import DEFAULT_MAX_STEPS
from modules.evolution.validation import same_json
from modules.sensitivity.analysis import evidence_hash

from .bindings import plan
from .events import check_repository, digest, import_files, keys, require, validate_imports
from .sites import capture, check_catalog

BRIDGES = (backtest.FORMAT, evolution.FORMAT, sensitivity.FORMAT)


def _upstream(document):
    kind = document.get("format")
    if kind == backtest.FORMAT:
        backtest.validate_document(document)
        history = document["source"]
    else:
        if kind == sensitivity.FORMAT:
            sensitivity.validate_document(document)
            document = document["source"]
        require(
            document.get("format") == evolution.FORMAT,
            "Use full-history Evolution, historical Sensitivity or Backtest evidence",
        )
        history = from_evolution(document)
    require(history.get("kind") in ("git_blobs", "evolution"), "Expected measured history")
    validate_source(history)
    return history


def _check_anchor(old, live):
    """Compare every revision and Python observation, allowing directory pruning."""
    reason = "The saved history does not agree with the local Git objects or metric contract"
    require(
        old["contracts"] == live["contracts"] and len(old["revisions"]) == len(live["revisions"]),
        reason,
    )
    if old["kind"] == "git_blobs":
        require(
            same_json(old["revisions"], live["revisions"])
            and same_json(old["files"], live["files"]),
            reason,
        )
        return

    # Evolution omits some pruned directories. No complete or failed Python
    # file can be added, removed or altered by this allowance.
    def python_rows(history, frame):
        return {
            path: {k: file[k] for k in ("git_object_id", "content_sha256", "status", "rows")}
            for path, index in frame.files.items()
            if path.lower().endswith(".py")
            and (file := history["files"][index])["status"] != "excluded"
        }

    seen = set()
    for i, (left, right) in enumerate(zip(frames(old), frames(live), strict=True)):
        a, b = old["revisions"][i], live["revisions"][i]
        require(all(a[k] == b[k] for k in ("commit_sha", "tree_sha", "first_parent_sha")), reason)
        if (id(left), id(right)) not in seen:
            require(same_json(python_rows(old, left), python_rows(live, right)), reason)
            seen.add((id(left), id(right)))


def measure(
    source,
    *,
    config,
    events,
    adapter="auto",
    tool_version=None,
    repository=None,
    base=None,
    head=None,
    max_steps=None,
    include=(),
    exclude=(),
    history_document=None,
    progress=None,
):
    """Use one transition by default. An explicit range may also include follow-up."""
    require(source is not None, "Site measurement requires a matching local Git repository")
    check_repository(repository)
    repo = Path(source).expanduser().resolve()
    upstream = None
    if history_document is not None:
        require(
            base is head is max_steps is None and not include and not exclude,
            "Imported history already fixes the revisions and path scope",
        )
        old = _upstream(history_document)
        base = old["revisions"][0]["commit_sha"]
        head = old["revisions"][-1]["commit_sha"]
        include, exclude = old["include"], old["exclude"]
        max_steps = max(1, len(old["revisions"]) - 1)
        upstream = {"format": history_document["format"], "sha256": evidence_hash(history_document)}
    if max_steps is None:
        max_steps = 1 if base is None else DEFAULT_MAX_STEPS
    history = backtest.measure(
        repo,
        config=config,
        base=base,
        head=head if head is not None else "HEAD",
        max_steps=max_steps,
        include=include,
        exclude=exclude,
        progress=progress,
    )
    if upstream:
        _check_anchor(old, history)
    commits = {r["commit_sha"] for r in history["revisions"][1:]}
    imports = import_files(events, commits, adapter=adapter, tool_version=tool_version)
    requests, _ = plan(history, imports, frames(history))
    if progress:
        progress(f"Binding Python decision sites in {len(requests)} file versions")
    catalog = capture(repo, history, requests, config.git_timeout_seconds)
    return {
        "kind": "lineage",
        "history": history,
        "upstream": upstream,
        "repository": repository,
        "inputs": imports,
        "syntax": catalog,
    }


def prepare(source):
    keys(source, "kind history upstream repository inputs syntax")
    history = source["history"]
    require(
        source["kind"] == "lineage" and history["kind"] == "git_blobs",
        "Expected Git-bound lineage evidence",
    )
    validate_source(history)
    check_repository(source["repository"])
    upstream = source["upstream"]
    if upstream is not None:
        keys(upstream, "format sha256")
        require(
            upstream["format"] in BRIDGES and digest(upstream["sha256"]),
            "Invalid upstream evidence",
        )
    validate_imports(source["inputs"], {r["commit_sha"] for r in history["revisions"][1:]})
    snapshots = frames(history)
    requests, specs = plan(history, source["inputs"], snapshots)
    check_catalog(history, requests, source["syntax"])
    return snapshots, specs
