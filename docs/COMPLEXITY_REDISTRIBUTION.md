# Refactoring-aware complexity redistribution

What happened to the decisions in a function whose cyclomatic complexity fell?
An extraction can move them into a helper, consolidate repeated conditions or
coincide with unrelated edits. `metrolith lineage` separates changes in the
caller, the connected group and the underlying decision sites. It also checks
which functions a review budget would actually cover.

[Local experiment](#try-it-in-a-new-directory) · [Event formats](#supply-relationships) · [Review costs](#realized-review-and-cost) · [Texar case](#reproduce-the-texar-extraction) · [Benchmark](#reproduce-the-benchmark)

**What you supply.** Use [Metrolith 4.1.0](../README.md#run-the-410-examples)
with CPython 3.13, Git on PATH and local Python history. Supply extraction
or inline relationships from a review or a detector. The example below
includes the relationships, so you can run it without installing a detector.

Lineage reads local Git objects in a regular or bare repository. It creates
no worktree or analysis Run and makes no network requests. A saved Lineage
study can be checked and replayed without the repository, detector or event
files. See the [combined study](RESEARCH_WORKFLOW.md) for a comparison with
function-level rankings and backtesting.

## Try it in a new directory

```console
python -m examples.lineage_demo shop-study
metrolith lineage shop-study/shop --base HEAD~6 --events shop-study/events.json --horizon 2 --budgets 1,3,50% --format json --output lineage.json
metrolith lineage --from-json lineage.json --format html --output lineage.html
metrolith lineage --from-json lineage.json --format markdown --output lineage.md
```

The [generator](../examples/lineage_demo.py) creates seven small commits and
four reviewed relations in a separate JSON file. Open `lineage.html` and
select the extraction at the second commit.

- `quote` and `delivery_estimate` both delegate to `shipping`. Only `quote`
  delegates to `discount`. Three relations form one group with two callers
  and two distinct helpers.
- **Decision sites** shows two unique crossings into `discount`. The shipping
  conditions occur twice before and once afterwards. Six earlier increments
  and three later increments stay ambiguous. Picking a source by line order
  would imply more certainty than the evidence supports.
- **All measures and changes** shows caller CC dropping from 10 to 2. Group
  CC falls from 10 to 9, while CC above base falls from 8 to 5. The group has
  two extra function base points and three fewer increments.
- **Top K** shows that the highest CC belongs to a helper after extraction.
  **Review costs** shows why selecting it does not pay for all four functions.
  With Top 1 and prefix packing the complete group cannot fit.
- **Follow-up** shows the first edit in `shipping` at step +1. The callers
  and the other helper reach +2 unchanged. Switch to the inline group at the
  fifth commit. `discount` is now a parent-side helper. The two increments
  move back to `quote`, and a later change to `quote` is visible at +1.

The example deliberately consolidates repeated syntax. These are synthetic
review labels, suitable for checking arithmetic and interfaces.

## Specify the history

```console
metrolith lineage . --base PARENT --head CHILD --events reviewed-events.json --format json --output pair.json
metrolith lineage . --base OLDEST --head LAST_OBSERVED --events events.json --horizon 50 --cohort established --lookback 1 --format json --output study.json --progress --timings
```

Replace the uppercase names with local Git references. The history is
inclusive, in first-parent order. A merge is compared with parent one.
The first revision has index 0. An event with child index `t` connects
`t − 1` and `t`. Its review cutoff is exactly `t`. Multiple events may share
a cutoff. Further commits are used only for follow-up at earlier cutoffs.

| Option | Meaning |
|---|---|
| `--head REF` | Last measured snapshot, including any follow-up. Defaults to `HEAD`. |
| `--base REF` | Oldest snapshot. Without this option, read the latest transition by default. |
| `--max-steps N` | Latest N transitions when base is omitted. With a base, cap the explicit range, default 350. Maximum 10,000. |
| `--include ROOT`, `--exclude ROOT` | Repeatable repository-relative file or directory roots. Use forward slashes. The scope also changes peers and costs. |
| `--events FILE` | Required for a fresh measurement. Repeat to combine sources. |
| `--events-format auto` | Detect the adapter per file, or set `reviewed`, `refactoringminer` or `benchmark` for every input. |
| `--tool-version BUILD` | Record a detector build or benchmark revision if absent. A conflicting detector version is an error. Reviewed files carry their own metadata. |
| `--repository OWNER/NAME` | Generate GitHub blob links pinned to the commit and line range. Omit for local path and line references only. The label is supplied by the user. |

### Reuse existing Metrolith history

```console
metrolith evolution . --base OLDEST --head LAST_OBSERVED --history --all-files --matching exact --format json --output history.json
metrolith lineage . --history-json history.json --events events.json --horizon 10 --format json --output linked.json
metrolith lineage . --history-json backtest.json --events events.json --format html --output linked.html
```

Supply a full [Evolution](FUNCTION_EVOLUTION.md) first-parent history with
`--all-files` and body evidence (`exact` or `similar`), a historical
[Sensitivity](METRIC_SENSITIVITY.md) study containing such a history, or a
[Backtest](TEMPORAL_BACKTESTING.md) containing measured history. An individual
snapshot, a changed-files-only history and symbol-only observations lack
required evidence. With a positional repository, `--from-json` is also accepted
as an alias for `--history-json`. The historical document fixes the range and
scope, so omit Git range and path options.

The importer validates the upstream document, remeasures the pinned commits
and checks the live evidence. Git-backed Backtest histories must reconcile
every file and revision. For Evolution it checks commit, tree, first parent,
contracts and every non-excluded Python file's object ID, content digest,
status and measurements. Evolution can omit pruned directories that Backtest
lists as excluded. Metrolith retains the upstream format and canonical hash.
A whole-body fingerprint cannot locate an individual condition, so the first
site measurement requires matching local Git objects. Existing Evolution
tracks and upstream files stay intact.

## Supply relationships

### Reviewed events

Use this [JSON Schema](../examples/lineage-events.schema.json) for structural
checks. The runtime also checks IDs, source spans, adjacency and metric
coverage. Here is the full [Texar example](../examples/lineage-texar.json).

```json
{
  "format": "metrolith-lineage-events",
  "format_version": "1.0.0",
  "tool": "Metrolith Texar walkthrough",
  "tool_version": "1",
  "events": [{
    "id": "texar-get-class",
    "action": "extract",
    "review": "accepted",
    "parent": "4b1f3335b3aea218de54d22dea5b05a4d1faa908",
    "child": "0b93811a3ed5b8098190ada79695b86397372e8b",
    "caller_before": {"path": "txtgen/core/utils.py", "qualified_name": "get_instance", "start_line": 21, "end_line": 55},
    "caller_after": {"path": "txtgen/core/utils.py", "qualified_name": "get_instance", "start_line": 50, "end_line": 74},
    "helper": {"path": "txtgen/core/utils.py", "qualified_name": "get_class", "start_line": 22, "end_line": 47}
  }]
}
```

One event describes one relationship. Use a unique `id` within each input,
full lowercase SHA-1 or SHA-256 object IDs of equal width, and the ledger's
repository-relative path and qualified name. A module function uses its bare
name. A method uses a name such as `JointDistribution.coalesce`. Source lines
are one-based and inclusive, starting at the first decorator when present.

- `extract` places the helper on the child side.
- `inline` places it on the parent side. The two caller fields always go
  from parent to child.
- Repeat the caller or helper across entries to describe shared code.
  `review` defaults to `accepted`. Set `rejected` for a reviewed negative or
  `uncertain` to withhold judgment. `tool` and `tool_version` are optional.

### RefactoringMiner location exports

```console
metrolith lineage . --base PARENT --head CHILD --events detector.json --events-format refactoringminer --tool-version BUILD --format json --output detector-study.json
metrolith lineage . --base PARENT --head CHILD --events detector.json --events reviewed-events.json --tool-version BUILD --format attempts-csv --output attempts.csv
```

Use a precomputed [RefactoringMiner JSON export](https://github.com/tsantalis/RefactoringMiner)
with `commits[].sha1` and `commits[].refactorings[]`. The importer matches
`description` within `leftSideLocations` and `rightSideLocations`, independently
of array order and code fragments. It reads `filePath`, `startLine`, `endLine`
and the declaration name when identifiable in `codeElement`. A detector may
anchor the first line at `def` for a decorated declaration. The ending line
must still agree. Missing or competing declarations are explicit abstentions.

| Type | Parent declarations | Child declarations |
|---|---|---|
| [Extract Method](https://github.com/tsantalis/RefactoringMiner/blob/master/src/main/java/gr/uom/java/xmi/diff/ExtractOperationRefactoring.java) | Source before extraction | Source after extraction and extracted method |
| [Inline Method](https://github.com/tsantalis/RefactoringMiner/blob/master/src/main/java/gr/uom/java/xmi/diff/InlineOperationRefactoring.java) | Target before inline and inlined method | Target after inline |

The adapter records explicit commit coverage, including empty refactoring
lists. It uses a supplied event ID or a stable child and input-position ID.
Missing detector build metadata produces a partial study. Keep the exact
input bytes and build information beside the result.

To generate a real location export separately, use a regular local Texar
clone, a fresh JSON destination and the
[RefactoringMiner 3.2.0 CLI](https://github.com/tsantalis/RefactoringMiner/blob/3.2.0/documentation/how-to.md#refactoring-detection-command-line-options).
The following command measures a single event and also supplies the reviewed
walkthrough mapping. Both inputs remain visible. The same relation, site
counts and review costs enter the study once.

```console
RefactoringMiner -c texar 0b93811a3ed5b8098190ada79695b86397372e8b -json texar-locations.json
metrolith lineage texar --base 4b1f3335b3aea218de54d22dea5b05a4d1faa908 --head 0b93811a3ed5b8098190ada79695b86397372e8b --events texar-locations.json --events examples/lineage-texar.json --tool-version 3.2.0 --repository asyml/texar --format json --output texar-combined.json
```

The [3.2.0 release](https://github.com/tsantalis/RefactoringMiner/releases/tag/3.2.0)
was checked at all 27 benchmark cutoffs below. Its location exports supplied
41 extraction and six inline claims. Nine claims were outside joint
coverage. Two of the remaining 38 described the same set of declarations
at [one dit cutoff](https://github.com/dit/dit/commit/3d557425fd7bf400ae31c02890335c5330a6c04c).
The resulting 37 distinct measured relations matched the textual benchmark
on this sample. The original claim sets differ, and the two inputs share
research provenance. This checks interoperability on covered declarations.
It cannot establish detector precision or independent label validity.

### Python benchmark labels

The [pinned Python benchmark](https://github.com/tsantalis/RefactoringMiner/blob/830811b773a7dad84e5d1befdee797b04039b964/src/test/resources/oracle/python-dataset/data.json)
has an array of commits and textual labels. Use `--events-format benchmark`.
Only validated `TP` Extract Method and Inline Method labels enter this adapter.
It derives a module path suffix, owner and method names from the description.
A suffix must identify exactly one file, and a name exactly one measured
declaration. The resolved observation supplies the span. Multiple files with
the same suffix remain ambiguous.

Both detector adapters restrict labels to child commits with measured parents.
Counts for other operations, unvalidated benchmark entries and children outside
the history remain in `source.inputs[].ignored`. An explicit reviewed event
outside the range stays visible as an unresolved attempt. The embedded input
digest covers the original bytes, including whitespace and ignored records.
Detector fragments, author metadata and raw source text are omitted.

## How the evidence fits together

### From declarations to groups

The v1 boundary is same-file Python, one adjacent transition per edge. Metrolith
uses the existing exact Evolution matcher on the full measured population.
The caller pair must agree with a one-to-one link. The helper must have no
established counterpart. An existing helper, an exact move, conflicting
caller links, absent bodies, missing size, duplicate symbols, wrong spans,
cross-file mappings and unresolved files cannot establish a new relationship.
An explicit new declaration with duplicate body evidence can enter a group
while retaining `duplicate_body` as its unresolved identity basis.

The importer preserves the measurement policy. Excluded tests, constructors,
nested functions outside the callable population, signature-only declarations,
syntax failures and other unsupported inputs have recorded reasons.
Metrolith does not infer extra helpers, traverse a call graph, extend a split
over multiple transitions or make cross-language attribution claims.

At one cutoff, edges sharing an endpoint form a connected component. Repeated
evidence for the same relation stays visible and contributes a single edge.
An accepted extraction and inline sharing a caller can form a `mixed` group.
Each distinct member contributes once on its side. A failed binding with a
shared endpoint withholds the component. Rejected and uncertain reviews are
retained separately. A conflicting review of the same bound relationship
prevents an import from silently overriding the review.

### What changed?

For a set of distinct functions `G`, define

```text
excess(G) = sum(CC(f) - 1 for f in G)
          = sum(decision_point_count(f) + boolean_operator_count(f) for f in G)
CC sum    = excess(G) + number of functions in G
```

Report both equations for the callers alone and for the entire component.
The two views also include peak CC, total and peak cognitive complexity,
NLOC and signed changes. A lower peak can coexist with more total code.
Cognitive complexity depends on nesting and other rules. A moved predicate
does not imply conservation of a cognitive score.

### Which syntax matches?

The site pass reopens Git blobs with verified object hashes and content
SHA-256. It observes the [Python attribution boundaries](../modules/callable_analysis/python.py)
and refuses to publish a decomposition whose site counts disagree with the
callable ledger. Syntax hashes bind the category and position-free AST
expressions, including identifiers and literals. Comments, layout and line
numbers do not enter the fingerprint.

| Increment | Syntax in the fingerprint |
|---|---|
| `If`, `While`, `IfExp` | Test expression |
| `For`, `AsyncFor` | Target and iterable |
| `except` | Exception type or the bare-except marker |
| `comp_for`, `comp_if` | Generator kind, target and iterable, or the filter expression |
| `case`, `guard` | Non-wildcard pattern or guard |
| `bool_And`, `bool_Or` | Operator kind and adjacent operands, one per short-circuit increment |

A site span stores start line, start column, end line and end column. Columns
are zero-based UTF-8 byte offsets with an exclusive end. The Boolean marker
is the following operand because CPython's AST lacks a position for the
operator. The digest includes both operands.

An exact signature with one occurrence on each side is `same_function` on
the matched caller, `cross_boundary` on a declared caller–helper edge, or
`other_group_member` elsewhere in the component. Repetitions shared between
sides are `ambiguous`. Signatures present on only one side are `pre_only` or
`post_only`. These categories expose possible co-edits without assuming a
particular replacement. Counts refer to occurrences, so a two-to-one
ambiguity contributes two on the left and one on the right. Shared syntax
alone cannot establish authorship, control-flow equivalence or intent.

### What can the labels validate?

`--format attempts-csv` retains each original claim, disposition and binding
problem. `direct_call_lines` records compatible calls to a bare function or to
a method on `self`, `cls` or its owner. This is a syntactic screen and cannot
resolve aliases, shadowing or dynamic dispatch. `pair_witness` checks for a
unique matching decision in the richer caller and the helper, absent from
the leaner caller. This screen uses one edge at a time and ignores the
review vote. Group-wide uniqueness can be stricter.

`--format agreement-csv` compares the direct-call screen, call plus pair
witness, and each location-based detector file with explicit human references.
It counts each resolvable tuple once. Uncertain pairs, conflicting votes and
unresolved attempts are reported separately in `summary.agreement`. A detector
that omits a commit abstains. An empty list for an explicitly reported commit
counts as a negative. If a detector claim on that commit could not be resolved,
unmatched references remain unknown. A matched reference is positive.

Coverage is the fraction of resolved reference pairs scored. Precision and
recall use the scored pairs. Precision is undefined without a scored
negative or a predicted positive, and recall requires a scored positive.
The benchmark adapter supplies no negative sample and contributes no human
votes. The results describe the supplied sample only. For a detector study,
sample uneventful commits, new features, wrappers, copies, renamed methods
and mixed edits as well as known positives. Preserve independent reviewer
decisions before adjudication, including disagreements over individual sites.

## Compare review decisions

### Exact Top K probabilities

The live parent and child tables use all measured Python functions with
unambiguous identities, available bodies, positive NLOC and every requested
score. Two more rows freeze the other parent scores or the other child
scores and swap only the focal group. The competing functions stay fixed.
The overall population size can change when a helper enters or leaves.
These four comparisons always use snapshots, even when review initiators
must have established history.

Let `n` be the size of the tied block at the boundary, `k` the remaining
slots, and `m` the number of targeted members in that block. With no
guaranteed member, uniform selection without replacement gives

```text
P(any target selected) = 1 - choose(n - m, k) / choose(n, k)
```

A required member makes this probability one. If every target is required or
tied, `P(all) = choose(k, m) / choose(n, m)`. A target below the boundary
makes `P(all)` zero. Role columns mean at least one caller or at least one
helper. An absent role has no probability. Fractions use exact integer
numerators and denominators. Adding marginal probabilities overcounts
overlapping events. Ranks are descending, one-based and inclusive under ties.

### Realized review and cost

| Option | Default and interpretation |
|---|---|
| `--metrics LIST` | `cc,cognitive,nloc`. Also `cc-no-boolean`, `decisions`, `booleans`, `nesting`, `condition` and `parameters`. See [Sensitivity](METRIC_SENSITIVITY.md) for field definitions. |
| `--top-k LIST` | Fixed counts, default `5,10,20`. Retain at least one count for the ranking comparison. |
| `--budgets LIST` | Counts and whole percentages, for example `10,20%`. Percentages alone keep the current Top K values. Explicit count lists replace saved budgets. |
| `--cost-model` | `all`, `count`, `nloc` or `hybrid` for percentage budgets. Fixed counts always cost one unit per inspected function. |
| `--count-weight LIST` | Integer shares from 1 through 99 for hybrid percentages. Default 50. |
| `--cohort` | `snapshot` includes new helpers. `established` requires a continuous prior match. |
| `--lookback N` | Number of preceding first-parent transitions required for established eligibility, default 1. |
| `--packing` | `prefix` stops at the first oversized proposal. `skip` continues to cheaper proposals. |
| `--seed N` | Nonnegative integer, default 0. Ties use a SHA-256 priority over seed, cutoff commit and callable row ID. |
| `--horizon N` | Optional count of later first-parent transitions. Off by default. |
| `--follow-matching` | `exact` by default. Use `symbol` to rerun only the future linkage rule. |

Every strategy receives the same eligible pool, requested cap, packing rule
and seeded tie order. Its realized spend can differ when a proposal does
not fit. The report saves both spend and remaining capacity.

1. **Individual review** pays for distinct selected functions in score order.
2. **Indirect exposure** keeps those choices and charges fixed. It lists
   uninspected members of touched groups separately. An edit there cannot
   turn into a paid individual hit.
3. **Complete-group review** proposes a whole component when its highest
   ranked eligible member is reached. Charge each member once, or skip
   the entire proposal. An established caller can sponsor a new helper
   outside the ranking. The helper still costs its full price. Unrelated
   candidates are individual proposals.

For a percentage budget `p`, let `n` be the eligible count, `S` its total
NLOC, `s` a member's NLOC and `w` the percentage weight assigned to count.
The integer calculation uses

```text
member cost = w * S + (100 - w) * n * s
cap         = p * n * S
```

The count-only model has `w = 100`. NLOC-only uses `w = 0`. The denominator
stays fixed when additional helpers are charged. NLOC measures code volume.
The weights model a review policy and require empirical calibration to
estimate effort in hours. These lists realize a single tie order. The
[Backtest command](TEMPORAL_BACKTESTING.md) also supports averaging many
tie permutations for a different study design.

### Outcomes and missing information

Decisions are frozen before observation. The extraction or inline edit at
the cutoff cannot score as a hit. For horizon `H`, inspect the next `H`
transitions. A later body hash change is `edited` even when reverted.
Uninterrupted matching without a body change through the final step is
`stable`. The first loss of a link or body is `unknown`. A later reappearance
of the old name cannot repair the gap. A later split creates no new members
in a past group.

Groups report the first edit and first loss separately, including the
terminal revision, identity basis and reason for each member. An observed
edit establishes a group hit. Without an edit, any unknown member keeps the
group unknown. Caller and helper roles use the same rule. Patterns distinguish
`caller_only`, `helper_only`, `both`, `stable`, `uncertain` and `no_post_helper`.
An insufficient suffix produces `insufficient_history` and no outcome labels.
An insufficient established lookback produces no ranked review list.

For each paid strategy the lower hit count is the number of observed edited
functions. The upper count also includes the selected unknowns. Paired bounds
subtract hits after cancelling the intersection of the two lists. A shared
unknown cannot favor either list. Comparisons cover complete minus individual
review and each ranking minus the first requested metric within the same arm.
These are bounds under missing outcomes. They carry no sampling guarantee.
A later edit can be a feature, cleanup or repair. The endpoint does not
identify defects or measure maintainability directly.

## Inspect or replay the evidence

```console
metrolith lineage --from-json lineage.json --cohort established --top-k 3 --format html --output established.html
metrolith lineage --from-json lineage.json --format csv --output groups.csv
metrolith lineage --from-json lineage.json --format attempts-csv --output attempts.csv
metrolith lineage --from-json lineage.json --format members-csv --output members.csv
metrolith lineage --from-json lineage.json --format sites-csv --output sites.csv
metrolith lineage --from-json lineage.json --format ranks-csv --output ranks.csv
metrolith lineage --from-json lineage.json --format decisions-csv --output decisions.csv
metrolith lineage --from-json lineage.json --format selections-csv --output selections.csv
metrolith lineage --from-json lineage.json --format agreement-csv --output agreement.csv
```

| Format | Row or document |
|---|---|
| `text`, `markdown` | Summary, coverage, member spans, costs and probabilities. Default limit 10 groups. |
| `html` | Self-contained relationship map, site filters, ranking comparison, charged lists, follow-up, evidence and static text fallback. |
| `json` | Complete versioned study required for replay. |
| `csv` or `groups-csv` | One row per component, including unavailable components. |
| `attempts-csv` | One per source claim including rejected and unresolved attempts. |
| `members-csv` | One per distinct function per side, with measurements and child-side follow-up. |
| `sites-csv` | One per site occurrence. Join on group, syntax digest and kind. Preserve multiplicity. |
| `ranks-csv` | One per member, metric, competitor choice and K. Probability columns describe the specified role or group. |
| `decisions-csv` | One per cutoff, budget, ranking and paid arm, with charges, outcome bounds and denominators. |
| `selections-csv` | One per observation per choice, with rank order, paid positions, indirect exposure and terminal state. |
| `agreement-csv` | One per evaluated screen or detector, when resolved human references exist. |

Use `--function NAME` and `--path FILE` for details. Matching groups keep
their full membership. The attempts table filters individual claims. Totals,
peers, paid decisions and denominators stay unchanged. JSON, agreement and
the two cutoff-wide decision exports require full populations. `--limit N`
applies to text and Markdown. `--progress` and `--timings` use stderr.
Choose a fresh `--output` file. `--overwrite` uses Metrolith's existing
input protection and atomic export checks.

With the same build and display options, exporting a recalculated study
directly or replaying its saved JSON produces the same report bytes.
Object-key order in the saved file does not affect the display order.

### JSON contract and Python API

`metrolith-lineage` format 1.0.0, Lineage contract 1.0.0 and Evolution
matching contract 1.0.0 use exact compatibility. The reviewed-event input
format is independently named `metrolith-lineage-events` 1.0.0.

- `source.history` stores first-parent revisions and interned file versions.
  A function `ref` is a zero-based pair `[file_index, row_offset]`. Always
  interpret it in its recorded revision and study. `source.inputs` stores
  normalized mappings, tool metadata and raw-file SHA-256 values.
  `source.syntax` stores the bound declarations, omitted declarations,
  relevant call hashes and decision sites. `source_sha256` binds this input.
- `attempts` preserves each resolution, original input index and reason.
  `groups` lists component membership, edges, effects, correspondences and
  rank comparisons. Each site occurrence identifies its function and site
  offset. `windows` has one entry per measured cutoff.
- The first `decision.eligible` entries in `decision.observations` can initiate
  review. Additional entries can be charged through their group.
  `orders`, `groups[].indices`, `choices[].individual.selected`,
  `indirect` and `complete_group.selected` index this same list. The array
  `followup.observations` is aligned with it when observation is possible.
  `followup.evaluations` follows the saved choice order.
- `decision_sha256` covers the realized cutoff decision. A future replacement
  preserving the history prefix, cutoff relationships and settings must
  preserve that digest. The full source hash can change. Offline validation
  rebuilds groups, site totals, fractions, selected lists, costs, bounds and
  summaries. It detects inconsistent evidence. Authenticating the original
  Git objects, detector labels or reviewers requires external records.

```python
from pathlib import Path
from archlens_json import EVIDENCE_JSON_LIMITS, load_file
from modules import lineage
from modules.config import AnalysisConfig

source = lineage.measure(
    Path("shop-study/shop"), config=AnalysisConfig.from_env(),
    base="HEAD~6", events=Path("shop-study/events.json"),
)
study = lineage.analyze(source, lineage.Settings(top_k=(1, 3), percentages=(50,), horizon=2))
lineage.validate_document(study)
saved = load_file(Path("lineage.json"), source="demo", limits=EVIDENCE_JSON_LIMITS)
assert lineage.canonical_json(study) == lineage.canonical_json(lineage.analyze(saved))
```

A fresh study accepts up to 32 event files of 32 MiB each, 10,000 retained
relations, 512 unique group members and 200,000 catalogued calls and sites.
The Git reader, replay format and ranking work also have bounds. Narrow
the measured roots, range, rankings or budgets if a limit is reached.

Exit 0 includes completed partial studies and empty matches. Check `status`
and `reasons`, especially for missing file evidence, unrecorded detector
versions, withheld mappings, insufficient history and unknown outcomes.
Exit 1 indicates an evidence, computation or rendering failure. Exit 2
indicates invalid options or output refusal. Exit 3 preserves an unavailable
repository or revision as a diagnostic without invented measurements.

## Reproduce the Texar extraction

Start beside the `metrolith-src` directory from the
[installation steps](../README.md#run-the-410-examples). If you already have
a [Texar](https://github.com/asyml/texar) repository containing the pinned
objects, use its path in place of `texar.git` and skip the clone.
Otherwise, acquire the repository once.

```console
git clone --bare https://github.com/asyml/texar.git texar.git
```

The [mapping](../examples/lineage-texar.json)
comes from the [get_class extraction](https://github.com/asyml/texar/commit/0b93811a3ed5b8098190ada79695b86397372e8b)
in the exploratory Python sample. It is an illustrative transcription,
separate from any independent reviewer study.

```console
metrolith lineage texar.git --repository asyml/texar --base 4b1f3335b3aea218de54d22dea5b05a4d1faa908 --head e02f1a379696f66da7c2aff83e1f4af52f894614 --events metrolith-src/examples/lineage-texar.json --horizon 50 --budgets 10,10% --format json --output texar.json
metrolith lineage --from-json texar.json --format html --output texar.html
metrolith lineage --from-json texar.json --cohort established --format html --output texar-established.html
```

| Location | CC | Decisions | Booleans | Cognitive | NLOC | Top 10 by CC |
|---|---:|---:|---:|---:|---:|---:|
| [Parent caller](https://github.com/asyml/texar/blob/4b1f3335b3aea218de54d22dea5b05a4d1faa908/txtgen/core/utils.py#L21-L55) | 8 | 6 | 1 | 11 | 28 | 1 |
| [Child caller](https://github.com/asyml/texar/blob/0b93811a3ed5b8098190ada79695b86397372e8b/txtgen/core/utils.py#L50-L74) | 3 | 2 | 0 | 3 | 19 | 1/7 |
| [Child helper](https://github.com/asyml/texar/blob/0b93811a3ed5b8098190ada79695b86397372e8b/txtgen/core/utils.py#L22-L47) | 6 | 4 | 1 | 8 | 22 | 1 |

The caller keeps two signatures and the helper has five unique matches.
The group's sum of CC rises from 8 to 9 because the helper adds a base
point. CC above base remains 7, peak CC falls to 6, cognitive sum remains
11 and NLOC rises from 28 to 41.

The parent has 47 eligible snapshot functions and the child 76. The revised
caller can rank 10th through 16th. With the 46 original competitors held
fixed its Top 10 probability remains 1. With the 74 child competitors held
fixed it falls from 1 to 1/7. This difference is sensitive to concurrent
changes. The established cohort has 47 eligible initiators and excludes the
new helper from its individual ranking.

The [caller first changes at +3](https://github.com/asyml/texar/commit/80e9e26deca028ef6b1b51c307b61bb305dc9b1c).
The [helper first changes at +26](https://github.com/asyml/texar/commit/3d027c53290767a070404722bf1a4c9af87c7b92).
The overall report is partial because other functions lose identity and
some file evidence is unavailable. The two focal outcomes remain observed.

## Reproduce the benchmark

This optional experiment needs three Git histories and the pinned
[Python labels](https://raw.githubusercontent.com/tsantalis/RefactoringMiner/830811b773a7dad84e5d1befdee797b04039b964/src/test/resources/oracle/python-dataset/data.json).
Save the linked file as `data.json` in a fresh directory. From that same
directory, acquire any repositories you do not already have.

```console
git clone --bare https://github.com/asyml/texar.git mirrors/texar.git
git clone --bare https://github.com/dit/dit.git mirrors/dit.git
git clone --bare https://github.com/kkroening/ffmpeg-python.git mirrors/ffmpeg-python.git
```

The [replication script](../examples/lineage_replication.py) checks SHA-256
`f79b0dbd32bf452323d56f1609fb639165cea316d02d6df699761f98a2dfdb18`
for the labels. The first command writes a new directory. The second
verifies it offline. Open `replication/summary.json` for counts and
`replication/results.csv` for the per-case evidence.

```console
python -m examples.lineage_replication replication --mirrors mirrors --benchmark data.json
python -m examples.lineage_replication replication
```

The [anchor table](../examples/lineage-cases.csv) fixes 27 transitions
and 11 later endpoints. The script compares the initial decision digest
with and without each suffix. Only the focal transition contributes to
the aggregate, so later labels in overlapping histories do not count twice.
The results include 27 pair studies, 11 follow-up studies, `results.csv`
and `summary.json`.

The 40 extraction and 6 inline labels form 29 extraction and 6 inline groups.
Joint coverage includes 22 extraction groups (32 edges) and 5 inline groups
(5 edges). Four groups fall outside test-file scope, two involve constructors,
one lacks a parseable parent and one lacks a matching parent path. Of the 11
measured extraction groups whose caller CC sum fell, six retained the same
excess, four increased and one decreased. Among 12 extraction groups with a
complete 50-transition follow-up, ten had an observed edit and two were stable.

Useful contrasting examples are [ffmpeg-python's run and compile](https://github.com/kkroening/ffmpeg-python/commit/f818cffc557e032e5a61949ced8bcda96d616660),
where both increments have unique matches, and [dit's marginal and coalesce](https://github.com/dit/dit/commit/c40a16aac0cc236bbf1f523c400b1b76bd521f95),
where the caller CC falls from 9 to 5 but group excess increases from 8 to 16.
[Texar's shared helper](https://github.com/asyml/texar/commit/a468f7c489e984ed77cc7742473f22f33c2bd767)
illustrates repeated predicates. [An inline in dit](https://github.com/dit/dit/commit/55f6f1ab292abe7a10a93982fa6df48f8d4c4854)
illustrates the inverse direction.

This is an exploratory, positive-selected sample. The observations cannot
establish detector precision in deployment, causal effects or predictive
gains. For a held-out study freeze repositories, endpoints, scope, links,
budgets, tie policy, unit and primary outcome in advance. Independently
label predicate mappings before revealing metric changes or follow-up.
Report per-project coverage and uncertainty, account for dependence within
commits and repositories, and test sensitivity to leaving each project out.
