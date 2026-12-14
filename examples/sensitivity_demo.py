"""Create two local commits with known review disagreements and ties."""

from __future__ import annotations

import argparse
from pathlib import Path

from examples.evolution_demo import new_history

_GUARDS = """def eligible(account):
    if not account.active:
        return False
    if not account.member:
        return False
    if not account.verified:
        return False
    if not account.in_region:
        return False
    return True
"""
_NESTED = """def eligible(account):
    if account.active:
        if account.member:
            if account.verified:
                return account.in_region
    return False
"""
_STABLE = """def can_redeem(order):
    if order.active and order.paid and order.items and order.credit and order.local:
        return True
    return False


def priority(order):
    if order.local:
        if order.express:
            return 2
    return 1


def postage(order):
    if order.local:
        return 0
    if order.express:
        return 8
    return 3


def subtotal(order):
    return sum(order.items)
"""
_FLAT = """def delivery(order):
    return 2
"""
_EXPRESS = """def delivery(order):
    if order.express:
        return 1
    return 2
"""


def create_history(directory: Path) -> None:
    """Vary the control flow while leaving a stable comparison population."""
    write, commit = new_history(directory)
    write("orders.py", "\n\n".join((_GUARDS, _STABLE, _FLAT)))
    commit(1, "Check account eligibility with guard clauses")
    write("orders.py", "\n\n".join((_NESTED, _STABLE, _EXPRESS)))
    commit(2, "Nest account checks and distinguish express deliveries")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="New directory for the example repository")
    args = parser.parse_args()
    try:
        create_history(args.directory)
    except FileExistsError:
        parser.error("Choose a new directory. Existing files are left untouched.")
    print(f"Created two local commits in {args.directory}")
