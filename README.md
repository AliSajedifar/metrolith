<a name="metrolith"></a>
<h1>
  <img src="https://raw.githubusercontent.com/AliSajedifar/metrolith/af49510a0d44dd14cb18e11ec86aaee0a3bfa57c/docs/assets/Logo.png" width="64" height="64" align="absmiddle" alt="">
  Metrolith
</h1>

[![CI](https://github.com/AliSajedifar/metrolith/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/AliSajedifar/metrolith/actions/workflows/ci.yml?query=branch%3Amain)
[![Build & smoke](https://github.com/AliSajedifar/metrolith/actions/workflows/package-smoke.yml/badge.svg?branch=main)](https://github.com/AliSajedifar/metrolith/actions/workflows/package-smoke.yml?query=branch%3Amain)
[![PyPI](https://img.shields.io/pypi/v/metrolith)](https://pypi.org/project/metrolith/)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache--2.0-blue.svg)](https://github.com/AliSajedifar/metrolith/blob/main/LICENSE)

**Metrolith is a local CLI for static analysis and software evolution research.**
Measure a codebase, follow functions across Git commits and test how your choice of metric or review budget changes what you find.

**Languages:** Python, Java, JavaScript/TypeScript and Go. Coverage varies by language. Refactoring analysis currently targets Python.

[Run the examples](https://github.com/AliSajedifar/metrolith#run-the-410-examples) · [Research walkthrough](https://github.com/AliSajedifar/metrolith/blob/main/docs/RESEARCH_WORKFLOW.md) · [CLI reference](https://github.com/AliSajedifar/metrolith/blob/main/docs/USAGE.md) · [Recorded demo](https://metrolith.dev/demo)

## What can a file total hide?

In [one Metrolith commit](https://github.com/AliSajedifar/metrolith/blob/main/docs/FUNCTION_EVOLUTION.md#inspect-a-real-change), a file's total cyclomatic complexity (CC) stayed at **169**. Its maximum also stayed at **35**. Two functions changed.

| Function | CC before | CC after | Change |
|---|---:|---:|---:|
| `extract_candidates` | 14 | 17 | **+3** |
| `_python_candidate` | 13 | 10 | **−3** |

**Evidence, not scores.** Metrolith keeps the underlying measurements, proposed matches and exclusions. You can inspect each decision in an offline HTML report, export CSV for analysis or reopen a study from JSON.

| Research question | Command | What you can inspect |
|---|---|---|
| Did an increase survive a rename or a move? | [`evolution`](https://github.com/AliSajedifar/metrolith/blob/main/docs/FUNCTION_EVOLUTION.md) | Function histories, temporary peaks and ambiguous matches |
| Would another metric send different functions to review? | [`sensitivity`](https://github.com/AliSajedifar/metrolith/blob/main/docs/METRIC_SENSITIVITY.md) | Top K overlap under ties, opposing changes and threshold crossings on the same functions |
| Which review list caught more later edits? | [`backtest`](https://github.com/AliSajedifar/metrolith/blob/main/docs/TEMPORAL_BACKTESTING.md) | Rankings frozen at historical cutoffs, count and code budgets, and unobserved outcomes |
| Where did the decisions go after a refactoring? | [`lineage`](https://github.com/AliSajedifar/metrolith/blob/main/docs/COMPLEXITY_REDISTRIBUTION.md) | Caller and helper totals, matched predicates and shared costs for supplied Python extraction or inline events |

## Run the 4.1.0 examples

Use **CPython 3.13** (tested on 3.13.9) and **Git**. Start in an empty directory outside your project. The research commands are in the 4.1.0 source on `main`. The 4.0.x packages on PyPI predate them.

**1. Create a virtual environment** in the shell you use.

Windows PowerShell (use `python` in place of `py -3.13` if `python --version` already shows 3.13)

```powershell
py -3.13 -m venv .venv
$env:PATH = "$((Resolve-Path './.venv/Scripts').Path);$env:PATH"
```

Linux or macOS

```bash
python3.13 -m venv .venv
. .venv/bin/activate
```

**2. Install and run** in the same shell on either platform.

```console
git clone --branch main https://github.com/AliSajedifar/metrolith.git metrolith-src
python -m pip install ./metrolith-src
metrolith --version
metrolith doctor --format text
metrolith example run --local
```

Expect `Metrolith 4.1.0` and a small Python and JavaScript project with **22 code lines, 2 files, 0 classes/structs and 4 methods/functions**. Open the printed `summary.md` or copy the final `metrolith report` command to create `report.html` beside it.

**3. Run a historical experiment.** Stay in the same directory. The generator creates 13 local commits in a new `store` directory. The example runs offline.

```console
python -m examples.backtest_demo store
metrolith backtest store --lookback 3 --horizon 3 --budgets 1,3,20%,50% --format json --output backtest.json
metrolith backtest --from-json backtest.json --format html --output backtest.html
```

Open `backtest.html` in a browser. Compare **Top 1** with **20% NLOC** (a fifth of the eligible code lines). The highest-ranked function by cognitive complexity, `quote`, changes in every window but exceeds that code budget on its own. The study is deliberately `partial` because `legacy_limit` disappears before its outcome is known.

[Try all four examples](https://github.com/AliSajedifar/metrolith/blob/main/examples/README.md) or [connect the four analyses in one seven-commit study](https://github.com/AliSajedifar/metrolith/blob/main/docs/RESEARCH_WORKFLOW.md). For an existing checkout, a downloaded source archive or a shell that picks up the wrong Python, see [installation help](https://github.com/AliSajedifar/metrolith/blob/main/docs/USAGE.md#advanced-installation).

## Analyze your own project

In the same shell, change to your project's root. Keep the output workspace and virtual environment outside that tree.

```console
metrolith analyze . --workspace "../metrolith-results"
```

A **Run** is the printed directory containing the evidence for one analysis. Replace `RUN` with that path, including any spaces inside the quotes.

```console
metrolith report "RUN"
metrolith explain "RUN"
metrolith validate "RUN"
```

Open `RUN/report.html`. Check scope and coverage with `explain` and file consistency with `validate`. A measured zero and an unavailable metric have different meanings. [Choose a source state](https://github.com/AliSajedifar/metrolith/blob/main/docs/USAGE.md#select-the-source-state) to distinguish a working tree from a committed revision.

The [optional investigations](https://github.com/AliSajedifar/metrolith/blob/main/docs/USAGE.md#optional-investigations) cover duplication, revision differences, changed lines and hotspots. You can also evaluate [your own policy and baseline](https://github.com/AliSajedifar/metrolith/blob/main/docs/USAGE.md#author-and-evaluate-policy). Local PASS does not establish protected organizational approval.

The hosted Story/Explorer is a separate companion to the CLI's offline HTML report. See the [website guide](https://metrolith.dev/guide) for server-side processing.

## Does the review budget change the result?

In an [exploratory comparison on three projects](https://github.com/AliSajedifar/metrolith/blob/main/docs/TEMPORAL_BACKTESTING.md#reproduce-the-comparison-on-real-history), the observed lead switched with the budget. The last two columns show the mean difference in hits per cutoff, **cognitive complexity minus prior edits**. A positive gap favors cognitive complexity.

| Project | Eligible function observations | Review 10 functions | Review up to 20% of code lines |
|---|---:|---:|---:|
| Black | 1,863 | +1.57 | −1.69 |
| Flask | 1,726 | +0.10 | −3.08 |
| Requests | 1,264 | +0.10 | −1.17 |

A hit means a selected function's normalized body changed in the next 50 first-parent commits. Each project contributed six cutoffs. The same function can appear more than once.

**How certain is the lead?** In Flask, 45 outcomes were unknown. The Top 10 gap could range from −0.21 to +0.26, so either ranking could lead. These figures describe later edits and cannot establish defect risk or a universally better metric.

Two more cases show why the unit of analysis matters.

- In [Black](https://github.com/AliSajedifar/metrolith/blob/main/docs/METRIC_SENSITIVITY.md#reproduce-a-change-in-black), the same method fell from 37 to 35 in CC and rose from 40 to 43 in cognitive complexity.
- In [Texar](https://github.com/AliSajedifar/metrolith/blob/main/docs/COMPLEXITY_REDISTRIBUTION.md#reproduce-the-texar-extraction), a caller's CC fell from 8 to 3. All seven decision and Boolean increments persisted across the caller and extracted helper.

## Quickstart from PyPI

For the published CLI and bundled tutorial, use a separate, active CPython 3.13 environment. Git is required for analysis in 4.0.x.

```console
git --version
python -m pip install metrolith
metrolith --version
metrolith example run --local
```

To pin the CLI to 4.0.1, use `python -m pip install "metrolith==4.0.1"`. Version 4.1.0 reads 1.12 Runs from 4.0.x and writes [Artifact Schema 1.13.0](https://github.com/AliSajedifar/metrolith/blob/main/docs/ARTIFACT_CONTRACTS_V35.md#reading-current-csv-tables).

## Documentation and citation

- [Documentation map](https://github.com/AliSajedifar/metrolith/blob/main/docs/README.md) · [Architecture](https://github.com/AliSajedifar/metrolith/blob/main/docs/ARCHITECTURE.md) · [Reproducibility](https://github.com/AliSajedifar/metrolith/blob/main/docs/REPRODUCIBILITY.md)
- [Development](https://github.com/AliSajedifar/metrolith/blob/main/docs/DEVELOPMENT.md) explains the locked setup in `requirements/release-verification.lock` and full verification with `tools/release_verify.py`.
- [Publication history](https://github.com/AliSajedifar/metrolith/blob/main/docs/PYPI_PUBLISHING.md) · [Changelog](https://github.com/AliSajedifar/metrolith/blob/main/CHANGELOG.md) · [Report an issue](https://github.com/AliSajedifar/metrolith/issues)

The deprecated `archlens`/`arch-bench` commands and frozen ArchLens format identifiers remain compatibility contracts.

When citing Metrolith, use the [software citation](https://github.com/AliSajedifar/metrolith/blob/main/CITATION.cff) and include the exact revision used. For the clone above, run `git -C metrolith-src rev-parse HEAD`.

**Ali Sajedifar** · [Apache-2.0](https://github.com/AliSajedifar/metrolith/blob/main/LICENSE) · `its.alisajedifar@gmail.com`
