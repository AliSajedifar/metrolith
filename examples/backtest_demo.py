"""Create a small local store with three observable decision windows."""

from __future__ import annotations

import argparse
from pathlib import Path

from examples.evolution_demo import new_history

_QUOTE = """def quote(order):
    total = sum(order.items)
    if order.active:
        if order.member:
            if total > 100:
                total -= 10
            if order.express:
                total += 4
        elif order.local:
            total -= 2
    if order.credit and total > 0:
        total = max(0, total - order.credit)
    return total


def shipping(order):
    if order.local:
        return 0
    if order.express:
        return 12
    return 3
"""
_RATES = """def service_fee(amount):
    return amount // 20


def sales_tax(amount):
    return amount * 7 // 100


def transit_days():
    return 4
"""
_HELPERS = """def subtotal(items):
    return sum(items)


def display_code(value):
    return value.upper()


def units(items):
    return len(items)


def currency():
    return "EUR"
"""
_OLD = """def legacy_limit():
    return 75
"""


def create_history(directory: Path) -> None:
    """Create 13 commits one day apart. Choose lookback 3 and horizon 3."""
    write, commit = new_history(directory)
    write("orders.py", _QUOTE)
    write("rates.py", _RATES)
    write("helpers.py", _HELPERS)
    write("limits.py", _OLD)
    write("labels.js", "export function displayCity(value) { return value.trim(); }\n")
    commit(1, "Introduce order and rate calculations")

    rates = _RATES.replace("// 20", "// 25")
    write("rates.py", rates)
    commit(2, "Adjust the service fee")
    rates = rates.replace("// 25", "// 24").replace("* 7", "* 8")
    write("rates.py", rates)
    commit(3, "Revise charges and tax")
    write("README.md", "# Orders\n\nRates apply before shipping.\n")
    commit(4, "Explain the order of operations")

    write("orders.py", _QUOTE.replace("total -= 10", "total -= 15"))
    commit(5, "Try a larger member discount")
    write("orders.py", _QUOTE)
    rates = rates.replace("* 8", "* 9")
    write("rates.py", rates)
    commit(6, "Restore the smaller discount and update tax")
    (directory / "rates.py").rename(directory / "pricing.py")
    commit(7, "Move rates without changing their implementations")

    rates = rates.replace("// 24", "// 22")
    write("pricing.py", rates)
    commit(8, "Change the service fee in its new file")
    quote = _QUOTE.replace("total += 4", "total += 6")
    write("orders.py", quote)
    commit(9, "Update the express surcharge")
    write("limits.py", "def loyalty_credit():\n    return 30\n")
    commit(10, "Retire the old limit and introduce loyalty credit")

    write("pricing.py", "# Published rates\n" + rates)
    commit(11, "Document rate calculations")
    write("orders.py", quote.replace("total -= 2", "total -= 3"))
    write("pricing.py", rates.replace("* 9", "* 10"))
    commit(12, "Update local orders and sales tax")
    write("README.md", "# Orders\n\nUse pricing.py for current rates.\n")
    commit(13, "Link the pricing module")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="New directory for the example repository")
    args = parser.parse_args()
    try:
        create_history(args.directory)
    except FileExistsError:
        parser.error("Choose a new directory. Existing files are left untouched.")
    print(f"Created 13 local commits in {args.directory}")
    print(f'metrolith backtest "{args.directory}" --lookback 3 --horizon 3 --budgets 1,3,20%,50%')
