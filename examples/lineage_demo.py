"""Create a reproducible extraction, a shared helper and an inline operation."""

from __future__ import annotations

import argparse
import ast
import json
import subprocess
from pathlib import Path

from examples.evolution_demo import new_history
from modules.lineage import EVENTS_FORMAT, EVENTS_VERSION
from modules.local_source import local_git_environment

BEFORE = """def quote(order):
    total = sum(order.items)
    if order.member and total >= 100:
        total -= 10
    if order.local:
        return total
    if order.express and order.paid:
        return total + 8
    return total + 3


def delivery_estimate(order):
    if order.local:
        return 0
    if order.express and order.paid:
        return 8
    return 3
"""

EXTRACTED = """def quote(order):
    total = sum(order.items)
    return discount(order, total) + shipping(order)


def delivery_estimate(order):
    return shipping(order)


def discount(order, total):
    if order.member and total >= 100:
        total -= 10
    return total


def shipping(order):
    if order.local:
        return 0
    if order.express and order.paid:
        return 8
    return 3
"""

REVISED = EXTRACTED.replace("return 8", "return 9")
INLINED = """def quote(order):
    total = sum(order.items)
    if order.member and total >= 100:
        total -= 10
    return total + shipping(order)


def delivery_estimate(order):
    return shipping(order)


def shipping(order):
    if order.local:
        return 0
    if order.express and order.paid:
        return 9
    return 3
"""

PEERS = """def tax(total):
    if total < 0:
        return 0
    return total * 7 // 100


def refund(total, paid):
    if not paid:
        return 0
    return max(0, total)


def currency():
    return "EUR"
"""


def _location(code, name):
    node = next(fn for fn in ast.parse(code).body if fn.name == name)
    return {
        "path": "orders.py",
        "qualified_name": name,
        "start_line": node.lineno,
        "end_line": node.end_lineno,
    }


def create_history(directory: Path) -> Path:
    """Create only in a new directory. Return the path to the reviewed mapping."""
    directory.mkdir()
    shop = directory / "shop"
    write, commit = new_history(shop)
    write("orders.py", BEFORE)
    write("payments.py", PEERS)
    commit(1, "Calculate discounts and shipping at two call sites")
    write("orders.py", EXTRACTED)
    commit(2, "Extract a discount and consolidate shipping into one helper")
    write("orders.py", REVISED)
    commit(3, "Raise the express rate")
    write("README.md", "# Orders\n\nPrices include shipping.\n")
    commit(4, "Document shipping")
    write("orders.py", INLINED)
    commit(5, "Inline the discount in the quote")
    write("orders.py", INLINED.replace("total -= 10", "total -= 12"))
    commit(6, "Increase the discount")
    write("README.md", "# Orders\n\nPrices include membership benefits and shipping.\n")
    commit(7, "Document membership benefits")
    shas = (
        subprocess.check_output(
            ["git", "-C", str(shop), "rev-list", "--reverse", "--first-parent", "HEAD", "--"],
            env=local_git_environment(),
        )
        .decode("ascii")
        .split()
    )

    def event(action, caller, helper):
        index, left, right = (
            (1, BEFORE, EXTRACTED) if action == "extract" else (4, REVISED, INLINED)
        )
        return {
            "id": f"{action}-{caller}-{helper}",
            "action": action,
            "review": "accepted",
            "parent": shas[index - 1],
            "child": shas[index],
            "caller_before": _location(left, caller),
            "caller_after": _location(right, caller),
            "helper": _location(right if action == "extract" else left, helper),
        }

    mapping = {
        "format": EVENTS_FORMAT,
        "format_version": EVENTS_VERSION,
        "tool": "Metrolith synthetic example",
        "tool_version": "1",
        "events": [
            event("extract", "quote", "discount"),
            event("extract", "quote", "shipping"),
            event("extract", "delivery_estimate", "shipping"),
            event("inline", "quote", "discount"),
        ],
    }
    path = directory / "events.json"
    path.write_text(json.dumps(mapping, indent=2) + "\n", encoding="utf-8", newline="\n")
    return path


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="New directory for the example and event file")
    args = parser.parse_args()
    try:
        events = create_history(args.directory)
    except FileExistsError:
        parser.error("Choose a new directory. Existing files are left untouched.")
    print(f"Created seven local commits and four mappings in {args.directory}")
    print(
        f'metrolith lineage "{args.directory / "shop"}" --events "{events}" '
        "--base HEAD~6 --horizon 2 --budgets 1,3,50% --format html --output review.html"
    )
