<a name="metrolith"></a>
<h1>
  <img src="https://raw.githubusercontent.com/AliSajedifar/metrolith/af49510a0d44dd14cb18e11ec86aaee0a3bfa57c/docs/assets/Logo.png" width="64" height="64" align="absmiddle" alt="">
  Metrolith
</h1>

[![CI](https://github.com/AliSajedifar/metrolith/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/AliSajedifar/metrolith/actions/workflows/ci.yml?query=branch%3Amain)
[![Build & smoke](https://github.com/AliSajedifar/metrolith/actions/workflows/package-smoke.yml/badge.svg?branch=main)](https://github.com/AliSajedifar/metrolith/actions/workflows/package-smoke.yml?query=branch%3Amain)
[![PyPI](https://img.shields.io/pypi/v/metrolith.svg?label=pypi)](https://pypi.org/project/metrolith/)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache--2.0-blue.svg)](https://github.com/AliSajedifar/metrolith/blob/main/LICENSE)

**Local static analysis for Python, Java, JavaScript, TypeScript, and Go.**

Metrolith measures code complexity, detects duplication, and tracks individual functions across Git commits. Run the CLI locally or in CI without uploading your code.

[Explore the demo](https://metrolith.dev/demo) · [Quickstart](#quickstart) · [CLI reference](https://github.com/AliSajedifar/metrolith/blob/main/docs/USAGE.md) · [Architecture](https://github.com/AliSajedifar/metrolith/blob/main/docs/ARCHITECTURE.md)

## Features

- **Repository analysis** — Scan a directory, working tree, or exact commit. Analyze multiple repositories from a single CSV file.
- **Code metrics** — Measure code size, nesting depth, and cyclomatic and cognitive complexity for individual functions and methods.
- **Duplicate detection** — Detect lexical and structural duplicates across files and inspect the matching line ranges.
- **Change analysis** — Compare Git revisions or saved runs. Map changed lines to individual functions.
- **Hotspots** — Combine complexity with commit counts and line churn to prioritize files for review.
- **CI checks** — Enforce custom policies, flag regressions against a baseline with configurable tolerances, and export findings as JSON or SARIF.
- **Offline reports** — Browse HTML reports, export JSON and CSV, or combine metrics, hotspots, and policy results in a single Markdown review.
- **[Reproducibility](https://github.com/AliSajedifar/metrolith/blob/main/docs/REPRODUCIBILITY.md)** — Validate saved results, rerun analyses on pinned revisions, and compare measurements across runs.

## Function history and refactoring

The [4.1.0 release](https://github.com/AliSajedifar/metrolith/blob/main/CHANGELOG.md) adds four commands for studying how code evolves.

| Command | Capability |
| --- | --- |
| [`evolution`](https://github.com/AliSajedifar/metrolith/blob/main/docs/FUNCTION_EVOLUTION.md) | Track functions across renames and moves. Find complexity increases hidden by file totals. |
| [`sensitivity`](https://github.com/AliSajedifar/metrolith/blob/main/docs/METRIC_SENSITIVITY.md) | Compare how different metrics, thresholds, and ties affect which functions get flagged. |
| [`backtest`](https://github.com/AliSajedifar/metrolith/blob/main/docs/TEMPORAL_BACKTESTING.md) | Test review strategies against later edits under limits on functions or lines of code. |
| [`lineage`](https://github.com/AliSajedifar/metrolith/blob/main/docs/COMPLEXITY_REDISTRIBUTION.md) | Trace conditions across Python extractions and inlining using reviewed mappings or RefactoringMiner exports. |

The engine parses Python with CPython's `ast` and the other four languages with Tree-sitter. It matches functions [without using their complexity scores](https://github.com/AliSajedifar/metrolith/blob/main/modules/evolution/matching.py). Backtests [freeze review decisions](https://github.com/AliSajedifar/metrolith/blob/main/tests/test_backtest_contract.py#L78-L92) before examining later commits.

Reopen studies offline to compare metrics or review budgets without parsing the code again.

<a name="run-the-410-examples"></a>

## Quickstart

With **CPython 3.13** and **Git** available, install from `main` in a fresh virtual environment.

```sh
git clone --branch main https://github.com/AliSajedifar/metrolith.git metrolith-src
python -m pip install ./metrolith-src
```

From your project root, run a local analysis.

```sh
metrolith analyze . --workspace ../metrolith-results
```

Replace `RUN` with the printed directory to inspect coverage and exclusions, validate the results, and generate `report.html`.

```sh
metrolith explain "RUN"
metrolith validate "RUN"
metrolith report "RUN"
```

To review the latest Git commit, generate a function comparison in `../changes.html`.

```sh
metrolith evolution . --base HEAD~1 --head HEAD --workspace ../metrolith-results --format html --output ../changes.html
```

## Quickstart from PyPI

Install or upgrade from [PyPI](https://pypi.org/project/metrolith/) with `python -m pip install --upgrade metrolith`. Version 4.1.0 includes all four research commands.

[Documentation](https://github.com/AliSajedifar/metrolith/blob/main/docs/README.md) · [Reproducibility](https://github.com/AliSajedifar/metrolith/blob/main/docs/REPRODUCIBILITY.md) · [Development](https://github.com/AliSajedifar/metrolith/blob/main/docs/DEVELOPMENT.md) · [Citation](https://github.com/AliSajedifar/metrolith/blob/main/CITATION.cff) · [Apache 2.0](https://github.com/AliSajedifar/metrolith/blob/main/LICENSE)
