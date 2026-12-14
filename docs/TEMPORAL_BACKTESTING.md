# Budget-aware temporal backtesting

Suppose you could review ten functions today. Would you find more functions
that change soon by choosing the most complex ones or the ones that changed
most often? What if you could review only 20% of the code?

`metrolith backtest` asks these questions at historical **cutoffs** in one
local Git repository. It fixes a shared population, ranks it using the
information available at the cutoff and follows the selected functions
through later commits. A **hit** means that a selected function had at least
one observed change to its normalized body. A function contributes at most one
hit per cutoff.

[Local experiment](#try-three-decisions-in-a-small-store) · [Real projects](#reproduce-the-comparison-on-real-history) · [Window design](#window-boundaries) · [Budgets](#set-a-review-budget) · [Replay](#save-inspect-and-replay)

Use [Metrolith 4.1.0](../README.md#run-the-410-examples) with CPython 3.13 and
Git on PATH. Work in a fresh directory. Measurement uses local objects.
Saved JSON can be reopened without Git or a source checkout.

## Try three decisions in a small store

The [generator](../examples/backtest_demo.py) creates a new repository with 13
commits, one day apart. Choose fresh file and directory names.

```console
python -m examples.backtest_demo store
metrolith backtest store --lookback 3 --horizon 3 --budgets 1,3,20%,50% --format json --output backtest.json
metrolith backtest --from-json backtest.json --format html --output backtest.html
metrolith backtest --from-json backtest.json --function quote --limit 3
```

Open `backtest.html` in a local browser. Compare `cognitive` with `past-edits`.
Select a budget and a cutoff. Expand a function to see its evidence commit,
matching basis and any moves. Filtering the details preserves the original
population, scores and inclusion probabilities.

| Budget | Cognitive hits | Prior edit hits | What happened |
|---|---:|---:|---|
| Top 1 | 1.00 | 0.50 | `quote` leads on cognitive complexity and changes in every window. |
| Top 3 | 1.12–1.15 | 1.12–1.15 | The same uncertain contribution cancels in the paired comparison. |
| 20% NLOC | 0.00 | 0.33 | `quote` alone exceeds this allowance. The default prefix rule stops there. |
| 50% NLOC | 1.00 | 1.12–1.16 | Prior edits reach more small functions on average. |

These are expected hits per nonempty window, rounded to two decimals, with
default tie settings. The interval varies unknown outcomes. The example
deliberately contains missing evidence. The three windows contain 33
function-cutoff observations, 32 eligible, six edited, 25 stable and one
unknown. The study is `partial` and exits successfully.

| Cutoff index | What to inspect |
|---:|---|
| 3 | `quote` changes at index 4 and returns to its former body at 5. The first edit counts. The rename from `rates.py` to `pricing.py` preserves the rate functions. |
| 6 | `legacy_limit` disappears before any observed edit. Its outcome is unknown. |
| 9 | `loyalty_credit` has just appeared. It lacks a complete lookback and is excluded from the established cohort. |

Try changing one assumption at a time.

```console
metrolith backtest --from-json backtest.json --packing skip --budgets 20% --cost-model nloc
metrolith backtest --from-json backtest.json --cohort entrants --metrics cognitive,nloc,random --top-k 1
metrolith backtest --from-json backtest.json --follow-matching symbol --format json --output symbols.json
metrolith backtest --from-json backtest.json --unit days --stride 3 --format markdown --output days.md
```

## Reproduce the comparison on real history

Use local clones named `black`, `flask` and `requests`. To acquire the
relevant histories, run the following network step from a fresh directory.
Skip it for projects you already have locally. You can run one project at a time.

```console
git clone --no-checkout --single-branch --branch 24.4.2 https://github.com/psf/black.git black
git clone --no-checkout --single-branch --branch 3.0.3 https://github.com/pallets/flask.git flask
git clone --no-checkout --single-branch --branch v2.32.3 https://github.com/psf/requests.git requests
```

Stay in the parent directory. Each analysis reads the last 350 first-parent
transitions at the indicated tag and includes both historical package roots.
Compare the resolved head with the pinned commit linked below. The defaults
use a 50-transition lookback, horizon and stride. No project build is needed.

```console
metrolith backtest black --head 24.4.2 --include black --include src/black --format json --output black.json
metrolith backtest flask --head 3.0.3 --include flask --include src/flask --format json --output flask.json
metrolith backtest requests --head v2.32.3 --include requests --include src/requests --exclude requests/packages --exclude src/requests/packages --format json --output requests.json
metrolith backtest --from-json black.json --format html --output black.html
metrolith backtest --from-json flask.json --format pairs-csv --output flask-pairs.csv
metrolith backtest --from-json requests.json --follow-matching symbol --format observations-csv --output requests-symbols.csv
```

With Metrolith 4.1.0, CPython 3.13.9, the pinned dependencies and default
settings, each project supplies six nonempty windows. The following table compares
**mean observed hits for cognitive complexity minus prior edits**.
Positive values favor cognitive complexity. Counts refer to function-cutoff
observations. The last column uses 512 shared draws with seed zero.

| Pinned project | Eligible | Edited | Unknown | Top 10 gap | 20% NLOC gap |
|---|---:|---:|---:|---:|---:|
| [Black](https://github.com/psf/black/commit/3702ba224ecffbcec30af640c149f231d90aebdb) | 1,863 | 166 | 14 | +1.57 | −1.69 |
| [Flask](https://github.com/pallets/flask/commit/c12a5d874c5a014495eb2db8a73f40037bc813ac) | 1,726 | 218 | 45 | +0.10 | −3.08 |
| [Requests](https://github.com/psf/requests/commit/0e322af87745eff34caffe4df68456ebc20d9068) | 1,264 | 82 | 0 | +0.10 | −1.17 |

**Check the uncertainty in Flask.** In `flask-pairs.csv`, filter to
`scope=mean`, `left=cognitive` and `right=past-edits`. At `budget=Top 10`
the estimated gap is +0.10. The `low` and `high` columns span −0.21 to
+0.26 as unknown outcomes vary. Either method could lead. For `20% NLOC`
the range is −3.92 to −2.77. Both ends favor prior edits. These bounds
address missing outcomes and do not measure sampling error across projects.

Across 18 cutoffs the two ten-function lists contain about 773 and 366 NLOC
respectively. Under a 20% NLOC cap they use about 936 and 932 NLOC and reach
14.3 and 34.0 functions. Review list size helps explain why the ordering
changes. At a 20% allowance with equal count and NLOC weights the paired
gap is −0.05, with bounds from −0.49 to +0.06. The available evidence
allows either ranking to lead. This is an exploratory comparison within
three Python projects. The choice of projects and settings limits what it
can establish.

### Look inside Metrolith

From the Metrolith repository root with the indicated commit available, run

```console
metrolith backtest . --head bb04e053ad35d6940779eaf1fd37a23b436c4ed5 --include modules/duplication --include modules/config.py --lookback 3 --horizon 3 --budgets 5,10,20% --format json --output metrolith-study.json
metrolith backtest --from-json metrolith-study.json --function extract_candidates --limit 3
```

The first two windows contain no observed edits. The last window records
two, `extract_candidates` and `_python_candidate`, both in `fba2097`.
[Function evolution](FUNCTION_EVOLUTION.md#inspect-a-real-change) explains
how their opposite complexity changes leave a file total unchanged.

## Choose a history

```console
metrolith backtest . --head HEAD --max-steps 350 --lookback 50 --horizon 50 --stride 50 --format json --output history-study.json --progress --timings
metrolith backtest . --base HEAD~100 --head HEAD --lookback 20 --horizon 20 --include src --exclude src/generated --by-language
```

- Use the repository root or a bare repository. `--head` defaults to `HEAD`.
  Without `--base` the reader takes up to `--max-steps` first-parent transitions
  ending at the resolved head. The default is 350 and the maximum is 10,000.
  With an explicit base, the entire range must fit and the base must be on
  the first-parent chain. A shallow repository can supply only its available
  history. The evidence records whether the repository is shallow.
- One transition joins two adjacent snapshots. Both endpoints are included.
  A merge contributes its change relative to parent one. Empty commits and
  documentation-only commits advance the clock. Files untouched during a
  transition remain in the population.
- Repeat `--include` to take the union of repository-relative files or
  subtrees. Repeat `--exclude` to subtract roots. Use case-sensitive paths
  with forward slashes. Roots match complete path components. The default
  covers supported files subject to Metrolith's inventory rules. Revisit
  moved source roots explicitly, for example `--include pkg --include src/pkg`.
- The reader uses committed Git blobs. It ignores uncommitted edits, the
  staging area and untracked files. It does not check out trees, execute
  repository code, fetch missing objects or create per-commit Runs.
  Archive rules such as `export-ignore` and `export-subst` can produce
  differences from an archive-based Run. Supported Git paths must be UTF-8
  and representable as unambiguous relative paths.
- File classification, metrics and syntax-body measurements share the
  production implementation. Explicit JavaScript dialect evidence can come
  from configuration files outside a selected subtree. It is evaluated at
  each revision. Measurements are reused within this invocation for the same
  path, file kind, Git object and dialect setting. The JSON identifies the Python
  runtime, parser packages, source-size limit and measurement contracts.
  Symlinks and submodules are excluded. Unavailable file evidence and
  exclusions are counted separately.

### Window boundaries

The default unit is `commits`. Index 0 is the oldest measured revision.
For lookback `L`, horizon `H` and stride `S`, the first cutoff is `L`, then
`L + S` and so on while `cut + H` exists. The default is `L = H = 50`.
An unspecified stride follows the horizon. With 351 commits the defaults
evaluate indices 50, 100, 150, 200, 250 and 300. The transition ending
at the cutoff belongs to the past. The next transition begins follow-up.

`--unit days` interprets all three lengths as multiples of 86,400 seconds
on the UTC committer clock. It requires known, nondecreasing timestamps.
The first cutoff is the first commit time at least `L` days after the oldest
snapshot. For a shared timestamp, use its last first-parent commit. The
lookback starts at the last snapshot at or before `cutoff time − L` days.
Follow-up includes changes through `cutoff time + H` days. The newest
commit must reach that time, even if the last observed change was earlier.
The next cutoff is the first available timestamp at least `S` days after
the previous cutoff. A fully covered quiet horizon can have no commits.
Use commit windows for skewed clocks.

To compare a 25-step horizon with an existing 50-step study, set
`--horizon 25 --stride 50` and join the shared cutoff SHAs. Shortening
the horizon can admit additional late cutoffs. Overlapping windows and
repeated functions create dependence even when the follow-up periods
are disjoint.

## Decide before observing the future

A cutoff starts with all measured functions in the chosen scope. Use
`--pooled` for one shared ranking, `--language Python` for one language or
`--by-language` for independent rankings, allowances and summaries within
each represented language. The five supported languages are Python,
JavaScript, TypeScript, Java and Go.

Each candidate needs a non-positional identity, a unique syntax-body
fingerprint binding, positive callable NLOC and all selected measurements.
A real zero score remains eligible. Missing scores never become zeros.
Count and size budgets share these requirements so their populations agree.
Exclusions include their reason and the revision at which the requirement
failed. Unmeasurable files have no complete function population to count.
Check file-level coverage as well as function counts.

| `--cohort` | Eligible population | Rankings |
|---|---|---|
| `established` (default) | Functions with a continuous measurable chain through the lookback | All |
| `snapshot` | Measurable cutoff functions, including those with a prior gap | Snapshot scores and baselines |
| `entrants` | Cutoff functions whose backwards chain first meets an absent file, unmatched symbol or entry from outside the scope during the lookback | Snapshot scores and baselines |

For `snapshot` and `entrants` the CLI drops history rankings from inherited
defaults. An explicit history ranking is rejected. All cohorts keep the same
cutoff schedule. A missing fingerprint, failed measurement or ambiguous link
alone cannot qualify an entrant. An unmatched rename, reappearance or
replacement can look like an entry, so the category describes what the
tracker saw. Inspect `prior_gap` and `prior_gap_sha` in the observations CSV.

### Rankings

Supply comma-separated names to `--metrics`. Repeat it to add more names.
Scores sort from highest to lowest. The default list is
`cc,cognitive,nloc,past-edits,cc-delta,shortest,random`.

| Ranking | Score at the cutoff |
|---|---|
| `cc`, `cognitive` | Callable cyclomatic complexity and cognitive complexity |
| `nloc`, `shortest` | Callable NLOC and its negative, respectively |
| `cc-no-boolean` | One plus decision points, an alternative formula from Sensitivity |
| `decisions`, `booleans` | Decision points and Boolean operator counts |
| `nesting`, `condition`, `parameters` | Maximum nesting, maximum condition operators and formal parameter count |
| `past-edits` | Number of adjacent body fingerprint changes in the lookback, including reversions |
| `cc-delta`, `cognitive-delta` | Signed cutoff score minus the corresponding score at the start |
| `recency` | One-based transition index of the last prior body change within the lookback, or zero for no change. Even in day windows this orders changes by commit. |
| `random` | A constant score, so every candidate belongs to one uniform tie |

The selector receives scores, costs, settings and a cutoff key. It has no
outcome argument. `decision_sha256` covers the starting and cutoff commits,
language, ordered eligible row IDs, NLOC, scores, budgets and integer
inclusion weights. Outcomes, the future head and follow-up matching choices
are absent from the hash. Keep the start and cutoff SHAs, scope and
decision settings fixed when testing for leakage. The whole source hash
can legitimately change when new history is appended.

### Identity and outcome

`--matching exact` reuses [Evolution](FUNCTION_EVOLUTION.md). Match unique
symbols first, accounting for an unambiguous exact file rename. A remaining
function may link by an exact normalized body unique on both sides within
language and callable kind. `--matching symbol` restricts linkage to unique
symbols at the same path. A name reused for a different implementation can
look continuous. A move combined with an edit may break continuity. Splits
and merges have no one-to-many link.

By default the two time directions use the same matcher. To vary follow-up
alone, use `--follow-matching symbol` or `--follow-matching exact`. Reset
the override with `--follow-matching same`. The earlier cohort and weights
remain fixed for each shared cutoff.

Python uses AST fields, omitting locations, comments and an initial
docstring. JavaScript, TypeScript, Java and Go use tree-sitter body tokens
without comments or surrounding whitespace. Changed identifiers and literals
can count. Some compatibility parses can yield metrics without a reliable
syntax fingerprint. Each eligible function reaches exactly one terminal state.

| Outcome | Stopping rule |
|---|---|
| `edited` | First linked transition with a changed normalized body, even if a later commit reverts it or removes the function |
| `unknown` | First loss of linkage or usable evidence before an edit. A later reappearance cannot fill this gap. |
| `stable` | Complete observation to the horizon with no body change |

Inspect `reason`, `revision`, `basis` and `moves`. For an explicit path scope,
a unique deletion and addition of the same Git blob across that boundary can
identify `moved_out_of_scope` or `prior_moved_into_scope`. Only the in-scope
path is recorded for the crossing. `file_absent` can cover deletion or a move
that could not be verified. Other reasons include `file_unavailable`,
`file_excluded`, `duplicate_symbol`, `duplicate_body`, `body_unavailable` and
`no_unique_counterpart`. All of these can limit inference about later edits.

## Set a review budget

```console
metrolith backtest --from-json backtest.json --top-k 1,3,5 --metrics cc,cognitive,past-edits,recency
metrolith backtest --from-json backtest.json --budgets 10%,20%,50% --cost-model hybrid --count-weight 25,50,75
metrolith backtest --from-json backtest.json --budgets 1,20%,50% --cost-model all --draws 1024 --seed 7
```

An integer always means a maximum number of functions. A whole percentage
uses the cost model. The defaults are `5,10,20,5%,10%,20%`, `--cost-model all`
and `--count-weight 50`. Explicit `--top-k` and `--budgets` replace inherited
budgets and combine with each other. Use distinct values. The maximum is
32 expanded budget settings. Percentages range from 1 to 100 and hybrid
weights from 1 to 99.

For `n` eligible functions with positive sizes `sᵢ` and total `T = Σsᵢ`,
a cost share is a fraction of the full eligible population.

| Model | Cost of function i | Consequence |
|---|---|---|
| Fixed `K` | One slot | Select `min(K, n)` functions. |
| `count` | `1/n` | At `p%` select `floor(p × n / 100)`. Zero slots is possible. |
| `nloc` | `sᵢ / T` | Spend at most `p%` of the eligible callable NLOC. |
| `hybrid` | `(w/100)/n + (1 − w/100) × sᵢ/T` | `w` is the share of total cost assigned to opening functions. |
| `all` | Evaluate each percentage separately under the three models | Fixed counts still appear only once. |

For a hybrid allowance, the implementation charges
`w × T + (100 − w) × n × sᵢ` against `p × n × T` using integers.
No function is split. `--packing prefix` stops at the first unaffordable
function. `--packing skip` continues down the list looking for functions
that fit. Both can leave budget unused. Compare actual `selected`, `nloc`
and `cost_pct`. Callable NLOC can overlap across nested functions. It is
a proxy for code volume. The hybrid parameter is a study assumption.
Neither unit measures elapsed review time.

### Ties and uncertainty

For a fixed count or a count percentage, let `r` slots remain in a boundary
tie of `t` functions. Each member has exact inclusion probability `r/t`.
Higher bands are fully included and lower ones receive zero. Uniform random
selection therefore has probability `K/n` when `K ≤ n`.

With different costs, the order within a tie can change which functions fit.
For a size-dependent budget below 100%, a tied ranking uses `--draws` shared
tie permutations per cutoff, default 512 and range 1–4096. Untied rankings,
count budgets and 100% budgets use exact decisions. The default `--seed` is 0.
Seeds range from 0 to 2,147,483,647.

The candidate order is path, then callable row ID. For trial `j` starting at
zero, shuffle that order using CPython `random.Random` seeded with
`metrolith-backtest-1|SEED|CUTOFF_SHA|GROUP|j`. Use the canonical language
name or `pooled` as the group. Stable descending sort by score gives a
uniform order within each tie. Sharing this shuffle between policies and
budgets makes their comparison paired. The inclusion probability is the
number of times the function was selected divided by the number of draws.
The JSON stores integer numerators and denominators.

For inclusion probabilities `qᵢ`, let `E` be the observed edits and `U`
the unknown outcomes in one window.

- Expected observed hits are `Σ(E) qᵢ`. The upper bound adds `Σ(U) qᵢ`.
- For policies A and B use `dᵢ = qᵢ(A) − qᵢ(B)`. Start at the observed
  difference `Σ(E) dᵢ`. Add `Σ(U) min(0,dᵢ)` for the lower bound and
  `Σ(U) max(0,dᵢ)` for the upper bound. An unknown function with identical
  inclusion probability cancels. Subtracting separate marginal intervals
  can overstate uncertainty.
- A window favors A when the paired lower bound is positive and B when the
  upper bound is negative. Two zero endpoints mean a tie. Every other case
  is unresolved. The verdict uses integer weights before output rounding.
- Expected precision bounds divide each hit bound by the expected number
  selected. This is a ratio of expectations. Observed recall divides observed
  hits by all observed edited functions. An empty denominator yields a null
  value, represented by a blank CSV cell.
- `hits_mcse` and `difference_mcse` estimate Monte Carlo standard errors for
  observed hits and their paired difference. For `D` draws, take the sample
  standard deviation of per-draw hits or paired gaps and divide by `√D`.
  An analytical estimate contributes zero sampling variance. A single
  sampled draw cannot estimate its own error and produces null. Independent
  cutoff streams give the standard error of a mean as
  `√Σ(error²) / scored_windows`. Rerun close comparisons with more draws and
  several seeds.

Means give each nonempty window equal weight within a language group.
Precision and recall averages use only defined values. Check the denominator
columns `scored_windows`, `precision_windows` and `recall_windows`. Coverage
totals include exclusions, unknowns and empty windows. The same function can
occur at several cutoffs. The reported bounds vary missing binary outcomes
conditional on the estimated weights. They are **not confidence intervals**.
The Monte Carlo errors describe tie sampling alone. Neither quantity
estimates generalization across projects.

## Save, inspect and replay

The [research walkthrough](RESEARCH_WORKFLOW.md) connects a complete
history to a backtest and a refactoring study. For reviews triggered by
an extraction or inline operation, [Lineage](COMPLEXITY_REDISTRIBUTION.md#reuse-existing-metrolith-history)
checks the supplied history against local Git objects and compares single
function and whole-group costs. It uses event cutoffs and a seeded order.
The tie estimators above apply to Backtest.

```console
metrolith backtest --from-json backtest.json --format observations-csv --output observations.csv
metrolith backtest --from-json backtest.json --format csv --output decisions.csv
metrolith backtest --from-json backtest.json --format summary-csv --output rankings.csv
metrolith backtest --from-json backtest.json --format pairs-csv --output contrasts.csv
metrolith backtest --from-json backtest.json --format json --output replayed.json
```

| Format | Contents |
|---|---|
| `text` (default), `markdown` | Coverage, means, one paired contrast, cutoff counts and up to `--limit` detail rows, default 10 |
| `html` | Self-contained comparison chart, policy table, cutoff timeline and function evidence. JavaScript runs locally. A static summary remains available if scripting is disabled. |
| `json` | Complete, independently versioned study with embedded historical measurements |
| `observations-csv` | One row per measured cutoff function, including exclusions, prior scores, terminal reason and evidence commit |
| `csv` | One eligible function × ranking × budget per row with score, rank interval, numerator, denominator and probability. Each excluded function appears once with blank decision fields. |
| `summary-csv` | One ranking per budget and window, plus equal-window means |
| `pairs-csv` | Unordered ranking pairs in the supplied metric order. The sign is left minus right. Per-window verdicts become counts of wins, losses, ties and unresolved windows in the means. |

Filter aggregate CSV files by `scope` before combining rows. `window` and
`mean` represent different levels. Empty cohorts retain a coverage row.
A one-ranking study has no pairs to compare. For observations and long
decisions, `evidence_offset` is the terminal or exclusion revision index
minus the cutoff index, measured in transitions even in day windows.
Spreadsheet-sensitive text is escaped in CSV. Use JSON for exact identities.

`--function` accepts a simple name, qualified name or qualified name with
its signature discriminator. `--path` selects an exact path. Both filters
refer to the cutoff and apply after ranking. They are available for text,
Markdown, HTML and the two detail CSVs. JSON and aggregate CSVs always
describe the complete study. Use `--output` for an atomic UTF-8 export and
`--overwrite` only to replace an eligible destination. Existing backtest
JSON inside a measured source tree must pass full replay validation before
replacement. Progress and timing messages go to stderr with `--progress`
and `--timings`.

### Replay existing evidence

A saved study inherits its settings. Override the choices you want to test.
A new `--metrics` list or budget list replaces the corresponding saved list.
Matching, cohort, window design, cost, packing and seed can all change
offline. Measurement choices including path scope and Git refs require a new
Git measurement. A replay without overrides regenerates canonical JSON
byte for byte when the input is canonical and the runtime is compatible.

You can also import [Evolution](FUNCTION_EVOLUTION.md) evidence or a
[Sensitivity](METRIC_SENSITIVITY.md) study containing that same history.

```console
metrolith evolution store --base HEAD~12 --head HEAD --history --max-steps 12 --all-files --matching exact --workspace evolution-runs --format json --output full-history.json
metrolith backtest --from-json full-history.json --lookback 3 --horizon 3 --budgets 1,3,20%,50% --format json --output imported.json
metrolith sensitivity --from-json full-history.json --format json --output rankings-study.json
metrolith backtest --from-json rankings-study.json --lookback 3 --horizon 3 --top-k 1
```

The input must have at least one transition, first-parent history,
all-files scope and body evidence from `exact` or `similar` matching.
The importer rebuilds each measured population including unresolved
observations and recomputes matches with the backtest strategy. A
changed-files comparison would omit untouched candidates. A single Run
or snapshot cannot supply future outcomes. Original documents are validated
before any settings override.

### JSON contract and Python API

`metrolith-backtest` has format version `1.0.0` and
`backtest_contract_version` `1.0.0`. It also records the Evolution matching
contract and program version. It is a standalone artifact outside the Run
schema family.

- `source` embeds a catalog of measured file versions and a sequence of
  revision deltas. Replay `removed` paths and then `changed` file indices
  in order. `source_sha256` covers canonical source evidence. Imported
  histories preserve the original Evolution digest as `origin_sha256`.
  Keep the original file for auditing that import. A digest checks internal
  consistency. Independent Git provenance still requires the source objects.
- In `windows`, `start`, `cut` and `end` are zero-based revision indices.
  Each function `ref` is a pair `[file_index, row_index]` into
  `source.files[file_index].rows[row_index]`. `observations` hold prior
  evidence, scores and outcomes. `excluded` records the remaining measured
  candidates. `results[j]` corresponds to `budgets[j]`. A policy's `counts`
  align with the eligible observations only. Divide by `denominator`.
- `summary` contains coverage totals, file version counts, exclusion and
  unknown reasons, plus grouped mean results. `status` and `reasons`
  distinguish a usable partial analysis from an unavailable study.

```python
from dataclasses import replace
from pathlib import Path

from archlens_json import EVIDENCE_JSON_LIMITS, load_file
from modules import backtest
from modules.config import AnalysisConfig

source = backtest.measure(Path("store"), config=AnalysisConfig.from_env())
study = backtest.analyze(source, backtest.Settings(lookback=3, horizon=3))
backtest.validate_document(study)
saved = load_file(Path("backtest.json"), source="study", limits=EVIDENCE_JSON_LIMITS)
settings = backtest.Settings.from_dict(saved["settings"])
other = backtest.analyze(saved, replace(settings, follow_matching="symbol"))
assert [w["decision_sha256"] for w in saved["windows"]] == [
    w["decision_sha256"] for w in other["windows"]
]
print(backtest.render_csv(other, fmt="pairs-csv").splitlines()[0])
```

### Diagnostics and limits

| Exit | Meaning |
|---:|---|
| 0 | Complete or partial study. Inspect `reasons` for empty cohorts, unavailable files, missing measurements, inherited partial evidence or unknown outcomes. |
| 1 | Invalid evidence, incompatible study, resource limit or evaluation error |
| 2 | Invalid argument combination or refused destination |
| 3 | History could not be resolved or lacked a complete window. The diagnostic has no fabricated decisions. |

An insufficient-history JSON retains the measured source, so shortening the
window can recover it. Missing Git objects require a new measurement. Window
design errors such as a skewed committer clock in day mode require a different
unit or range. If a study exceeds the bounded JSON reader or the decision,
link, comparison or simulation limits, shorten the range, narrow its source
roots, increase the stride or use fewer rankings, budgets or draws.

The initial estimate assumes every cutoff function qualifies. When that
estimate exceeds a decision, comparison or sampling limit, Metrolith checks
the actual cohorts before ranking. This extra pass uses only the cutoff
measurements and their lookback links. It never consults future edits.

- The 4,000,000-cell limit counts one cell per eligible function, ranking
  and budget. Each excluded function needs one record at that cutoff.
- The 400,000-comparison limit counts ranking pairs per budget for scored
  windows. An empty cohort produces no comparisons.
- The 300,000,000-visit limit counts eligible functions times draws for
  each tied ranking that uses a size-dependent budget below 100%. The same
  permutation serves several budgets. Exact rankings consume no draws.

History traversal, active snapshots, temporary permutation storage and the
serialized evidence retain independent bounds. Increasing `--stride` reduces
the number of cutoffs. Changing the cohort or selected rankings changes the
research question.

For example, the following design evaluates entrants at every eligible commit
in a saved history. It preserves the saved lookback, horizon and budgets.

```console
metrolith backtest --from-json backtest.json --stride 1 --cohort entrants --metrics cc,cognitive,nloc,shortest,random --format json --output entrants.json
```

## Plan a defensible comparison

1. Choose projects, pinned commits, scope, outcome, cohorts, first-parent
   window lengths, primary ranking pair and primary budget before inspecting
   results. Separate exploratory examples from held-out projects.
2. Keep the primary decision fixed while varying follow-up matching. Compare
   decision hashes on the same cutoff SHAs. Report the first loss of evidence,
   exclusions and observed edits by project.
3. Compare count, volume and mixed budgets. Include random, shortest-first,
   recency and size baselines. Repeat the size comparisons with different
   seeds and both packing rules. Report actual volume and number selected.
4. Inspect samples of edited, stable, unknown and excluded cases against Git.
   For a validation study, have two reviewers label identity and edit evidence
   independently and document disagreements.
5. Present per-project and per-window results. Use the project as the sampling
   unit when estimating across-project variability. A future edit alone says
   nothing conclusive about defects, maintainability, effort saved or the
   causal effect of a review.
