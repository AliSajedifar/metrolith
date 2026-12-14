"""Byte-bounded, strict UTF-8 input shared by CSV and JSON Lines readers."""

from __future__ import annotations

import hashlib
import io
from pathlib import Path
from typing import BinaryIO, Iterator

from archlens_json import StrictJsonError, reject_byte_order_mark

from .errors import StructuralErrorCode, raise_structural


class _BoundedInput(io.RawIOBase):
    """Count actual bytes as well as checking the initial file length."""

    def __init__(self, stream: BinaryIO, artifact: str, limit: int, *, checksum: bool):
        super().__init__()
        self.stream = stream
        self.artifact = artifact
        self.limit = limit
        self.consumed = 0
        self.digest = hashlib.sha256() if checksum else None

    def readable(self) -> bool:
        return True

    def readinto(self, buffer) -> int:
        # Probe one byte beyond the limit. Growth after stat must be detected,
        # since returning EOF here would present a truncated file as complete.
        remaining = self.limit - self.consumed
        count = self.stream.readinto(memoryview(buffer)[: remaining + 1])
        self.consumed += count
        if self.consumed > self.limit:
            _too_large(self.artifact, self.consumed, self.limit)
        if self.digest is not None:
            self.digest.update(memoryview(buffer)[:count])
        return count


def _too_large(artifact: str, size: int, limit: int) -> None:
    raise_structural(
        StructuralErrorCode.ARTIFACT_TOO_LARGE, artifact,
        f"artifact is at least {size} bytes, exceeding the {limit} byte bound",
        observed_bytes=size, max_bytes=limit,
    )


def iter_text_lines(
    path: Path, artifact: str, max_bytes: int, *, expected_sha256: str | None = None,
) -> Iterator[str]:
    """Yield physical lines, retaining CR, LF and CRLF for quoted CSV cells.

    A multibyte code point may span reads. Unicode paragraph separators and
    other non-ASCII characters remain data within a record.
    """
    try:
        size = path.stat().st_size
        if size > max_bytes:
            _too_large(artifact, size, max_bytes)
        with path.open("rb") as stream:
            raw = _BoundedInput(stream, artifact, max_bytes, checksum=expected_sha256 is not None)
            with io.BufferedReader(raw) as buffered:
                reject_byte_order_mark(buffered.peek(4)[:4], source=artifact)
                with io.TextIOWrapper(buffered, encoding="utf-8", newline="") as text:
                    yield from text
            if raw.digest is not None and raw.digest.hexdigest() != expected_sha256:
                raise_structural(
                    StructuralErrorCode.SCHEMA_VIOLATION, artifact,
                    "partition SHA-256 does not match the container descriptor",
                )
    except StrictJsonError as exc:
        raise_structural(
            StructuralErrorCode(exc.code), artifact, exc.message, strict_json_code=exc.code
        )
    except UnicodeDecodeError as exc:
        offset = raw.consumed - len(exc.object) + exc.start
        raise_structural(
            StructuralErrorCode.INVALID_UTF8, artifact,
            f"artifact is not valid UTF-8: {exc.reason}",
            location=f"byte offset {offset}", byte_offset=offset,
        )
    except OSError as exc:
        raise_structural(
            StructuralErrorCode.ARTIFACT_UNREADABLE, artifact,
            f"cannot read artifact: {exc}",
        )
