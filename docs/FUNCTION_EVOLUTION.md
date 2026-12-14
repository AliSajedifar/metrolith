# Function evolution across Git history

In [one change to Metrolith](#inspect-a-real-change), a function's cyclomatic
complexity (CC) rose by three and a second function's fell by three. The file
total stayed at 169. `metrolith evolution` measures committed trees and proposes
one-to-one correspondences so you can inspect a rename, move or temporary peak.

[Six-commit demo](#try-a-six-commit-example) · [Real change](#inspect-a-real-change) · [Options](#options-and-outcomes) · [Matching](#how-a-pair-is-proposed) · [CSV analysis](#analyze-the-csv)

Use [Metrolith 4.1.0](../README.md#run-the-410-examples) with CPython 3.13 and Git
on PATH. The 4.0.x releases predate this command. No extra runtime dependency
is required. All examples below use a local repository and an external workspace.

Planning to reuse the history? The [research walkthrough](RESEARCH_WORKFLOW.md)
shows which options preserve the evidence for all four analyses.

## Try a six-commit example

The [example generator](../examples/evolution_demo.py) creates a disposable
shop repository in a new directory. Run these commands outside your source
tree using the same environment for `python` and `metrolith`.

```console
python -m examples.evolution_demo demo-shop
metrolith evolution demo-shop --base HEAD~5 --head HEAD --history --workspace demo-results --format json --output demo-results/history.json --progress
metrolith evolution --from-json demo-results/history.json --function estimate_fee
metrolith evolution --from-json demo-results/history.json --format html --output demo-results/history.html
metrolith evolution --from-json demo-results/history.json --function estimate_fee --format csv --output demo-results/fees.csv
```

Open `demo-results/history.html` and select **Intermediate peak**. The first fee waiver adds a
decision while simpler shipping removes one. A documentation commit leaves
the path untouched. The fee function moves from `rates.py` to `fees.py` and
becomes `handling_fee`. A temporary rule raises its CC to 5 before it returns
to 2. Two JavaScript helpers have indistinguishable bodies, so their renames
are left ambiguous. This example uses synthetic commits with fixed dates.

The six CSV observations follow a single candidate identity.

| Revision | Name | CC | CC change | Evidence |
|---|---|---:|---:|---|
| r0 | `estimate_fee` | 1 | — | Initial observation |
| r1 | `estimate_fee` | 2 | +1 | Same symbol |
| r2 | `estimate_fee` | 2 | — | Observed again after an untouched step |
| r3 | `handling_fee` | 2 | 0 | Exact body across a move and rename |
| r4 | `handling_fee` | 5 | +3 | Same symbol |
| r5 | `handling_fee` | 2 | −3 | Same symbol |

Use `--all-files` when the question requires a measurement at **every**
transition, including commits that leave the source file untouched.

```console
metrolith evolution demo-shop --base HEAD~5 --head HEAD --history --all-files --workspace demo-results --format json --output demo-results/all.json
metrolith evolution --from-json demo-results/all.json --function apply_discount --format csv --output demo-results/discount.csv
```

The CC of `apply_discount` is 3 at all six revisions. In this example,
including untouched sources raises the pair count from 9 to 28. Both scopes
find two CC increases and two decreases. The r2 fee change now reads 0 because
the two measured observations were explicitly paired.

### Choose what to keep

| Next question | Evidence to save |
|---|---|
| Would another metric select different functions? | Pass the JSON to [Sensitivity](METRIC_SENSITIVITY.md#git-and-offline-replay). It keeps the matches, exclusions and step order. |
| Would the review list catch later edits? | Save `--history --all-files` with `--matching exact` or `--matching similar`. [Backtest](TEMPORAL_BACKTESTING.md#replay-existing-evidence) rebuilds the population and matches functions under its own linkage rule. |
| Did decisions move between callers and helpers? | Keep that same full history, the local Git objects and an explicit event file for [Lineage](COMPLEXITY_REDISTRIBUTION.md#reuse-existing-metrolith-history). |

## Inspect a real change

From the [installation directory](../README.md#run-the-410-examples), enter
the clone with `cd metrolith-src`. Any clone containing the two commits works.
Run the measurement once and use an unused output path.

```console
metrolith evolution . --base 045810d160b524b25f31e415eeeba5d176dca0a0 --head fba2097953a66ef5f8aca5acce782c1bdfca2bfb --workspace "../evolution-results" --format json --output "../evolution-results/evidence.json" --progress
```

Read the saved evidence as many times as needed. The next three commands
perform no Git traversal, parsing or measurement.

```console
metrolith evolution --from-json "../evolution-results/evidence.json" --path modules/duplication/candidates.py
metrolith evolution --from-json "../evolution-results/evidence.json" --function extract_candidates --format markdown --output "../evolution-results/review.md"
metrolith evolution --from-json "../evolution-results/evidence.json" --format html --output "../evolution-results/review.html"
```

Open `review.html` in a browser. The report is one offline file. The search
box accepts names, paths and SHA fragments, including names used earlier on a
track. Select **Hidden increase** to find a function whose cyclomatic
complexity (CC) rose while its file total or maximum did not rise. The
**File comparisons** table also shows the residuals and the conditional
minimum explained below. The interactive chart uses local JavaScript.
The summary and evidence tables remain readable with scripting disabled.

In the [example commit](https://github.com/AliSajedifar/metrolith/commit/fba2097953a66ef5f8aca5acce782c1bdfca2bfb),
`modules/duplication/candidates.py` has 18 measured functions on both
sides. The CC total stays at 169, maximum at 35 and lower median at 6.
Under Complexity Contract 2.0.0 the two changing symbols give these results.

| Candidate | CC | Cognitive | Decision points | Boolean operators |
|---|---:|---:|---:|---:|
| `extract_candidates` | 14 → 17 | 20 → 26 | 12 → 15 | 1 → 1 |
| `_python_candidate` | 13 → 10 | 13 → 10 | 7 → 5 | 5 → 4 |

The two CC changes cancel. The cognitive total rises from 239 to 242.
Both repository analyses report partial coverage, so the document reports
`partial` even though this particular file reconciles on both sides.
The tool makes no judgment about the desirability of the change.

## Follow a chain of commits

Choose a repository with five or more first-parent transitions.

```console
metrolith evolution . --base HEAD~5 --head HEAD --history --max-steps 5 --workspace "../evolution-results" --format json --output "../evolution-results/history.json" --progress --timings
metrolith evolution --from-json "../evolution-results/history.json" --format html --output "../evolution-results/history.html"
```

For a trajectory with CC values `1 → 2 → 3 → 2`, the net change is `+1`
and the observed peak is `3`. The **Intermediate peak** filter selects
trajectories whose highest CC exceeds both endpoints. A direct comparison
would only see `1 → 2`. A change that was fully reverted could even leave
the two endpoint trees identical.

| Question | Appropriate command |
|---|---|
| Which files and lines changed, and which measured spans overlap each side? | `metrolith changed` |
| Which repository or file measurements differ across two sources or existing Runs? | `metrolith diff` |
| Which measured files have repeated historical changes? | `metrolith hotspots` |
| Which functions can be paired, and how did each measurement change? | `metrolith evolution` |

### Range and cost

- **Direct**, the default, compares the requested base and head in that order.
  Divergent branches are allowed. There is no implicit merge base. Identical
  commit IDs produce one measured revision and zero transitions. Two distinct
  commits with identical trees produce one empty transition.
- **History** requires the base on the head's first-parent chain. A merge is
  compared with its first parent. The changes it introduces are visible as one
  step. There is no separate traversal of the merged branch. Both endpoints
  are included. Revisions run from `r0` to `rN` in ancestry order, independent
  of clock skew. Dates use the Git committer timestamp in UTC.
- The default history limit is **100 transitions**, hence at most 101 Runs.
  `--max-steps N` requires a positive integer and `--history`. An excessive
  range is refused before measurement. No truncated trend is reported.
- Use a repository root or bare local Git repository. The command resolves
  both references once, uses committed objects and never checks out a branch.
  Staged, unstaged and untracked changes are excluded. Reads use the original
  objects even when a local `git replace` ref exists. It requests no network
  acquisition. A shallow clone can answer a range entirely present locally.
  Missing objects and incomplete chains have explicit refusal reasons.
- Each distinct revision goes through the canonical metrics pipeline once.
  A middle revision supplies evidence for both neighboring comparisons.
  Budget for one complete Run per revision under `WORKSPACE/metrolith-output/runs/`,
  even on documentation-only commits. Runtime and disk usage can be substantial.
  Use `--progress` for per-commit updates on stderr. When a measurement fails
  and a Run directory is available, this also prints its local path. Inspect
  `run_status.json` and `logs/run.jsonl` there. The path stays out of the
  evidence document. `--timings` also writes only to stderr.
  Start with a small range, keep the JSON and use `--from-json` for repeated review.
- By default each step considers every function in the **changed files**.
  Untouched files supply no new pairs. A function that only occurs in untouched
  files has no trajectory in that range.
- `--all-files` adds untouched supported sources in scope on at least one side.
  The tool reads both ledgers independently. An unchanged Git object can still
  be affected by changes to project settings or attributes. This option also
  widens the population checked for duplicate bodies. A body unique among
  changed files may be ambiguous across the project. JSON size and memory
  usage grow with the number of functions times the number of transitions.
  Select this scope at measurement time. `--show-unchanged` only controls the
  presentation of stable pairs already present in the evidence.
- An absent trajectory alone says nothing about whether a function exists at
  a revision. Check the selected scope, file status and unpaired observations.

### Options and outcomes

| Option | Meaning |
|---|---|
| `SOURCE --base REF --head REF` | Measure two explicit commits or commit-ish references. |
| `--from-json FILE` | Strictly read and validate one saved evolution document. Mutually exclusive with a source and measurement/workspace options. |
| `--history [--max-steps N]` | Compare all consecutive first-parent commits in the bounded inclusive range. |
| `--all-files` | Include untouched measured files at every transition. Default scope is changed files. |
| `--matching symbol\|exact\|similar` | Select a correspondence strategy. The default is `exact`. |
| `--format text\|markdown\|html\|json\|csv` | Text is the default. JSON carries the full evidence. CSV exports observations for analysis. |
| `--function NAME` | Exact, case-sensitive simple name, qualified name or qualified name with the canonical signature, e.g. `"Bill.total(int)"`. |
| `--path FILE` | Exact repository-relative Git path with forward slashes. |
| `--show-unchanged` | Include pairs with no measured or identity changes in text/Markdown and open HTML on all candidates. |
| `--output FILE [--overwrite]` | Write atomically to a fresh destination or explicitly replace an eligible derived output. Omit for stdout. |
| `--workspace DIR` | Location for analysis state. The usual `--output-root`, `--cache-root` and `--temp-dir` overrides also apply. |

Selection happens **after** matching. A single observed endpoint must satisfy
both filters if both are supplied. A selected trajectory includes all its
linked steps, even after a rename or move. Summary counts and file aggregates
always describe the original scope. The three display options are refused
with JSON. CSV accepts the two selection filters and always includes stable
pairs, so `--show-unchanged` is refused. HTML includes stable tracks in the
**All candidates** view.

| Exit | Meaning |
|---:|---|
| 0 | Completed, including partial coverage, unresolved observations or no changes. |
| 1 | Git extraction/analysis failed, saved evidence was unreadable or invalid, or rendering failed. |
| 2 | Invalid invocation or protected/occupied export destination. |
| 3 | Source, revision or range unavailable. Check the first-parent chain, shallow state and step limit. |

When an analysis fails or a range is unavailable the diagnostic document
has reasons, no invented observations and a null summary. Replaying a saved
diagnostic preserves its outcome. An unreadable input file is rejected on
stderr. A complexity increase never determines the exit code.

Each Run records the Git version observed during its own preflight. If the
10-second version probe returns no version or encounters a transient failure,
Metrolith retries that probe once with a 30-second timeout. A missing
executable or a persistent failure produces `git_version_unavailable` before
measurement of that revision. Finalization uses the successful preflight
result. No prior Run supplies the version.

## How a pair is proposed

The measured population is the one defined by
[Complexity Contract 2.0.0](COMPLEXITY_CONTRACT_V2.md). It covers Python,
Java, JavaScript, TypeScript and Go with language-specific inclusion rules.
Evolution reads finalized file contributions and callable ledgers. Every
measurement comes from those ledgers. The optional syntax pass supplies
matching evidence only.

The matcher receives a symbol, an optional normalized body hash and optional
hashed syntax triples. It cannot see CC, cognitive values, line numbers or
row IDs. A `callable_row_id` identifies a row within one revision. Line spans
let a reviewer find the definition. Neither is used as cross-revision identity.
No pair may consume an observation twice.

| Strategy | Matching tiers in order |
|---|---|
| `symbol` | Require a unique key of path, language, callable kind, qualified name and signature discriminator. |
| `exact` | Also translate a file path for a unique identical-object deletion/addition. Then consider a unique exact normalized body among eligible populations of the same language and kind in the chosen scope. |
| `similar` | Add the optional reciprocal syntax-similarity pass below for eligible observations still unmatched. |

All three accept a unique same-symbol pair when its body changes. A
delete-and-replace under the same name can therefore look like continuity.
`exact` describes the fallback evidence. A reviewer still needs to check
semantic identity.
Overloads use the existing signature discriminator. Repeated keys and
positional row identities are held out as ambiguous. Equal bodies must be
unique on both sides, counting even rows already matched by symbol. Copies,
splits and merges do not create one-to-many links.

The syntax pass verifies that the Git blob bytes agree with the measured
content hash. Within that file, it binds a declaration through its name,
signature and body span only if unique. Python uses AST fields, omitting
comments, locations and an initial docstring. Java, JavaScript, TypeScript
and Go use tree-sitter body tokens, omitting comments and outside whitespace.
Identifier and literal changes remain visible. Missing or unmappable syntax,
empty bodies and byte mismatches can suppress body evidence. Consult
`body_status`. A failed parse on one side of a modified file cannot turn its
counterpart into a candidate move.

### Optional similarity

`--matching similar` considers sets of distinct hashed triples of consecutive
body tokens. For sets `A` and `B` the score is
`floor(20000 × |A ∩ B| / (|A| + |B|))` basis points. A result of `9000` means
90% Dice overlap. It is a lexical/structural similarity score, with no
probabilistic interpretation.

Each body needs 8–4,096 distinct triples. Larger bodies keep their exact
hash and skip fuzzy matching. A pair must be the reciprocal best choice,
score at least 7,500 and lead each runner-up by at least 1,000 basis points.
A similar-body link includes `similarity_evidence` with the two set sizes,
their intersection count and the runner-up scores in both directions. A null
runner-up means that direction had no second eligible candidate.
A competing score just below the threshold still counts. Ties are left
ambiguous. Groups above 50,000 candidate comparisons per language and kind
are marked unavailable, making the result partial. These are engineering
defaults. For empirical work, compare strategies and check a manually
annotated sample before treating the proposals as identities.

## Read the evidence

The [standalone registry](../modules/standalone_contracts.py) identifies
`metrolith-evolution` format `1.0.0` and matching contract `1.0.0`. Evolution
has its own validator. Existing Run schemas, Changed Code, Dossier, Policy,
Ratchet and SARIF retain their own admission rules.

| Field | Interpretation |
|---|---|
| `request`, `git`, `subject_key` | Requested references, mode, strategy, scope (`changed` or `all`), pinned SHAs, ancestry, shallow state and local subject identity. |
| `revisions[]` | Ordered commit and tree IDs, visible first parent, committer time, measurement status, scope hash and contract/policy identities. |
| `steps[].files[]` | Git change kind, object and content identities, file populations, aggregates, accounting, flags and bounds. An absent file side is null. |
| `steps[].matches[]` | Two observations, match `basis`, optional `similarity_bps`, identity changes and signed head-minus-base deltas. |
| `steps[].unresolved[]` | One observation, its side, a reason and a status of `unmatched`, `ambiguous` or `unavailable`. |
| `trajectories[]` | Document-local track ID, zero-based step/match references, sparse revision points, net change and observed peak for both measures. |
| `summary` | Counts across transitions. A function matched in five steps contributes five pairs. `changed_files` and `unchanged_files` also count per transition. |

Every eligible observation appears once on its side of a step. An unmatched
row can represent an addition, a removal or insufficient matching evidence.
It has no signed delta. A deleted path, failed comparison or ambiguous symbol
breaks continuity. Reusing the name later starts a new track. An unchanged
path can bridge a gap only when the same symbol and measured file bytes are
present again. Single observations with no links remain in `unresolved`.

For every pair, `delta` reports cyclomatic and cognitive complexity, decision
points, Boolean operators, maximum nesting depth, maximum condition operator
count, formal parameter count and NLOC. A missing measurement has a null
delta. CC satisfies `1 + decision_point_count + boolean_operator_count`.
An increase in one measure can accompany a decrease in the other.

### Analyze the CSV

CSV is a projection for analysis. Keep the JSON for validation, file
accounting, ambiguity and replay. A row is either a distinct trajectory point
or an unpaired observation for one side of a step. `revision` and `step`
start at zero. The timestamp is the Git committer time in Unix seconds.

| `observation_status` | Interpretation |
|---|---|
| `initial` | First point of a candidate track. No incoming pair or delta. |
| `paired` | Observation at the head of the indicated transition. `basis`, optional `similarity_bps` and `delta_*` describe the incoming pair. |
| `untouched` | Base observed after a gap on an untouched path. No delta is imputed across the gap. |
| `unmatched`, `ambiguous`, `unavailable` | The indicated step and side had no accepted pair. Inspect `reason`. Track ID and deltas are empty. |

Filter to `paired` to study the distribution of changes. For trajectories,
retain nonempty `track_id` values and group by document and track. Adjacent
matches share one middle point. A separate unpaired row can refer to that
same measurement on another transition. Never use row count as a count of
distinct functions. A selection without observations produces only a header.
Failures and unavailable requests also explain the reason on stderr.

Text labels render control characters visibly. Labels starting with a
spreadsheet formula marker or apostrophe after leading whitespace receive
one leading apostrophe. Negative numeric changes stay numeric. Use JSON
when the exact original path or label is required.

The following standard-library example reads the selected fee history.

```python
import csv

with open("demo-results/fees.csv", encoding="utf-8", newline="") as stream:
    points = [row for row in csv.DictReader(stream) if row["track_id"]]

assert len({row["track_id"] for row in points}) == 1
cc = [int(row["cyclomatic_complexity"]) for row in points]
print(cc, max(cc), cc[-1] - cc[0])  # [1, 2, 2, 2, 5, 2] 5 1
```

### File accounting

Only complete, nonempty, comparable file sides receive aggregate deltas.
A complete file without functions has count zero and null CC aggregates.
An unmeasured file has null count. Files outside measurement scope are
reported as excluded. A partially measured repository can still contain
complete comparable files. Check status and reasons at each level.

Within-file pairs include a unique exact file rename. Transfers between
different file units contribute to each file's residual along with unpaired
observations. The following equality must hold for every comparable file.

```text
head CC total − base CC total
  = increase_sum − decrease_magnitude + head_residual − base_residual
```

`increase_with_nonrising_total` and `increase_with_nonrising_max` are evaluated
only when there is a measured within-file CC rise. They are true when the
corresponding aggregate stays flat or falls, false when it rises and null
when the precondition is absent. A maximum in an unrelated file has no role.

### A sensitivity check independent of the proposed identities

Suppose all functions persist in the same file and the two populations are
complete, nonempty and equal in size. Across **all** one-to-one assignments,
the smallest possible number of strict CC increases is

```text
d = max over thresholds t of (count(head CC > t) − count(base CC > t))
```

Each excess value above a threshold forces an increase. To see the bound is
attainable, sort both lists ascending. The lowest `n − d` head values can be
paired with the highest `n − d` base values without a rise. A violation
would give a threshold with an excess larger than `d`. Pair the leftovers.
Allowing one arbitrary departure and one arrival reduces this minimum to
`max(0, d − 1)`. The corresponding sharp lower bound for ordered marginals
appears in [Lu, Ding and Dasgupta, Proposition 2](https://arxiv.org/pdf/1507.01542#page=9).
This use is descriptive and assumes no causal effect.

In the Metrolith example, two base values and three head values exceed 14.
At least one rise is forced if all 18 functions persist. With one replacement
the minimum is zero. The bound cannot identify which function rose. Equal
population size alone cannot establish persistence. See `witness`,
`all_paired_within_file` and `bounds_unavailable_reason`.

## Reproducible review

Save the exact JSON, the Git objects, the Program revision, the matching
strategy, the measured Runs and the environment. The document omits wall-clock
execution times, Run directories, authors, commit messages and source snippets.
It still contains paths, function names and hashes. Review those before sharing.

Export and replay use the same [strict JSON limits](../archlens_json.py).
These include a 512 MiB encoded size limit, a depth limit of 64, at most
10 million JSON items and valid UTF-8 text. For large repositories, try a
short changed-file comparison first. Split longer studies into ranges with
a shared boundary commit. Track IDs are local to each document.

To read a saved report in Python with Metrolith 4.1.0, run

```python
from archlens_json import EVIDENCE_JSON_LIMITS, load_file
from modules.evolution import validate_document

doc = load_file("demo-results/history.json", source="evolution", limits=EVIDENCE_JSON_LIMITS)
validate_document(doc)
for track in doc["trajectories"]:
    last = track["points"][-1]
    print(track["id"], last["qualified_name"], track["peak"]["cyclomatic_complexity"])
```

The [validator](../modules/evolution/validation.py) checks the declared
versions, revision chain, observation identities, deterministic matching tiers,
eligibility, counts, signed deltas, accounting, bounds, trajectory references
and summaries. It verifies optional scores and margins against the reported
triple counts and runner-up scores. Recomputing syntax
hashes, similarity rankings and Git history requires the source objects.
Internal consistency alone cannot authenticate a report. See the
[reproducibility matrix](REPRODUCIBILITY.md#standalone-output-contracts).

Run the focused checks from a development installation with the pinned test dependencies.

```console
python -m pytest -p no:cacheprovider tests/test_evolution_git.py tests/test_evolution_matching.py tests/test_evolution_contract.py
```
