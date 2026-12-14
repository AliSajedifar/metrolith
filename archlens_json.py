"""Neutral bounded JSON input and output for external ArchLens documents.

This module deliberately has no dependency on Policy, Ratchet, CLI, or the
validation package.  Those domains translate :class:`StrictJsonError` into
their own public error types while sharing one byte-exact JSON boundary.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class StrictJsonLimits:
    """Resource limits applied before and after JSON decoding."""

    max_bytes: int
    max_depth: int
    max_collection_items: int
    max_total_items: int
    max_string_bytes: int


POLICY_JSON_LIMITS = StrictJsonLimits(
    max_bytes=4 * 1024 * 1024,
    max_depth=64,
    max_collection_items=20_000,
    max_total_items=100_000,
    max_string_bytes=1 * 1024 * 1024,
)
BASELINE_JSON_LIMITS = StrictJsonLimits(
    max_bytes=64 * 1024 * 1024,
    max_depth=64,
    max_collection_items=1_000_000,
    max_total_items=2_000_000,
    max_string_bytes=16 * 1024 * 1024,
)
EVIDENCE_JSON_LIMITS = StrictJsonLimits(
    max_bytes=512 * 1024 * 1024,
    max_depth=64,
    max_collection_items=5_000_000,
    max_total_items=10_000_000,
    max_string_bytes=64 * 1024 * 1024,
)
CHECK_JSON_LIMITS = StrictJsonLimits(
    max_bytes=512 * 1024 * 1024,
    max_depth=64,
    max_collection_items=5_000_000,
    max_total_items=10_000_000,
    max_string_bytes=64 * 1024 * 1024,
)
SARIF_JSON_LIMITS = CHECK_JSON_LIMITS
ARTIFACT_JSON_LIMITS = EVIDENCE_JSON_LIMITS


class StrictJsonError(ValueError):
    """One bounded JSON admission or serialization failure."""

    def __init__(
        self,
        code: str,
        source: str,
        message: str,
        *,
        location: str | None = None,
        detail: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.source = source
        self.message = message
        self.location = location
        self.detail = detail or {}

    def __str__(self) -> str:
        where = f" at {self.location}" if self.location else ""
        return f"[{self.code}] {self.source}{where}: {self.message}"


_UTF8_BOM = b"\xef\xbb\xbf"
_UTF16_LE_BOM = b"\xff\xfe"
_UTF16_BE_BOM = b"\xfe\xff"
_UTF32_LE_BOM = b"\xff\xfe\x00\x00"
_UTF32_BE_BOM = b"\x00\x00\xfe\xff"


def read_bounded_bytes(
    path: Path | str,
    *,
    source: str | None = None,
    limits: StrictJsonLimits,
) -> bytes:
    """Read a regular external JSON payload without unbounded allocation."""

    candidate = Path(path)
    label = source or str(candidate)
    try:
        size = candidate.stat().st_size
    except OSError as exc:
        raise StrictJsonError(
            "artifact_unreadable", label, f"cannot stat JSON input: {exc}"
        ) from exc
    if size > limits.max_bytes:
        raise StrictJsonError(
            "artifact_too_large",
            label,
            f"JSON input is {size} bytes; limit is {limits.max_bytes}",
            detail={"actual_bytes": size, "max_bytes": limits.max_bytes},
        )
    try:
        # A history opens many small artifacts per commit. Asking read() for
        # the full 512 MiB allowance each time can reserve that much memory on
        # Windows even for a tiny manifest. Probe one byte past the observed
        # length and handle growth without trusting stat as an upper bound.
        with candidate.open("rb") as handle:
            payload = handle.read(size + 1)
            if len(payload) > size and size < limits.max_bytes:
                chunks = [payload]
                remaining = limits.max_bytes + 1 - len(payload)
                while remaining > 0:
                    chunk = handle.read(min(remaining, 1024 * 1024))
                    if not chunk:
                        break
                    chunks.append(chunk)
                    remaining -= len(chunk)
                payload = b"".join(chunks)
    except OSError as exc:
        raise StrictJsonError(
            "artifact_unreadable", label, f"cannot read JSON input: {exc}"
        ) from exc
    _check_byte_count(payload, label, limits)
    return payload


def _check_byte_count(
    payload: bytes, source: str, limits: StrictJsonLimits
) -> None:
    if len(payload) > limits.max_bytes:
        raise StrictJsonError(
            "artifact_too_large",
            source,
            f"JSON input is {len(payload)} bytes; limit is {limits.max_bytes}",
            detail={"actual_bytes": len(payload), "max_bytes": limits.max_bytes},
        )


def decode_utf8(
    payload: bytes,
    *,
    source: str,
    limits: StrictJsonLimits,
) -> str:
    """Decode strict UTF-8 bytes without universal-newline translation."""

    if not isinstance(payload, bytes):
        raise StrictJsonError("invalid_input_type", source, "JSON input must be bytes")
    _check_byte_count(payload, source, limits)
    reject_byte_order_mark(payload, source=source)
    try:
        return payload.decode("utf-8", errors="strict")
    except UnicodeDecodeError as exc:
        raise StrictJsonError(
            "invalid_utf8",
            source,
            f"JSON input is not valid UTF-8: {exc.reason}",
            location=f"byte offset {exc.start}",
            detail={"byte_offset": exc.start},
        ) from exc


def reject_byte_order_mark(payload: bytes, *, source: str) -> None:
    """Apply the same encoding policy to a complete document or its first four bytes."""
    if payload.startswith(_UTF32_LE_BOM) or payload.startswith(_UTF32_BE_BOM):
        raise StrictJsonError(
            "unsupported_encoding", source, "UTF-32 JSON is not supported; use UTF-8"
        )
    if payload.startswith(_UTF16_LE_BOM) or payload.startswith(_UTF16_BE_BOM):
        raise StrictJsonError(
            "unsupported_encoding", source, "UTF-16 JSON is not supported; use UTF-8"
        )
    if payload.startswith(_UTF8_BOM):
        raise StrictJsonError(
            "unexpected_byte_order_mark", source, "a UTF-8 BOM is not permitted"
        )


def _text_as_utf8(
    text: str, *, source: str, limits: StrictJsonLimits
) -> bytes:
    if not isinstance(text, str):
        raise StrictJsonError("invalid_input_type", source, "JSON input must be text")
    if text.startswith("\ufeff"):
        raise StrictJsonError(
            "unexpected_byte_order_mark", source, "a Unicode BOM is not permitted"
        )
    try:
        encoded = text.encode("utf-8", errors="strict")
    except UnicodeEncodeError as exc:
        raise StrictJsonError(
            "invalid_utf8",
            source,
            "JSON text contains a value that cannot be encoded as UTF-8",
            location=f"character offset {exc.start}",
        ) from exc
    _check_byte_count(encoded, source, limits)
    return encoded


# Skip all text up to each structural delimiter in C, including whole
# strings with escapes. Possessive runs prevent backtracking and \Z consumes
# the last span even for malformed input. The decoder owns syntax errors.
_STRUCTURE = re.compile(r'(?:[^][{}"]++|"[^"\\]*+(?:\\.[^"\\]*+)*+"?)*+([][{}]|\Z)', re.DOTALL)


def _check_text_depth(text: str, source: str, limit: int) -> None:
    """Bound container nesting before ``json.loads`` can recurse."""

    depth = 0
    for token in _STRUCTURE.finditer(text):
        character = token[1]
        if not character:
            break
        if character in "[{":
            depth += 1
            if depth > limit:
                raise StrictJsonError(
                    "json_depth_exceeded",
                    source,
                    f"JSON nesting exceeds the {limit} level limit",
                    location=f"character offset {token.start(1)}",
                    detail={"max_depth": limit},
                )
        elif character in "]}":
            depth -= 1


def _duplicate_hook(source: str):
    def hook(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result = dict(pairs)
        if len(result) == len(pairs):
            return result
        # On the error path, identify the first duplicate in source order.
        seen: set[str] = set()
        for key, _ in pairs:
            if key in seen:
                raise StrictJsonError(
                    "json_duplicate_key",
                    source,
                    f"duplicate JSON object key {key!r}",
                    location=f"key {key!r}",
                    detail={"key": key},
                )
            seen.add(key)
        return result

    return hook


def _constant_hook(source: str):
    def reject(value: str) -> Any:
        raise StrictJsonError(
            "json_non_standard_number",
            source,
            f"{value} is not valid JSON; numbers must be finite",
            detail={"constant": value},
        )

    return reject


def _expected_name(expect: type | tuple[type, ...]) -> str:
    if isinstance(expect, type):
        return expect.__name__
    return "/".join(item.__name__ for item in expect)


def validate_json_value(
    value: Any,
    *,
    source: str,
    limits: StrictJsonLimits,
    expect: type | tuple[type, ...] | None = None,
) -> Any:
    """Recursively enforce JSON types, finite numbers, and item bounds."""

    if expect is not None and not isinstance(value, expect):
        raise StrictJsonError(
            "json_root_type_unexpected",
            source,
            f"root value is {type(value).__name__}, expected {_expected_name(expect)}",
        )

    # Keep one iterator per open container. A wide array must not allocate
    # another tuple and a fully formatted JSON path for every sibling.
    stack = [(None, None, iter(((None, value),)))]
    active_containers: set[int] = set()
    total = 0

    def location(field: str | int | None) -> str:
        # Only errors need a printable path. Frame zero is the virtual root.
        parts = ["$"]
        for component in [*(frame[0] for frame in stack[1:]), field]:
            if component is not None:
                parts.append(f".{component}" if isinstance(component, str) else f"[{component}]")
        return "".join(parts)

    def check_string(item: str, field: str | int | None) -> None:
        if len(item) > limits.max_string_bytes:
            raise StrictJsonError(
                "json_item_too_large",
                source,
                f"JSON string exceeds the {limits.max_string_bytes} byte limit",
                location=location(field),
            )
        if item.isascii():
            return
        try:
            size = len(item.encode("utf-8", errors="strict"))
        except UnicodeEncodeError as exc:
            raise StrictJsonError(
                "invalid_utf8",
                source,
                "JSON string cannot be encoded as UTF-8",
                location=location(field),
            ) from exc
        if size > limits.max_string_bytes:
            raise StrictJsonError(
                "json_item_too_large",
                source,
                f"JSON string is {size} bytes; limit is {limits.max_string_bytes}",
                location=location(field),
            )

    def too_many(field: str | int | None) -> StrictJsonError:
        return StrictJsonError(
            "json_item_count_exceeded",
            source,
            f"JSON value contains more than {limits.max_total_items} items",
            location=location(field),
            detail={"max_total_items": limits.max_total_items},
        )

    while stack:
        _, parent, children = stack[-1]
        is_object = isinstance(parent, dict)
        for field, item in children:
            if is_object:
                if not isinstance(field, str):
                    raise StrictJsonError(
                        "json_object_key_type_invalid",
                        source,
                        "JSON object keys must be strings",
                        location=location(None),
                    )
                total += 1
                if total > limits.max_total_items:
                    raise too_many("<key>")
                check_string(field, "<key>")

            total += 1
            if total > limits.max_total_items:
                raise too_many(field)
            if isinstance(item, str):
                check_string(item, field)
            elif item is None or isinstance(item, int):  # includes bool
                continue
            elif isinstance(item, float):
                if not math.isfinite(item):
                    raise StrictJsonError(
                        "json_non_standard_number",
                        source,
                        "JSON numbers must be finite",
                        location=location(field),
                    )
            elif isinstance(item, (dict, list)):
                identity = id(item)
                if identity in active_containers:
                    raise StrictJsonError(
                        "json_circular_reference",
                        source,
                        "JSON value contains a circular reference",
                        location=location(field),
                    )
                if len(stack) > limits.max_depth:
                    raise StrictJsonError(
                        "json_depth_exceeded",
                        source,
                        f"JSON nesting exceeds the {limits.max_depth} level limit",
                        location=location(field),
                        detail={"max_depth": limits.max_depth},
                    )
                if len(item) > limits.max_collection_items:
                    raise StrictJsonError(
                        "json_collection_size_exceeded",
                        source,
                        f"JSON collection contains {len(item)} items; limit is "
                        f"{limits.max_collection_items}",
                        location=location(field),
                    )
                active_containers.add(identity)
                iterator = iter(item.items()) if isinstance(item, dict) else enumerate(item)
                stack.append((field, item, iterator))
                break  # descend, resuming this iterator when the child is done
            else:
                raise StrictJsonError(
                    "json_value_type_invalid",
                    source,
                    f"{type(item).__name__} is not a JSON value type",
                    location=location(field),
                )
        else:
            stack.pop()
            if parent is not None:
                active_containers.remove(id(parent))
    return value


def loads_text(
    text: str,
    *,
    source: str,
    limits: StrictJsonLimits,
    expect: type | tuple[type, ...] | None = dict,
) -> Any:
    """Parse bounded JSON text with duplicate-key and finite-number rejection."""

    _text_as_utf8(text, source=source, limits=limits)
    return _parse(text, source, limits, expect)


def _parse(
    text: str, source: str, limits: StrictJsonLimits, expect: type | tuple[type, ...] | None
) -> Any:
    """Parse text whose encoding and byte budget have already been checked."""
    _check_text_depth(text, source, limits.max_depth)
    try:
        value = json.loads(
            text,
            object_pairs_hook=_duplicate_hook(source),
            parse_constant=_constant_hook(source),
        )
    except StrictJsonError:
        raise
    except json.JSONDecodeError as exc:
        raise StrictJsonError(
            "json_malformed",
            source,
            f"malformed JSON: {exc.msg}",
            location=f"line {exc.lineno}, column {exc.colno}",
            detail={"line": exc.lineno, "column": exc.colno},
        ) from exc
    except ValueError as exc:
        # CPython rejects oversized integer literals with a plain ValueError.
        raise StrictJsonError(
            "json_malformed", source, f"cannot decode JSON number: {exc}"
        ) from exc
    except RecursionError as exc:
        raise StrictJsonError(
            "json_depth_exceeded", source, "JSON nesting exceeds the decoder limit"
        ) from exc
    return validate_json_value(value, source=source, limits=limits, expect=expect)


def loads_bytes(
    payload: bytes,
    *,
    source: str,
    limits: StrictJsonLimits,
    expect: type | tuple[type, ...] | None = dict,
) -> Any:
    text = decode_utf8(payload, source=source, limits=limits)
    return _parse(text, source, limits, expect)


def load_file(
    path: Path | str,
    *,
    source: str | None = None,
    limits: StrictJsonLimits,
    expect: type | tuple[type, ...] | None = dict,
) -> Any:
    label = source or str(path)
    payload = read_bounded_bytes(path, source=label, limits=limits)
    return loads_bytes(payload, source=label, limits=limits, expect=expect)


def dumps_strict(
    value: Any,
    *,
    source: str,
    limits: StrictJsonLimits,
    ensure_ascii: bool = False,
    sort_keys: bool = True,
    separators: tuple[str, str] | None = None,
    indent: int | None = None,
    trailing_newline: bool = False,
) -> str:
    """Serialize only bounded, recursively valid JSON with ``allow_nan=False``."""

    validate_json_value(value, source=source, limits=limits)
    try:
        rendered = json.dumps(
            value,
            ensure_ascii=ensure_ascii,
            sort_keys=sort_keys,
            separators=separators,
            indent=indent,
            allow_nan=False,
        )
    except (TypeError, ValueError, RecursionError) as exc:
        raise StrictJsonError(
            "json_serialization_failed", source, f"cannot serialize JSON: {exc}"
        ) from exc
    if trailing_newline:
        rendered += "\n"
    _text_as_utf8(rendered, source=source, limits=limits)
    return rendered


__all__ = [
    "ARTIFACT_JSON_LIMITS",
    "BASELINE_JSON_LIMITS",
    "CHECK_JSON_LIMITS",
    "EVIDENCE_JSON_LIMITS",
    "POLICY_JSON_LIMITS",
    "SARIF_JSON_LIMITS",
    "StrictJsonError",
    "StrictJsonLimits",
    "decode_utf8",
    "dumps_strict",
    "load_file",
    "loads_bytes",
    "loads_text",
    "read_bounded_bytes",
    "reject_byte_order_mark",
    "validate_json_value",
]
