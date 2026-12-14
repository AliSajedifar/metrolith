"""Create a six-commit local Git history for the function evolution guide."""

from __future__ import annotations

import argparse
import os
import subprocess
from pathlib import Path

_FEE = """def estimate_fee(amount):
    return amount // 20
"""
_WAIVER = """def estimate_fee(amount):
    if amount >= 500:
        return 0
    return amount // 20
"""
_SHIPPING = """def shipping_cost(weight):
    if weight > 5:
        return 8
    return 3
"""
_FLAT = """def shipping_cost(weight):
    return 3
"""
_DISCOUNT = """def apply_discount(subtotal, discount):
    if discount and discount <= subtotal:
        return subtotal - discount
    return subtotal
"""
_LABELS = """export function displayCity(value) { return value.trim(); }
export function displayTitle(value) { return value.trim(); }
export function cents(amount) { return amount * 100; }
"""


def new_history(directory: Path):
    """Write only to a new directory. No remotes or global configuration."""
    directory.mkdir()

    def git(*args: str, day: int = 1) -> None:
        timestamp = f"2025-01-{day:02d}T12:00:00+00:00"
        environment = dict(os.environ)
        # Ignore a caller's exported Git paths and identity for the disposable
        # history, including when invoked by a parent repository's hook.
        for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR",
                    "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES"):
            environment.pop(key, None)
        for role in ("AUTHOR", "COMMITTER"):
            environment[f"GIT_{role}_NAME"] = "Metrolith example"
            environment[f"GIT_{role}_EMAIL"] = "example@example.invalid"
            environment[f"GIT_{role}_DATE"] = timestamp
        subprocess.run(["git", "-C", str(directory), "-c", "core.autocrlf=false",
                        "-c", "core.hooksPath=.git/disabled-hooks", *args],
                       check=True, env=environment)

    def write(path: str, text: str) -> None:
        (directory / path).write_text(text, encoding="utf-8", newline="\n")

    def commit(day: int, title: str) -> None:
        git("add", "--all")
        git("commit", "-q", "--no-gpg-sign", "-m", title, day=day)

    git("init", "--quiet", "--template=", "--object-format=sha1", "-b", "demo")
    return write, commit


def create_history(directory: Path) -> None:
    """Create the example shop with a six-commit history."""
    write, commit = new_history(directory)
    write("rates.py", "\n\n".join((_FEE, _SHIPPING, _DISCOUNT)))
    write("labels.js", _LABELS)
    commit(1, "Introduce order fees and display helpers")

    write("rates.py", "\n\n".join((_WAIVER, _FLAT, _DISCOUNT)))
    write("labels.js", _LABELS.replace("display", "format").replace("cents", "toCents"))
    commit(2, "Waive large order fees and simplify shipping")

    write("README.md", "# Example shop\n\nOrders above the threshold have no handling fee.\n")
    commit(3, "Document the fee waiver")

    moved = _WAIVER.replace("estimate_fee", "handling_fee")
    write("rates.py", "\n\n".join((_FLAT, _DISCOUNT)))
    write("fees.py", moved)
    commit(4, "Move handling fees to a separate module")

    write("fees.py", moved.replace("amount >= 500", "amount >= 500 or amount <= 0").replace(
        "    return amount // 20",
        "    if amount > 100:\n        if amount % 10 == 0:\n            return 4\n    return amount // 20",
    ))
    commit(5, "Try a temporary fee schedule")
    write("fees.py", moved)
    commit(6, "Restore the simpler waiver")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="New directory for the example repository")
    args = parser.parse_args()
    try:
        create_history(args.directory)
    except FileExistsError:
        parser.error("Choose a new directory. Existing files are left untouched.")
    print(f"Created six local commits in {args.directory}")
