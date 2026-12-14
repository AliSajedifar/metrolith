# Examples

## Follow an evolving function

Use [Metrolith 4.1.0](https://github.com/AliSajedifar/metrolith/blob/main/README.md#run-the-410-examples) with Git on PATH for the
four history examples. Use the same Python environment for `python` and
`metrolith`. Start in an empty directory outside any repository. The
[example generator](evolution_demo.py) creates its own local repository.

```console
python -m examples.evolution_demo demo-shop
metrolith evolution demo-shop --base HEAD~5 --head HEAD --history --workspace demo-results --format json --output demo-results/history.json --progress
metrolith evolution --from-json demo-results/history.json --format html --output demo-results/history.html
metrolith evolution --from-json demo-results/history.json --function estimate_fee --format csv --output demo-results/fees.csv
```

In the HTML report, search for `estimate_fee`. Its track continues as
`handling_fee` in a different file and shows a temporary CC peak. Two identical
JavaScript helper bodies demonstrate why a match can be ambiguous. See the
[function evolution guide](https://github.com/AliSajedifar/metrolith/blob/main/docs/FUNCTION_EVOLUTION.md) for a real-repository case.

## Compare the same functions under different metrics

Run this example in a fresh directory.
The [generator](sensitivity_demo.py) creates two local commits without a remote.

```console
python -m examples.sensitivity_demo orders
metrolith sensitivity orders --base HEAD~1 --head HEAD --workspace study-results --metrics cc,cognitive,cc-no-boolean --top-k 1,2,3,5 --threshold cc=4 --threshold cognitive=4 --format json --output study-results/orders.json
metrolith sensitivity --from-json study-results/orders.json --format html --output study-results/orders.html
```

Select **K = 1**. The highest cyclomatic score belongs to `can_redeem` and
the highest cognitive score belongs to `eligible`. At K = 3, tied scores allow
two or three functions to appear on both lists. The [guide](https://github.com/AliSajedifar/metrolith/blob/main/docs/METRIC_SENSITIVITY.md)
walks through the evidence and shows how to export the observations.

## Backtest three review decisions

Create the
[13-commit store](backtest_demo.py) in a new scratch directory.

```console
python -m examples.backtest_demo store
metrolith backtest store --lookback 3 --horizon 3 --budgets 1,3,20%,50% --format json --output backtest.json
metrolith backtest --from-json backtest.json --format html --output backtest.html
metrolith backtest --from-json backtest.json --format observations-csv --output observations.csv
```

The three cutoffs contain 33 function observations. Of the 32 eligible
observations, six show a later body edit, 25 stay stable and one loses its
match. The resulting `partial` status is intentional. See the
[guide](https://github.com/AliSajedifar/metrolith/blob/main/docs/TEMPORAL_BACKTESTING.md) for a step-by-step interpretation.

## Trace a shared helper and an inline operation

The [Lineage demo](lineage_demo.py) creates a seven-commit repository and a
separate reviewed event file. Run it in a fresh scratch directory.

```console
python -m examples.lineage_demo shop-study
metrolith lineage shop-study/shop --base HEAD~6 --events shop-study/events.json --horizon 2 --budgets 1,3,50% --format json --output lineage.json
metrolith lineage --from-json lineage.json --format html --output lineage.html
metrolith lineage --from-json lineage.json --format members-csv --output members.csv
```

The first group includes two callers and two helpers. The second group
inlines `discount`. Inspect the repeated shipping predicates under **Decision
sites** and the first body changes under **Follow-up**. The
[guide](https://github.com/AliSajedifar/metrolith/blob/main/docs/COMPLEXITY_REDISTRIBUTION.md) explains the
[event schema](lineage-events.schema.json), a [Texar mapping](lineage-texar.json)
and the [replication](lineage_replication.py) with [pinned revisions](lineage-cases.csv).

## Bundled local project

The beginner example is `local_project/app.py` and `local_project/web.js`.
Use CPython 3.13 (`>=3.13,<3.14`, tested 3.13.9). Metrolith 4.1.0 runs the
bundled example without Git. After installation, try it offline.

```console
metrolith example run --local
```

The command copies the packaged sources into controlled temporary storage and
runs the normal analysis pipeline. Read the printed Run path and follow this short journey:

1. Open `summary.md`: expect 22 code lines, 2 source files, 0 classes/structs and
   4 methods/functions with complete core measurements. Zero is an observed count.
2. Replace `RUN` with the printed directory in `metrolith report "RUN"` and open
   `RUN/report.html`. This offline report is derived from the Run evidence.
3. Run `metrolith explain "RUN"` to inspect scope and statuses, then
   `metrolith validate "RUN"` to check recorded consistency, without reanalysis.
4. Analyze your own source with `metrolith analyze . --workspace "../metrolith-results"`.
   Keep that workspace and your virtual environment outside the analyzed tree.

The hosted Story/Explorer is a separate companion to the offline HTML report.

From the source project you can use the same files directly:

```console
metrolith analyze examples/local_project --workspace ../metrolith-demo
```

`quickstart_repositories.csv` supports the existing optional `example run`
language selections. It contains exact frozen commits; network access or an
already populated cache is required. `input_template.csv` documents the CSV
columns for explicit repository-list workflows and is not an offline demo.

`ratchet-rules.json` is an illustrative rule array for `baseline capture`.
Choose your own tolerance. Capture requires a qualifying exact-revision Run;
the baseline's `.source-run/` sidecar and the current CLI ancestry limitation
are explained in [USAGE](https://github.com/AliSajedifar/metrolith/blob/main/docs/USAGE.md).

See the [PyPI quickstart](https://github.com/AliSajedifar/metrolith#quickstart-from-pypi)
and the [usage guide](https://github.com/AliSajedifar/metrolith/blob/main/docs/USAGE.md)
for quoted Run paths and the example wrapper's exit 1 on preflight refusal.
