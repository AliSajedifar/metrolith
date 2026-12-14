<a name="metrolith"></a>
<h1>
  <img src="https://raw.githubusercontent.com/AliSajedifar/metrolith/af49510a0d44dd14cb18e11ec86aaee0a3bfa57c/docs/assets/Logo.png" width="64" height="64" align="absmiddle" alt="">
  Metrolith
</h1>

[![PyPI](https://img.shields.io/pypi/v/metrolith)](https://pypi.org/project/metrolith/)
[![Build & smoke](https://github.com/AliSajedifar/metrolith/actions/workflows/package-smoke.yml/badge.svg?branch=main)](https://github.com/AliSajedifar/metrolith/actions/workflows/package-smoke.yml?query=branch%3Amain)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache--2.0-blue.svg)](https://github.com/AliSajedifar/metrolith/blob/main/LICENSE)

**Evidence, not scores.**

Metrolith is a local-first, multi-language static-analysis CLI. It produces versioned code metrics and offline reports so you can investigate a source tree, inspect complex functions, and compare changes between revisions. You choose which duplication analyses, history studies and policy rules to run.

In **4.1.0** you can [follow a function through Git history](https://github.com/AliSajedifar/metrolith/blob/main/docs/FUNCTION_EVOLUTION.md), [compare metric rankings](https://github.com/AliSajedifar/metrolith/blob/main/docs/METRIC_SENSITIVITY.md), [test a review budget against later edits](https://github.com/AliSajedifar/metrolith/blob/main/docs/TEMPORAL_BACKTESTING.md) and [trace decisions through Python refactorings](https://github.com/AliSajedifar/metrolith/blob/main/docs/COMPLEXITY_REDISTRIBUTION.md). Each study records its inputs, exclusions and matching limits. Save JSON once to reopen the study offline.

**Languages:** Python, Java, JavaScript/TypeScript and Go. Parsing and measurement coverage are language-specific.

[Try online](https://metrolith.dev/#try) · [Explore a recorded demo](https://metrolith.dev/demo) · [Install from PyPI](https://pypi.org/project/metrolith/) · [Read the guide](https://github.com/AliSajedifar/metrolith/blob/main/docs/USAGE.md)

## Three questions to start with

- **What is in this source tree?** Inspect languages, files, code size, classes/structs and methods/functions alongside inclusion reasons and explicit measurement coverage.
- **Where should I look more closely?** Read callable complexity, then request lexical or structural duplication evidence separately. Their populations overlap, so adding group counts can double count code.
- **What changed between revisions?** Use Diff for revision or Run comparisons and Changed Code for explicit base and head revisions.

For how these pieces fit together, see [Architecture](https://github.com/AliSajedifar/metrolith/blob/main/docs/ARCHITECTURE.md).

## Run the 4.1.0 examples

Use **CPython 3.13** (`>=3.13,<3.14`, tested on 3.13.9) and an empty directory outside the source tree. The four research commands first appear in 4.1.0. If `metrolith --version` reports 4.0.x, install this source tree in a fresh environment. In the commands below, `../metrolith` is the directory containing this version of `pyproject.toml`. Substitute its actual path.

**PowerShell** with CPython 3.13 on PATH

```powershell
python --version
python -m venv metrolith-user
& "./metrolith-user/Scripts/python.exe" -m pip install "../metrolith"
$env:PATH = "$((Resolve-Path './metrolith-user/Scripts').Path);$env:PATH"
metrolith --version
metrolith doctor --format text
metrolith example run --local
```

**Ubuntu or another POSIX shell**

```bash
python3.13 -m venv metrolith-user
. ./metrolith-user/bin/activate
python -m pip install "../metrolith"
metrolith --version
metrolith doctor --format text
metrolith example run --local
```

Installation may download dependencies. The installed example runs offline. Metrolith 4.1.0 can analyze ordinary directories outside Git and run the local tutorial without Git. Install Git on PATH for worktrees, committed revisions, history, remote acquisition and the Git examples below. For an editable installation with exact dependency hashes, follow [Development](https://github.com/AliSajedifar/metrolith/blob/main/docs/DEVELOPMENT.md#reproducible-source-setup).

## Quickstart from PyPI

To try the latest release, use a fresh, active CPython 3.13 environment in an empty directory. Check Git availability first because 4.0.x requires it even for directory snapshots.

```console
git --version
python -m pip install metrolith
metrolith --version
metrolith doctor --format text
metrolith example run --local
```

To reproduce a study that used the previous release, run `python -m pip install "metrolith==4.0.1"` in a separate environment. Record the package version, Python version and source revision with the results.

The bundled example measures **22 code lines, 2 source files, 0 classes/structs and 4 methods/functions**. Zero classes is a measured result. Open `summary.md` in the printed Run directory to inspect the values and coverage.

Metrolith 4.1.0 writes [Artifact Schema 1.13.0](https://github.com/AliSajedifar/metrolith/blob/main/docs/ARTIFACT_CONTRACTS_V35.md#reading-current-csv-tables) and reads 1.12 Runs from 4.0.x. Use the newer reader to compare old and new results. See [source selection](https://github.com/AliSajedifar/metrolith/blob/main/docs/USAGE.md#select-the-source-state) and [comparing and reproducing Runs](https://github.com/AliSajedifar/metrolith/blob/main/docs/REPRODUCIBILITY.md#comparing-runs).

Next, change to your project's source directory and run the following command in the same shell.

```console
metrolith analyze . --workspace "../metrolith-results"
```

Choose an output workspace outside the analyzed source. This command prints a new **Run directory** for your project under `WORKSPACE/metrolith-output/runs/`. `metrolith analyze .` also works; its default workspace is `METROLITH_HOME` or the current directory. Analysis reads source and writes outputs/cache state in the workspace. See [source modes and locations](https://github.com/AliSajedifar/metrolith/blob/main/docs/USAGE.md#select-the-source-state).

## Evidence and boundaries

Directory snapshots, working snapshots and exact Git revisions record different source identities. A working snapshot is not proof of committed bytes. A **Policy** contains your rules; a **Ratchet** compares selected measurements with a retained baseline and chosen tolerances. Neither supplies universal quality thresholds. Local PASS does not establish protected organizational approval.

`pip install metrolith` installs the CLI and offline reporting. The hosted Story/Explorer is a separate companion to the CLI's offline HTML report. Local source processing and the website's server-side repository processing have different privacy and feasibility boundaries; see the [website guide](https://metrolith.dev/guide).

## Read your first Run

Open `summary.md` in the Run directory for the source you want to inspect. Each invocation prints its own path; use your project's path when reading your project.

Replace `RUN` below with the printed directory, keeping quotes:

```console
metrolith report "RUN"
metrolith explain "RUN"
metrolith validate "RUN"
```

`report` writes the derived offline view at `RUN/report.html`; open it in a browser. `explain` describes recorded scope and availability. `validate` checks required artifacts and cross-file consistency; it does not rerun analysis or prove source authenticity. Keep the Run's JSON/CSV evidence and fact sheets with the report.

Completion does not mean every measurement is complete. Read **partial**, **unavailable**, **not requested**, and **not applicable** separately from measured zero. Optional analyses are not all executed by `analyze`.

## Trace a function through Git history

From a local repository with at least five commits on its first-parent chain, measure the last four transitions once and reuse the saved evidence.

```console
metrolith evolution . --base HEAD~4 --head HEAD --history --workspace "../evolution-results" --format json --output "../evolution-results/history.json" --progress
metrolith evolution --from-json "../evolution-results/history.json" --format html --output "../evolution-results/history.html"
metrolith evolution --from-json "../evolution-results/history.json" --format csv --output "../evolution-results/observations.csv"
```

Open `history.html` and select **Hidden increase**. In [one Metrolith commit](https://github.com/AliSajedifar/metrolith/blob/main/docs/FUNCTION_EVOLUTION.md#inspect-a-real-change), the cyclomatic complexity of `extract_candidates` rose from 14 to 17 while `_python_candidate` fell from 13 to 10. The file total stayed at 169.

Each pair includes cyclomatic and cognitive changes, source locations and matching evidence. Use `--function NAME` on the saved report to follow a candidate across a move or rename. Measurement covers changed files by default. Add `--all-files` to the first command to include untouched files at every transition.

The [function evolution guide](https://github.com/AliSajedifar/metrolith/blob/main/docs/FUNCTION_EVOLUTION.md) includes a six-commit example, explains matching limits and shows how to analyze the CSV.

## Would a different metric change the review list?

Use `metrolith sensitivity` to rank the same functions by cyclomatic complexity, cognitive complexity and
other measurements. Start with a snapshot or reuse the Git history saved above.

```console
metrolith sensitivity . --metrics cc,cognitive,nesting --top-k 3,5,10 --workspace "../sensitivity-results"
metrolith sensitivity --from-json "../evolution-results/history.json" --format html --output "../sensitivity-results/priorities.html"
```

In [one Black commit](https://github.com/AliSajedifar/metrolith/blob/main/docs/METRIC_SENSITIVITY.md#reproduce-a-change-in-black),
the two complexity measures select the same three functions at K = 3. At K = 5
one function changes. Open **Increases** to see a different decision. One
method fell from 37 to 35 in cyclomatic complexity and rose from 40 to 43 in
cognitive complexity.

The [metric sensitivity guide](https://github.com/AliSajedifar/metrolith/blob/main/docs/METRIC_SENSITIVITY.md) includes a
two-commit example, exact tie bounds and reproducible JSON and CSV exports.

## Which review list would have found more later edits?

In a fresh directory, create 13 local commits and compare review lists at three points in time.

```console
python -m examples.backtest_demo store
metrolith backtest store --lookback 3 --horizon 3 --budgets 1,3,20%,50% --format json --output backtest.json
metrolith backtest --from-json backtest.json --format html --output backtest.html
```

Open `backtest.html` and switch from **Top 1** to **20% NLOC**.
In this example cognitive complexity leads when the list is limited to one
function. The number of prior edits leads under the code volume limit.
Inspect `quote` for an edit that a later commit reverted and `legacy_limit`
for an outcome that could no longer be observed.

The [budget-aware temporal backtesting guide](https://github.com/AliSajedifar/metrolith/blob/main/docs/TEMPORAL_BACKTESTING.md)
shows how to [reproduce the comparison on Black, Flask and Requests](https://github.com/AliSajedifar/metrolith/blob/main/docs/TEMPORAL_BACKTESTING.md#reproduce-the-comparison-on-real-history)
and inspect Metrolith's own history. A hit means a later edit to a selected
function body.

## Where did the decisions go?

An extracted helper can make a caller look simpler while leaving every
condition in the system. The command `metrolith lineage` follows
explicit Python Extract Method and Inline Method mappings across Git commits.
It shows which predicates have unique matches, which repeat, and how the
review list changes when a group must be inspected in full.

In a fresh directory, generate the repository and a reviewed event file.

```console
python -m examples.lineage_demo shop-study
metrolith lineage shop-study/shop --base HEAD~6 --events shop-study/events.json --horizon 2 --budgets 1,3,50% --format json --output lineage.json
metrolith lineage --from-json lineage.json --format html --output lineage.html
```

Open `lineage.html`. The two callers share `shipping`, so the group counts
its cost once. Only that helper changes over the next two commits.
The [complexity redistribution guide](https://github.com/AliSajedifar/metrolith/blob/main/docs/COMPLEXITY_REDISTRIBUTION.md)
also reproduces a real extraction in Texar where the caller's CC fell from
8 to 3 while all seven decision and Boolean increments persisted.

## Choose your next path

- **Using Metrolith:** [Documentation map](https://github.com/AliSajedifar/metrolith/blob/main/docs/README.md), [Usage and full command reference](https://github.com/AliSajedifar/metrolith/blob/main/docs/USAGE.md), [Examples](https://github.com/AliSajedifar/metrolith/blob/main/examples/README.md).
- **Understanding evidence:** [Architecture](https://github.com/AliSajedifar/metrolith/blob/main/docs/ARCHITECTURE.md), [recorded walkthrough](https://github.com/AliSajedifar/metrolith/blob/main/docs/RECORDED_WALKTHROUGH.md), [reproducibility](https://github.com/AliSajedifar/metrolith/blob/main/docs/REPRODUCIBILITY.md).
- **Contributing:** [Development](https://github.com/AliSajedifar/metrolith/blob/main/docs/DEVELOPMENT.md) preserves the hash-locked source setup. Build & smoke checks Ubuntu packaging, the local example and the four installed research commands.
- **Maintaining releases:** [Publication record and procedure](https://github.com/AliSajedifar/metrolith/blob/main/docs/PYPI_PUBLISHING.md). Deliberate full qualification uses `tools/release_verify.py` and `requirements/release-verification.lock`.

The deprecated `archlens`/`arch-bench` commands and frozen ArchLens format identifiers remain compatibility contracts.

## License, citation and contact

[Apache-2.0](https://github.com/AliSajedifar/metrolith/blob/main/LICENSE) · [Software citation](https://github.com/AliSajedifar/metrolith/blob/main/CITATION.cff) · [Issues](https://github.com/AliSajedifar/metrolith/issues)

Maintainer: **Ali Sajedifar** — `its.alisajedifar@gmail.com`.
