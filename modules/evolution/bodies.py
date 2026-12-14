"""Optional, source-bound syntax evidence for a move or rename candidate.

The canonical ledgers supply every measurement. This pass only fingerprints
the bodies of those declarations in the matching Git blobs. A failure to
locate a body suppresses that evidence, never a fallback to working-tree text.
"""

from __future__ import annotations

import ast
import hashlib
import io
import subprocess
import warnings
from collections import defaultdict, deque
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any

from modules.callable_analysis.java import _signature_discriminator
from modules.callable_analysis.js_ts import _declarator_name
from modules.config import git_command_prefix
from modules.local_source import local_git_environment
from modules.source_frontend import ParserRegistry, ParserUnavailableError, SelectedSyntax
from modules.syntax_predicates import _commonjs_assignment, _iter_nodes, _node_text

from .matching import MAX_SHINGLES, Body

Location = tuple[str, str | None, int, int]
_FUNCTIONS = {
    "function_declaration", "method_declaration", "method_definition",
    "generator_function_declaration", "function_expression", "arrow_function",
    "generator_function",
}
_EXPRESSIONS = {"function_expression", "arrow_function", "generator_function"}
_BATCH_BYTES = 16 * 1024 * 1024


def _digest(tokens: Iterable[bytes], similar: bool) -> Body:
    """Length-frame the stream. Retain only hashed triples for fuzzy matching."""
    digest = hashlib.sha256()
    window = deque(maxlen=3)
    shingles: set[int] = set()
    for token in tokens:
        frame = len(token).to_bytes(4, "big") + token
        digest.update(frame)
        if similar and len(shingles) <= MAX_SHINGLES:
            window.append(frame)
            if len(window) == 3:
                shingles.add(int.from_bytes(hashlib.sha256(b"".join(window)).digest()[:8]))
    # Never use a truncated prefix as the similarity of an entire body.
    if len(shingles) > MAX_SHINGLES:
        shingles.clear()
    return Body(digest.hexdigest(), frozenset(shingles))


def _python_tokens(node: ast.AST) -> Iterator[bytes]:
    # No locations, comments or declaration header. Retain field boundaries,
    # literal types, variable names and child order.
    yield type(node).__name__.encode("ascii")
    for name, value in ast.iter_fields(node):
        yield b"." + name.encode("ascii")
        for item in value if isinstance(value, list) else (value,):
            if isinstance(item, ast.AST):
                yield from _python_tokens(item)
            else:
                yield b"=" + ascii(item).encode("ascii")
    yield b")"


def _tree_tokens(node: Any, source: bytes) -> Iterator[bytes]:
    if "comment" in node.type:
        return
    yield node.type.encode("utf-8")
    if node.child_count:
        for child in node.children:
            yield from _tree_tokens(child, source)
        yield b")"
    else:
        yield b"=" + source[node.start_byte:node.end_byte]


def _python_bodies(
    source: bytes, similar: bool, tree: ast.AST | None,
) -> Iterator[tuple[Location, Body]]:
    # This optional second parse must not repeat syntax warnings from the
    # measured source on the CLI's diagnostic stream.
    if tree is None:
        with warnings.catch_warnings(action="ignore", category=SyntaxWarning):
            tree = ast.parse(source)
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        statements = node.body
        if ast.get_docstring(node, clean=False) is not None:
            statements = statements[1:]
        if not statements or (len(statements) == 1 and isinstance(statements[0], ast.Pass)):
            continue
        location = (node.name, None, node.body[0].lineno, node.body[-1].end_lineno)
        tokens = (token for item in statements for token in _python_tokens(item))
        yield location, _digest(tokens, similar)


def _tree_bodies(
    source: bytes, language: str, suffix: str, registry: ParserRegistry, similar: bool,
    root: Any,
) -> Iterator[tuple[Location, Body]]:
    if root is None:
        root = registry.get(language, suffix).parse(source).root_node
    if root.has_error:
        # A recovered/dialect-specific tree can differ from raw Git syntax.
        # A recovery is never silently recreated by a second set of rules.
        return
    for node in _iter_nodes(root):
        if node.type not in _FUNCTIONS:
            continue
        body = node.child_by_field_name("body")
        if body is None:
            continue
        if body.type in {"block", "statement_block"} and not any(
            "comment" not in child.type for child in body.named_children
        ):
            continue
        name_node = node.child_by_field_name("name")
        if node.type in _EXPRESSIONS:
            name = _declarator_name(node, source) or _commonjs_assignment(node, source)
        else:
            name = _node_text(name_node, source) if name_node is not None else None
        if not name:
            continue
        signature = _signature_discriminator(node, source) if language == "Java" else None
        location = (name, signature, body.start_point[0] + 1, body.end_point[0] + 1)
        yield location, _digest(_tree_tokens(body, source), similar)


def index_bodies(
    source: bytes, language: str, path: str, registry: ParserRegistry, *, similar: bool,
    syntax: SelectedSyntax | None = None,
) -> dict[Location, Body]:
    """Bind syntax to a ledger row *within* one file, only when unique."""
    try:
        # Reuse the primary tree only for the identical raw source. A recovered
        # tree or a normalized parser view can change tokens or byte positions.
        suffix = Path(path).suffix.lower()
        root = None
        if (syntax is not None and syntax.language == language and syntax.extension == suffix
                and syntax.evidence_source == source and syntax.parser_source == source):
            root = syntax.primary_root
        found = (
            _python_bodies(source, similar, root) if language == "Python"
            else _tree_bodies(source, language, suffix, registry, similar, root)
        )
        groups: dict[Location, list[Body]] = defaultdict(list)
        for location, body in found:
            groups[location].append(body)
        return {key: items[0] for key, items in groups.items() if len(items) == 1}
    except (SyntaxError, ValueError, UnicodeError, RecursionError, ParserUnavailableError):
        return {}


def _read_batch(source: Path, ids: list[str], timeout: int) -> Iterator[tuple[str, bytes]]:
    try:
        result = subprocess.run(
            [*git_command_prefix(), "-C", str(source),
             "cat-file", "--batch"],
            input="".join(oid + "\n" for oid in ids).encode("ascii"),
            capture_output=True, timeout=timeout, check=True,
            env=local_git_environment(),
        )
    except (OSError, subprocess.SubprocessError):
        return
    data = io.BytesIO(result.stdout)
    for oid in ids:
        header = data.readline().split()
        if len(header) == 2 and header[1] == b"missing":
            continue
        if (len(header) != 3 or header[0] != oid.encode("ascii")
                or header[1] != b"blob" or not header[2].isdigit()):
            return
        blob = data.read(int(header[2]))
        if len(blob) != int(header[2]) or data.read(1) != b"\n":
            return
        yield oid, blob


def read_blobs(
    source: Path, sizes: dict[str, int], timeout: int,
) -> Iterator[tuple[str, bytes]]:
    """Batch immutable object IDs from the raw tree diff, never path expressions."""
    batch: list[str] = []
    length = 0
    for oid, size in sorted(sizes.items()):
        if batch and length + size > _BATCH_BYTES:
            yield from _read_batch(source, batch, timeout)
            batch, length = [], 0
        batch.append(oid)
        length += size
    if batch:
        yield from _read_batch(source, batch, timeout)
