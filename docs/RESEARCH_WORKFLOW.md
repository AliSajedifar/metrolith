# One refactoring, four research questions

A review of `quote` shows its cyclomatic complexity (CC) falling from **6 to 1**.
How much of that change survives when the review includes the new helpers?
Use one seven-commit repository to follow the function, compare rankings,
test a review budget and account for the extraction.

This is a **synthetic example**. It demonstrates how the choice of population
changes an answer. For observations from real projects, see the
[replication cases](#replication-cases).

## Set up the experiment

[Install Metrolith 4.1.0](../README.md#run-the-410-examples). Keep Git and the
environment's `python` and `metrolith` on PATH. Start in a new directory outside
a repository and run each block below in the same shell. No network is needed.

```console
python -m examples.lineage_demo shop-study
```

The [generator](../examples/lineage_demo.py) creates `shop-study/shop` and
`shop-study/events.json`. The latter records four explicit relationships
between callers and helpers. The first three analyses use only the repository
or measurements derived from it. The fourth also uses those relationships.

| Revision | Change |
|---:|---|
| 0 | `quote` and `delivery_estimate` both calculate shipping. |
| 1 | Extract `discount` and a shared `shipping` helper. |
| 2 | Change the express shipping rate. |
| 3 | Edit the documentation. |
| 4 | Inline `discount` into `quote`. |
| 5 | Increase the discount. |
| 6 | Edit the documentation again. |

## 1. Follow the function

```console
metrolith evolution shop-study/shop --base HEAD~6 --head HEAD --history --all-files --format json --output history.json
metrolith evolution --from-json history.json --function quote --format csv --output quote.csv
```

Open `quote.csv` and read the `cyclomatic_complexity` column in revision order.

| Revision | 0 | 1 | 2 | 3 | 4 | 5 | 6 |
|---|---:|---:|---:|---:|---:|---:|---:|
| CC | 6 | 1 | 1 | 1 | 3 | 3 | 3 |
| Cognitive complexity | 5 | 0 | 0 | 0 | 2 | 2 | 2 |

An endpoint comparison gives 6 → 3. The trajectory reveals the drop to 1
and the later increase. The change to the discount amount at revision 5 moves
neither metric. The body still changed.

`--history` follows first parents. `--all-files` includes untouched files,
so later review lists can include all eligible competitors. Keep the default
`exact` matching for this example. The [matching rules](FUNCTION_EVOLUTION.md#how-a-pair-is-proposed)
explain when a name or body supports a proposed link.

## 2. Compare two ways to rank the same functions

```console
metrolith sensitivity --from-json history.json --metrics cc,cognitive --top-k 1,3 --format json --output rankings.json
metrolith sensitivity --from-json rankings.json --format summary-csv --output scores.csv
```

Find `step=0` and `k=3` in `scores.csv`. The first transition has five
matched functions and two new helpers (`unpaired_head=2`). The two lists
can share **two or three** of their top three functions. Read
`level_min_overlap` and `level_max_overlap` together. A single tie-breaking
order could hide this uncertainty.

Changing K here reuses the measured population. To change the original
scope or matching strategy, build a new `history.json`.
[How tie bounds work](METRIC_SENSITIVITY.md#review-budgets)

## 3. Compare a ranking with what happened later

```console
metrolith backtest --from-json history.json --lookback 2 --horizon 2 --budgets 1,3,50% --format json --output budgets.json
metrolith backtest --from-json budgets.json --format observations-csv --output observed.csv
```

The command rebuilds the review population from the saved history. Each
cutoff uses two prior transitions for ranking and two later transitions
for follow-up. In `observed.csv`, compare rows by `cut` and `qualified_name`.

| Cutoff | Eligible | What happened next |
|---:|---:|---|
| 2 | 5 of 7 | `quote` changed at revision 4. Both helpers were too new for the default cohort. |
| 4 | 6 of 6 | `quote` changed at revision 5 even though its CC stayed at 3. |

These rows describe all candidates. Count a hit for a review strategy only
when a **selected** function has an observed body edit. To inspect the
actual budgets, run the following command and open `budgets.html`.

```console
metrolith backtest --from-json budgets.json --format html --output budgets.html
```

Compare Top 1 with the 50% code budget. The [backtest guide](TEMPORAL_BACKTESTING.md#decide-before-observing-the-future)
covers the eligibility rules, ties, unknown outcomes and decision hashes.

## 4. Account for the helpers

```console
metrolith lineage shop-study/shop --history-json history.json --events shop-study/events.json --horizon 2 --budgets 1,3,50% --format json --output groups.json
metrolith lineage --from-json groups.json --format html --output groups.html
```

Binding events requires the local Git objects. Lineage checks the history
against the repository and locates Python decision sites. Once `groups.json`
exists, the second command can reopen it offline on its own.

Open `groups.html` and select the extraction at revision 1. The two callers
share `shipping`, so the complete group counts that helper once.

| What you count | Before | After | Change |
|---|---:|---:|---:|
| CC of `quote` | 6 | 1 | −5 |
| Sum of both callers' CC | 10 | 2 | −8 |
| Sum of CC across callers and distinct helpers | 10 | 9 | −1 |
| Decision and Boolean increments across that group | 8 | 5 | −3 |

Each function contributes one base point to CC. After extraction, four
functions contribute four base points, leaving `9 − 4 = 5` increments.
Two increments have unique matches in `discount`. Repeated shipping conditions
make the others ambiguous. Under **Follow-up**, `shipping` changes one commit
later while the callers stay stable through the two-commit horizon.

The mapped group has a different cutoff and membership rule from the backtest.
It can include a just-created helper. The [event contract](COMPLEXITY_REDISTRIBUTION.md#supply-relationships)
explains how to supply reviewed or detector-produced relationships for your own project.

## Replication cases

| Question to investigate | Pinned example |
|---|---|
| Can two opposing changes cancel in a file total? | [Metrolith](FUNCTION_EVOLUTION.md#inspect-a-real-change) |
| Can two metrics disagree about the direction of one edit? | [Black](METRIC_SENSITIVITY.md#reproduce-a-change-in-black) |
| Does the comparison depend on the review budget? | [Black, Flask and Requests](TEMPORAL_BACKTESTING.md#reproduce-the-comparison-on-real-history) |
| Can an extraction retain all decision increments? | [Texar](COMPLEXITY_REDISTRIBUTION.md#reproduce-the-texar-extraction) |

For a study of your own, record the [inputs and decisions](REPRODUCIBILITY.md#report-a-history-study)
and keep the JSON alongside the exact commands. Report missing observations
and ambiguous correspondences with the results.
