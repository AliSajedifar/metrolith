# Metric sensitivity

Would another metric put different functions on the review list? In
[one Black commit](#reproduce-a-change-in-black), the same method fell from
37 to 35 in cyclomatic complexity and rose from 40 to 43 in cognitive
complexity. The two rankings still agreed on the top three functions.

`metrolith sensitivity` compares metrics on the **same observations**.
A snapshot supports rankings and threshold decisions. A Git comparison also
supports change rankings, direction counts and threshold crossings. Each
result can be saved as JSON, inspected in a self-contained HTML report and
exported as two complementary CSV tables.

[Local experiment](#try-a-six-function-experiment) · [Choose inputs](#choose-a-population) · [Review budgets](#review-budgets) · [Thresholds](#thresholds-and-directions) · [Exports](#export-and-verify)

Use [Metrolith 4.1.0](../README.md#run-the-410-examples) with CPython 3.13.
Git comparisons require Git on PATH and locally available revisions.
The [research walkthrough](RESEARCH_WORKFLOW.md) shows how to reuse a
history for ranking, backtesting and refactoring analysis.

## Try a six-function experiment

From a new directory outside the source tree, run the installed
[example generator](../examples/sensitivity_demo.py). It creates two commits
in a new repository and refuses to replace an existing directory.

```console
python -m examples.sensitivity_demo orders
metrolith sensitivity orders --base HEAD~1 --head HEAD --workspace study-results --metrics cc,cognitive,cc-no-boolean --top-k 1,2,3,5 --threshold cc=4 --threshold cognitive=4 --format json --output study-results/orders.json
metrolith sensitivity --from-json study-results/orders.json --format html --output study-results/orders.html
metrolith sensitivity --from-json study-results/orders.json --function eligible --format markdown
```

Open `study-results/orders.html` and choose **Cyclomatic vs Cognitive**.
The example uses deliberately small limits to demonstrate crossings. They
are illustrative, with no recommendation to apply them to other software.

| Function | Cyclomatic | Cognitive | What changes |
|---|---:|---:|---|
| `eligible` | 5 → 4 | 4 → 6 | Leaves the cyclomatic flag and enters the cognitive flag |
| `delivery` | 1 → 2 | 0 → 1 | Increases under both metrics |
| `can_redeem` | 6 → 6 | 2 → 2 | Has the highest cyclomatic score at head |
| `priority` | 3 → 3 | 3 → 3 | Ranks second under cognitive complexity |
| `postage` | 3 → 3 | 2 → 2 | Ties with different functions under the two metrics |
| `subtotal` | 1 → 1 | 0 → 0 | Stays in the denominator |

1. Select **Highest scores** and **K = 1**. The first list contains `can_redeem`.
   The second contains `eligible`. The overlap is zero. One replacement changes
   two memberships.
2. Select **K = 3**. Each list must break a tie. Depending on these choices
   they share two or three functions. Including every boundary tie gives four
   functions on each list, all shared.
3. Switch to **Increases**. Only `delivery` rises by cyclomatic complexity.
   Cognitive complexity flags `delivery` and `eligible`. Select the **down / up**
   cell of the direction table to find the opposite changes.
4. Expand `can_redeem` to inspect the decomposition. A single decision and
   four Boolean operators give `1 + 1 + 4 = 6`. The alternative
   `cc-no-boolean` gives `1 + 1 = 2` on the same measurement.
5. The level rankings have Spearman ρ = 0.72058824 and Kendall τ-b =
   0.64285714. Neither coefficient alone tells you whether a fixed review
   budget picks the same functions.

## Choose a population

Supply exactly one input. Each live analysis writes ordinary Metrolith
Runs. Keep workspaces and exports outside the source tree. Use fresh output
paths for the commands below.

| Question | Input | Population |
|---|---|---|
| What should I inspect now? | `SOURCE` | Complete function measurements in a local directory or current worktree |
| What did a committed version look like? | `SOURCE --revision REF` | The exact committed tree, independent of dirty files |
| Can I reuse a completed analysis? | `--run DIR [--subject-key KEY]` | One selected repository from a finalized, readable Run |
| What changed in a patch? | `SOURCE --base REF --head REF` | Matched functions in changed files, including stable functions in those files |
| How did priorities vary across a history? | Add `--history` | One comparison per first-parent transition |
| How would another metric change an existing analysis? | `--from-json FILE` | The evidence already embedded in evolution or sensitivity JSON |

### Snapshots

```console
metrolith sensitivity orders --workspace study-results --format json --output study-results/live.json
metrolith sensitivity orders --revision HEAD --workspace study-results --progress
metrolith sensitivity orders --tracked-only --metrics cc,cognitive,nloc --workspace study-results
metrolith sensitivity --run PATH_TO_RUN --format html --output study-results/snapshot.html
metrolith sensitivity --run PATH_TO_COHORT_RUN --subject-key SUBJECT_KEY --top-k 5
```

- A worktree can include uncommitted changes and non-ignored untracked files.
  `--tracked-only` keeps the current contents of tracked files. Use `--revision`
  for a frozen tree. These choices are mutually exclusive.
- Replace `PATH_TO_RUN` with the directory containing `run_manifest.json` and
  `analysis.json`. With `--progress` the live snapshot command prints this
  location on stderr. In a cohort, copy the exact `subject_key` from `catalog.csv`.
- Run mode checks finalization, compatibility, the current metric and complexity
  contracts, subject identity, analyzed revision, content hashes, contribution
  and callable ledgers, and their projections in `analysis.json`. Inconsistent
  inputs fail. A measured file containing no functions is valid.
- Snapshots never synthesize an earlier version. Base values, difference ranks,
  directions, increases and threshold crossings stay absent.

### Git and offline replay

```console
metrolith sensitivity orders --base HEAD~1 --head HEAD --history --all-files --matching exact --max-steps 10 --by-language --workspace study-results --progress
metrolith evolution orders --base HEAD~1 --head HEAD --workspace study-results --format json --output study-results/evolution.json
metrolith sensitivity --from-json study-results/evolution.json --metrics cc,cognitive,nesting,nloc --top-k 1,3,5 --format json --output study-results/four.json
metrolith sensitivity --from-json study-results/four.json --metrics cc,cognitive --top-k 3 --format html --output study-results/two.html
```

Git mode uses [function evolution](FUNCTION_EVOLUTION.md) for revision resolution,
Run reuse and one-to-one matching. The default compares two endpoints.
`--history` requires the base on the head's first-parent chain. A merge compares
the merge commit with its first parent. `--max-steps N` limits the number of
transitions before measurement. Equal endpoints in history mode have no steps.

By default, the unit of analysis is a **matched function in a changed file**.
Some functions are unchanged. Restricting the population to rising scores would
hide flat-versus-rise disagreements. `--all-files` includes matches in untouched
measured files. This is a different research question and can add many double
zeros. Added, deleted, ambiguous and unavailable observations are tracked
separately. A missing match does not imply a complexity of zero.

`--matching symbol` uses the symbol strategy. The default `exact` also allows
exact correspondences. `similar` adds the opt-in approximate body strategy.
Metrics never decide identity. Review the matching basis and similarity before
drawing conclusions about a refactoring. To change the matching strategy, Git
range or file scope, produce new evolution evidence. Offline replay can change
metrics, budgets, grouping and thresholds without touching Git or running parsers.

To compare later edits under a fixed budget, pass the saved study to
[Backtest](TEMPORAL_BACKTESTING.md#replay-existing-evidence). The study must
contain a full first-parent, all-files history with body fingerprints.
[Lineage](COMPLEXITY_REDISTRIBUTION.md#reuse-existing-metrolith-history) can
also use that history with local Git objects and an event file to estimate
joint Top K membership for callers and helpers.

## Reproduce a change in Black

The [Black change](https://github.com/psf/black/commit/17f7f297efd29a9b4187af8420e88ca156c1d221)
is a real example where rank agreement and agreement about change tell
different stories. Use the `black` clone from the
[backtest replication](TEMPORAL_BACKTESTING.md#reproduce-the-comparison-on-real-history)
or any local clone of `psf/black` containing both commits. Run from its
parent directory. No checkout of either revision is needed.

```console
metrolith sensitivity black --base f7d552d9b7bd33f43edd0867757c27b1aa36c651 --head 17f7f297efd29a9b4187af8420e88ca156c1d221 --workspace study-results --metrics cc,cognitive,cc-no-boolean,nesting,nloc --top-k 1,3,5,10,20 --format json --output study-results/black.json
metrolith sensitivity --from-json study-results/black.json --format html --output study-results/black.html
metrolith sensitivity --from-json study-results/black.json --metrics cc,cognitive --function EmptyLineTracker._maybe_empty_lines --top-k 5
```

With the default changed-file scope and exact matching, Metrolith 4.1.0
measured 42 pairs. For cyclomatic versus cognitive complexity,
39 pairs were flat on both measures, two decreased on both and one moved
in opposite directions. Level Spearman ρ was 0.94374778. Signed-change
Spearman ρ was 0.33360423. The 39 double zeros are important context.

| Decision | Cyclomatic | Cognitive |
|---|---|---|
| `EmptyLineTracker._maybe_empty_lines` | 37 → 35 (−2) | 40 → 43 (+3) |
| Three highest scores | Same three functions | Same three functions |
| Five highest scores | Four shared plus `EmptyLineTracker.maybe_empty_lines` | Four shared plus `can_be_split` |
| Positive changes | None | `EmptyLineTracker._maybe_empty_lines` |

The leading underscore distinguishes two different methods. This case
demonstrates sensitivity in a deliberately chosen change. It cannot estimate
how often teams would encounter such a disagreement.

Expand `EmptyLineTracker._maybe_empty_lines` to see **why** the cyclomatic
score fell. Decision points increased from 16 to 19 while Boolean operators
fell from 20 to 15. The measured result changed from `1 + 16 + 20 = 37`
to `1 + 19 + 15 = 35`. Omitting Boolean increments would give 17 → 20.
This changes the direction of the decision on the very same method.

## Compare a whole revision of Metrolith

From a repository containing the original Metrolith revision, run

```console
metrolith sensitivity . --revision bb04e053ad35d6940779eaf1fd37a23b436c4ed5 --workspace ../study-results --metrics cc,cognitive,cc-no-boolean,nesting,nloc --top-k 1,3,5,10,20,50,100 --format html --output ../study-results/metrolith.html
```

The measured population contains 3,187 functions. Coverage is partial.
31 files have unavailable structural measurements. The cyclomatic and
cognitive rankings have Spearman ρ = 0.98356097. At K = 3 their intersection
is just one function, `validate_run`.

| Rank | Cyclomatic | Cognitive |
|---:|---|---|
| 1 | `validate_run` (136) | `validate_run` (225) |
| 2 | `collect_inventory_audits` (87) | `RepositoryInventory._build_record` (140) |
| 3 | `_reconcile_supplements` (84) | `_main` (125) |

At K = 20 the lists can share 14 or 15 functions. This is a result for the
stated measured population and its budgets. Changing file coverage, language
grouping or the revision may change it.

## Set the comparison

### Metrics and groups

Choose 2–9 distinct metrics with `--metrics`. The default is `cc,cognitive`.
A comma-separated list or repeated options work. Ledger column names are
accepted as aliases. Each unordered pair is compared once, in the order
supplied. All metrics rank larger values first. They keep their native scales.

| CLI name | Callable measurement | Interpretation |
|---|---|---|
| `cc` | `cyclomatic_complexity` | 1 + decision points + Boolean operators |
| `cognitive` | `cognitive_complexity` | Metrolith's contract-defined cognitive score |
| `cc-no-boolean` | Derived as `1 + decision_point_count` | Sensitivity to omitting the Boolean increments |
| `decisions` | `decision_point_count` | Count of decision points |
| `booleans` | `boolean_operator_count` | Count of Boolean operators |
| `nesting` | `max_nesting_depth` | Deepest measured nesting |
| `condition` | `max_condition_operator_count` | Maximum operator count in a condition |
| `parameters` | `formal_parameter_count` | Number of measured formal parameters |
| `nloc` | `nloc` with complete measurement | Non-comment lines of code |

`cc-no-boolean` is a named counterfactual. It changes no stored measurement
or policy. It ranks identically to `decisions` and has the same differences.
A given absolute threshold can still produce different flags after the +1.

A candidate must have every selected metric on every required side. A
missing parameter count or incomplete NLOC removes that candidate from
**every** ranking in its group. Inspect `coverage` and `withheld`. Rerunning
with fewer metrics can change the denominator even for the same metric pair.
Use one common metric list for comparisons intended to hold coverage fixed.

| Choice | Effect |
|---|---|
| `--pooled` | Default, one group per snapshot or Git step across languages |
| `--by-language` | One group for each represented language within a step |
| `--language Python` | Restrict computation to one language, even if it has no matches |
| `--function NAME` | Limit displayed details to a simple or qualified name |
| `--path FILE` | Limit displayed details to an exact repository-relative path |

The five languages are Go, Java, JavaScript, Python and TypeScript. Language
grouping changes the budget allocation. For example, K = 5 per language can
select more functions than K = 5 across the project. Separate groups can help
avoid confounding different language conventions.

Complete files without functions retain a zero-sized language group.
In `--by-language` mode a file side without a known language appears under
`Unassigned` when its measurements are unavailable.

Name and path filters apply after computing rankings. In a history they
follow linked tracks, including earlier names. When both are given they
must match the same observation somewhere in the track. Unpaired rows are
filtered separately. Unavailable file records retain their file-level scope.
Filters affect text, Markdown, HTML and detail CSV. The CLI refuses detail
filters for full JSON and summary CSV.

### Review budgets

`--top-k 1,5,10,20` is the default. Choose up to 20 distinct positive
integers no larger than 2,147,483,647. Repeated options are combined and
sorted. K is a capacity per metric, group and queue.

- **Highest scores** ranks all compared head or snapshot values.
- **Increases** ranks strictly positive changes. If a metric has two increases
  and K = 5, it selects two functions. A flat score never fills a vacancy.
- **Change ranks** and change correlations use the full signed difference
  (head minus base), including decreases and zeros. The positive prefix gives
  the increases queue.

Tied observations store an inclusive rank interval. A group of three tied
functions after two higher scores has ranks 3–5. At K = 4 each is a
`boundary_tie`. For a fixed budget, two of the three enter the list.
`required` means present in every valid selection. `outside` means too low.
`not_increased` marks nonpositive changes.

The report shows two distinct tie policies.

1. **Fixed budget.** Take all required observations and exactly enough
   boundary observations to fill the available places. Report the smallest
   and largest possible overlap of the two lists. Ties can be resolved
   independently. Even identical tied rankings can have a nonzero maximum
   number of changed memberships. The minimum indicates unavoidable differences.
2. **Including ties.** Admit every possible boundary member. The review list
   can exceed K. Report both, left only, right only and neither. Jaccard
   overlap is `both / (both + left_only + right_only)`. An empty union yields
   `null`. A value of zero implies two lists with a nonempty union and no
   shared observations.

For lists of sizes `a` and `b` and overlap `i`, the number of changed
memberships is `a + b − 2i`. This is the size of the symmetric difference.
The maximum overlap gives the minimum number of changed memberships.
When both lists have K entries, divide changed memberships by two to
count replacements. Unequal lists need not change in pairs.

<details>
<summary>How the exact overlap bounds are obtained</summary>

Let `A` and `B` be the required sets, `X` and `Y` the optional sets, and
`s` and `t` the remaining slots. Each side has disjoint required and optional
sets. Let `f = |A ∩ B|` and `h = |X ∩ Y|`.

For the minimum, put as many optional members as possible outside the other
side's potential list. The remaining counts are
`u = max(0, s − |X ∖ (B ∪ Y)|)` and
`v = max(0, t − |Y ∖ (A ∪ X)|)`. Each of the `h` shared optional members can
absorb one of those choices without creating an overlap. The rest hit a
required member or a shared member already selected. Thus the minimum is
`f + max(0, u + v − h)`.

For the maximum, consume up to `p = min(s, |X ∩ B|)` and
`q = min(t, |Y ∩ A|)` choices that meet opposite required members. These
give one overlap per slot. Each additional overlap needs a shared optional
member and one slot on each side. The maximum is
`f + p + q + min(h, s − p, t − q)`.

The [tests](../tests/test_sensitivity_statistics.py) compare these formulas
with all legal selections in 38,879 pairs of abstract boundaries on at most
four observations.

</details>

### Thresholds and directions

There are no implicit thresholds. Supply `--threshold cc=10 --threshold cognitive=15`
to study two explicit choices. Each integer limit is between zero and
2,147,483,647. The trigger is strictly greater than the limit. Equality
belongs on the unflagged side.

| Decision | Rule for a metric with limit T |
|---|---|
| `above` | head > T |
| `entered` | base ≤ T and head > T |
| `cleared` | base > T and head ≤ T |

Per-metric counts are available with one limit. Pairwise decision tables
require a limit for each member. For Git comparisons, the direction table has
left-metric rows and right-metric columns, each ordered down, flat and up.
`opposite` counts the two up/down cells. `different` also includes cases
where exactly one side is flat. `increase_disagreements` counts exactly one
positive change. A decrease versus a flat score is a direction disagreement
with no increase flag.

The report also gives the **exact stability interval** for each supplied
limit. With strict comparison, each unflagged score `v` requires `T ≥ v`
and each flagged score requires `T < v`. Intersect these constraints for
all observations and both Git endpoints within the supported integer range.
The result is the widest interval preserving every flag and crossing for
that metric. A neighboring cutoff just outside either end changes at least
one observation. Select it in HTML to see which observations change. The
original flags and ranks remain visible. A pair counts once even if both
endpoints change. Empty groups have no estimated interval.

In the orders example, cognitive limit 4 can rise to 5 without changing any
decision. A limit of 6 clears the head flag on `eligible`. A limit of 3 also
flags its base, so the change no longer enters a new flag. The summary CSV
stores bounds in `left_lowest_limit` and `left_highest_limit` and their
right-side equivalents. Corresponding `lower_affected` and `higher_affected`
columns give the counts at the nearest cutoffs outside that interval.

A sensitivity check can vary one choice at a time on saved data. For example,
these commands change just the cyclomatic cutoff. At 4, `eligible` leaves
the flag. At 3 it stays above the limit.

```console
metrolith sensitivity --from-json study-results/orders.json --threshold cc=4 --threshold cognitive=4 --format summary-csv --output study-results/at-four.csv
metrolith sensitivity --from-json study-results/orders.json --threshold cc=3 --threshold cognitive=4 --format summary-csv --output study-results/at-three.csv
```

### Rank agreement

The [statistics implementation](../modules/sensitivity/statistics.py) computes
descriptive coefficients within each group. A function's rank interval
midpoint is its [average rank among ties](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.rankdata.html).
[Spearman ρ](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.spearmanr.html)
is the Pearson correlation of the two vectors of midranks.

[Kendall τ-b](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.kendalltau.html)
uses counts of concordant pairs `C`, discordant pairs `D`, pairs tied only
on the left `L` and pairs tied only on the right `R`. The coefficient is
`(C − D) / sqrt((C + D + L) (C + D + R))`. Pairs tied on both sides are
counted separately. A Fenwick tree counts discordances in O(n log n) time
per pair. The runtime has no SciPy dependency.

Both coefficients are `null` with a named reason for fewer than two observations
or either constant ranking. A genuine zero is retained. JSON and CSV keep up
to eight decimal places. The review views round for display. No hypothesis
tests, confidence levels or quality weights are inferred.

## Export and verify

```console
metrolith sensitivity --from-json study-results/orders.json --format csv --output study-results/measurements.csv
metrolith sensitivity --from-json study-results/orders.json --format summary-csv --output study-results/decisions.csv
metrolith sensitivity --from-json study-results/orders.json --metrics cc,cognitive --limit 3 --format markdown --output study-results/brief.md
metrolith sensitivity --from-json study-results/orders.json --format json --output study-results/replayed.json --timings
```

| Format | Contents |
|---|---|
| `text` (default) or `markdown` | Overall coverage, every group and metric pair, budgets, threshold and direction counts, and selected details. `--limit N` defaults to 10 details per pair. Detail membership uses the smallest requested K. |
| `html` | An offline review with a group selector, metric pairs, budgets, direction table or rank plot, threshold decisions, search and expandable evidence. JavaScript enables filtering. A static summary remains available. |
| `json` | Complete versioned evidence, including the immutable comparison settings for this result and the source measurements required to replay it. |
| `csv` | One row per function observation and metric, including withheld and unpaired observations. Unavailable file sides have one placeholder row each. |
| `summary-csv` | One row per group, metric pair and budget. Level and change correlations, directions and threshold counts repeat across budgets. Select one K before aggregating those fields. |

CSV uses UTF-8, a header, LF and blank fields for unavailable values.
Formula-like labels are escaped for spreadsheets. Numeric deltas remain
numeric. `level_by_budget` and `increase_by_budget` contain entries such as
`1=outside|3=boundary_tie|5=required`. Join a matched row back to Git
evidence by step and match index. A `track_id` can appear at multiple steps.
Neither a display order nor a spreadsheet label is a persistent identity.

The summary counts group-local decisions. In a history the same function
may contribute many observations. Overall Jaccard uses summed intersections
and unions. Overlap bounds sum over independent group choices. The report
never averages rank correlations or ranks raw metrics across revisions.

### Python API

Run from the same directory as the example. This reopens the saved study,
checks its original settings and results first, and computes a second
comparison on the same evidence.

```python
from pathlib import Path

from archlens_json import EVIDENCE_JSON_LIMITS, load_file
from modules import sensitivity

saved = load_file(
    Path("study-results/orders.json"), source="orders", limits=EVIDENCE_JSON_LIMITS
)
sensitivity.validate_document(saved)
settings = sensitivity.options(
    previous=sensitivity.Settings.from_dict(saved["settings"]),
    metrics=["cc", "cognitive"], top_k=[1, 3], thresholds={},
)
study = sensitivity.analyze(saved, settings)
assert study["source_sha256"] == saved["source_sha256"]
pair = study["groups"][0]["pairs"][0]
assert pair["direction_counts"]["opposite"] == 1
at_three = pair["budgets"][1]["level"]
assert (at_three["min_overlap"], at_three["max_overlap"]) == (2, 3)
```

To start from an existing Run, call `sensitivity.read_snapshot(run_directory,
subject_key=key)` and pass its result to `sensitivity.analyze`. To measure
one local tree, call `sensitivity.measure_snapshot(path, config=config)`
with an `AnalysisConfig` and an optional `revision` or `tracked_only=True`.

### Evidence contract

- The standalone format is `metrolith-sensitivity`, format version `1.0.0`
  and `sensitivity_contract_version` `1.0.0`. The
  [registry](../modules/standalone_contracts.py) admits exact versions only.
- `source` embeds validated `metrolith-evolution` JSON or a `callable_snapshot`
  projection. `source_sha256` covers that whole object serialized with sorted
  keys, ASCII escaping, comma and colon separators and no final newline.
  It binds an input for comparing studies. It cannot authenticate its origin.
  Save original Runs, Git objects and configuration for independent replication.
- `settings` records ordered metrics, increasing budgets, explicit limits,
  grouping and language. A replay inherits these settings. Supplying a new
  threshold list replaces all saved limits. `--no-thresholds` clears them.
  Changing metrics retains only inherited limits for metrics still selected.
- Each `groups` entry has a step, language, coverage, withheld list, rankings
  and pair results. A step is zero-based or `null` for a snapshot. A pooled
  group has `language: null`. Rankings are descending blocks
  `[score, [source indices]]`. For a snapshot, indices flatten the stored
  file and row order. For Git, each index addresses `steps[step].matches`.
  Gaps are allowed after language selection and missing-value exclusion.
- The validator reconstructs the result and requires exact reconciliation
  of fields, types and values. Original evidence is validated before any
  reanalysis. Canonical serialization uses compact JSON with one final LF.
  Within the same build, replaying the same study with identical settings
  and display options produces byte-identical exported files. Object key
  order in the input does not affect the result.
  The reader and writer enforce the same [evidence limits](../archlens_json.py),
  including 512 MiB and ten million total items. For a large history, partition
  it into adjacent first-parent ranges sharing one endpoint, or reduce the
  requested metrics. Check the populations before combining groups.

### Runtime and exit status

Use `--progress` with live measurements. Use `--timings` for elapsed seconds
on stderr. Comparison and output timing are separate. Git acquisition time
includes its resolution and measurement phases. Timings stay out of JSON.

| Exit | Meaning |
|---:|---|
| 0 | Completed, including partial coverage and empty selections. Inspect `status`, `reasons` and coverage. |
| 1 | Unreadable or invalid evidence, analysis failure or rendering failure. |
| 2 | Invalid arguments or refused destination. |
| 3 | Source, revision or requested Git range unavailable. |

`--output` uses the project's atomic export path. Use `--overwrite` only
for an eligible existing destination. Consumed input files, authoritative
Run artifacts, Git administration and analyzed source files are protected.
Avoid distributing reports without reviewing names, file paths and revision
identifiers. The HTML has no external scripts, fonts or data requests.

## Study design checklist

- Specify the primary metrics, population, pairing strategy and K values
  before examining disagreements. Document why each threshold suits its metric.
- Report the denominator, excluded files, unmatched observations, withheld
  measurements and double zeros along with correlations.
- Distinguish an unavoidable review switch from a possible switch caused
  by tie resolution. Report how results change when ties are included.
- Inspect disagreements at the function level. A change from flat to down
  has a different consequence than one from down to up.
- Run a second analysis by language, scope or matching strategy as needed.
  Keep these populations labeled separately. An all-files history can
  repeatedly count unchanged functions, and neighboring steps are dependent.
- These decisions describe which functions a rule selects. Evidence about
  defects, effort or comprehension requires independently observed outcomes.
