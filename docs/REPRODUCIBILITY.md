# Reproducibility and output contracts

Byte identity means equal serialized bytes and SHA-256. Measurement-semantic
equality compares the versioned normalized measurement projection. Environment
equivalence compares the interpreter, dependencies, Git, platform, configuration
and acquisition inputs.

Semantic equivalence does not imply byte identity.
Environment reproducibility does not imply measurement equivalence.

## A tiny observed comparison

Two network-free bundled examples were run in separate empty workspaces using
production-PyPI Metrolith 4.0.0 on Windows, CPython 3.13.9, with the same installed
dependencies and default configuration. Both recorded 22 code lines, 2 files,
0 classes/structs and 4 methods/functions with complete core metrics.

| Evidence | First Run | Second Run |
|---|---|---|
| Run ID | `15f6a63ce259` | `43942a0fe0e8` |
| Manifest SHA-256 | `c76242a3bcb3cca1dd75692c2b54a8e1e84507ec1c022b729614800544414a1b` | `8714900ede7aa7247bf2913688150af56565c768935273baa0b15f6c29ffe9c3` |

Their IDs, timestamps and manifest bytes differ. Their versioned measurement
projection hashes are equal:
`09f6b6a5d44ba76e5f14b02f5e5021089f881d66326f662d36a639da4bdef16b`.
This was computed with
`validation.scripts.semantic_projection.measurement_semantic_hash`, which first
admits the Run through the strict reader. It hashes the projection version and
selected semantic fields: subject identity, source/measurement context, contracts,
normalized metrics and inventory. Its separate environment section retains
producer/interpreter/parser/acquisition context but is not part of that hash.

To compare your two Runs without another analysis, replace the quoted paths:

```console
python -c "from pathlib import Path; from validation.scripts.semantic_projection import measurement_semantic_hash as h; print(h(Path('FIRST_RUN'))); print(h(Path('SECOND_RUN')))"
```

Use the installed virtual environment's Python. Equal hashes support this
specific measurement projection, not equality of every artifact, environment,
optional supplement or byte. No arbitrary timestamp/path stripping is used.
The manifest's validation `semantic_sha256` is a different digest boundary;
do not interchange it with this measurement projection hash.

## Comparing Runs

The examples in this section use Metrolith 4.1.0. Replace `A` and
`B` with printed Run directories. If you need a small pair of Runs,
use the [two-revision recipe](USAGE.md#b-compare-two-revisions).
The first two commands apply to that pair directly. The last two use
`inventory` as an example subject selector. Replace it with the subject
key in your Run's `catalog.csv` or omit `--repo "inventory"` for a single
project.

```console
metrolith compare "A" "B"
metrolith compare "A" "B" --explain --format json
metrolith compare "A" "B" --explain --repo "inventory"
metrolith explain "A" --repo "inventory" --format json
```

The first command compares one baseline with one or more candidates and
prints JSON. Its comparison includes the recorded contracts, logical
subjects, scope hashes and their construction versions, statuses, metrics,
inventories, file contributions and callable observations where present.
The comparison orders files by path and callables by row ID. A change to
one function can be visible even when the four benchmark totals agree.
This comparison extends the historical validation payload. It does not
redefine the manifest's `semantic_sha256` or the separate versioned
measurement hash. The default exit codes are 0 for equality, 1 for a
difference, 2 for usage and 3 for missing, invalid or unfinished evidence.
Earlier versions shared exit 1 between differences and artifact errors.

The second command matches logical subjects and explains changes to the
four aggregate metrics and their statuses. It uses recorded contributions
to reconcile a numeric change. To inspect changes to files and individual
callables in two existing Runs, use `metrolith diff --from "run:A" --to
"run:B" --subject-key inventory`. Omit the selector for single-project
Runs. The command can reuse measured evidence without accessing Git.

For a local project supply the same `--subject-key inventory` to both
`analyze` invocations. Otherwise a directory may have a path-derived key
that changes when you move it. `explain` and `compare --explain` accept a
key or URL. Historical rows without a key resolve through their recorded
URL. An empty or ambiguous match cannot establish equality.

Metrolith 4.1.0 derives a local Git subject from a recognized
origin after removing HTTP user information, query parameters and fragments.
For example, `https://alias@github.com/acme/app.git?view=local` and
`git@github.com:acme/app.git` both yield `github.com/acme/app`. This affects
new evidence only. Check previously shared Runs for their original locators
and host paths before redistributing them.

Fallback keys derive from the resolved path. The POSIX digest now preserves
case and literal backslashes. Windows keeps its earlier case-folded convention.
These corrections can split or join old keys. When a historical identifier
is ambiguous, remeasure both snapshots with an explicit, stable `--subject-key`
after confirming the project identity. Keep published Runs unchanged.

| `compare --explain` exit | Meaning |
|---|---|
| 0 | No differences observed on the compared dimensions |
| 1 | At least one observed difference, including presence on only one side |
| 2 | Invalid invocation, including a repository filter without `--explain` |
| 3 | Invalid evidence or an unsuccessful or unfinished Run |
| 4 | Incomparable metric definitions, exclusion policies or repository selection |

A completed Run can contain incomplete repository measurements.
`completed_with_errors` keeps these visible. Missing ledgers, inventories
or normalized input limit reconciliation. A numeric residual of zero means
the recorded contributions account for the difference. A null metric
remains unavailable. Use `metrolith validate "A"` for full validation,
including evidence a comparison did not need to stream.

### Checking archived measurements

Run `metrolith validate "A"` for cross-artifact checks. With fail-fast
enabled the manifest can show fewer processed subjects than planned.
The Run can preserve a valid record of a failed repository and the CLI
can return a failure. Inspect `failure_count` and individual statuses
before interpreting the totals.

Full validation checks the declared Run and Inventory versions across
the manifest, results and inventory files. For Runs with contribution
ledgers it also matches paths, content hashes, languages, sizes and
read/parse states. Per-file callable counts and the four benchmark
metrics must agree with the recorded rows. A failed measurement can be
unavailable. On a partial measurement the sum uses only recorded values.

Use `metrolith validate "A" --schema-only` to check the structure of the
JSON documents against their declared contracts. This mode checks one
document at a time and reports historical exceptions separately. Use
full validation for consistency between documents and tables.

For a GitHub Run and the matching cached Git objects, these optional
checks run from a source checkout.

```console
python -m validation.scripts.independent_inventory_check "A" "mirrors" --output inventory-review.json
python -m validation.scripts.manual_entity_samples "A" "mirrors" --output samples.json
```

The inventory check reconstructs scope independently from pinned Git
trees. It distinguishes inclusion of an oversized source under Metric
Contract 3 from availability of its parser measurements. The entity
sampler and `validation.scripts.loc_file_differences` use the original
file observations when available and verify recorded source digests.
`observation: recorded` identifies those measurements. For pre-ledger
artifacts, `legacy_remeasurement` identifies an estimate from the
current analyzer. Record that distinction when interpreting discrepancies.
Excluded samples have their own label. A small sample cannot establish
accuracy for an entire repository.

### Re-executing a pinned selection

```console
metrolith reproduce "A" --cache-root "mirrors" --format json
metrolith reproduce "A" --execute --mode offline --scope full --cache-root "mirrors" --output-root "recheck" --format json
```

The first invocation performs a read-only preflight. It can check for Git
objects in the configured cache. The second requires a separate output
root, outside the original Run and its output tree. Use an existing
Metrolith cache containing the selected commits. `--cache-root` overrides
`METROLITH_CACHE_ROOT` and the current workspace default. The stored paths
of the original machine are provenance. Metrolith uses the current machine's
paths when writing. Offline mode has no network fallback. Frozen mode
requires explicit `--allow-network`. Inspect the reported cache check before
attempting offline execution. A pinned input can still be absent locally.

| Scope | Selection |
|---|---|
| `resolved-subset` (default) | Repositories with a recorded canonical GitHub URL and analyzed commit |
| `repository` | One or more distinct `--repo URL` arguments from the resolved subset |
| `full` | Every enabled representative in `normalized_input.csv`, including an explicit input pin for a previously unresolved acquisition |

For versioned Runs from Artifact 1.5 onward, `validate` and `reproduce`
check the normalized input against the manifest and repository results.
They check counts, duplicate representatives, enabled subjects, measured
commits and recorded metadata before accepting the input population.
Artifact 1.13 also checks resolved revisions, verification and acquisition
outcomes, and rejects execution evidence on skipped rows. Older writers
could leave local outcome fields empty.
A fail-fast Run can have planned but unattempted rows. A truncated ledger
or a changed subject key invalidates the population. Runs that predate
the ledger can still supply a resolved subset.

A local working tree's HEAD can differ from its measured files. Neither
working snapshots nor ordinary directories are automatically reconstructed
from that HEAD. Preserve the actual source for a new local analysis.
Saved evolution, sensitivity, backtest and lineage JSON can still be
checked and rendered with their own `--from-json` commands, independent of
Run re-execution.

Reproduction restores the execution mode (`metrics` or `all`), full-inventory
setting and source-file byte limit. The limit must fit the current
operator's configuration. If larger files were intentionally measured,
set `METROLITH_MAX_SOURCE_FILE_SIZE` to at least that recorded value before
rerunning. A different metric contract or exclusion policy blocks a
compatible replay. Use `--workers` to select concurrency. Inspect parser,
program and environment differences independently. A recorded evaluator
commit alone cannot verify the running environment. Re-execution does
not inherit benchmark qualification decisions.

The result separates `execution_attempted` and `executed`. An execution
error or failed selected repository gives exit 1, even if a Run directory
was created. A successful command can still produce partial measurements.
Check the new Run and compare it with the original. `network_used` can be
null when no record establishes the answer. In JSON mode progress goes to
standard error.

### Measuring performance

```console
metrolith perf baseline "A" --out "profile.json"
metrolith perf check "B" --baseline "profile.json" --format json
```

Keep the profile outside the Run. Each sample is a recorded repository
duration. These durations can overlap under concurrency. A median over
repositories describes that population and does not measure total wall
time. For an optimization experiment, fix the revisions, inputs, workers,
cache and platform, alternate the order of the builds, and retain every
observation. Report the scope of any memory measurement separately.

The comparison uses subject and source identity, analysis states, sample
availability, execution and acquisition modes, inventory settings, metric
contracts, exclusions, worker count, cache observations per subject,
recorded platform, Python, grammar versions and the timing definition. Unusable or
incomparable samples have no median delta or noise-floor judgment.
`perf check` is report-only. An invalid profile, inconsistent statistics
or failed hash check produces an error. A matching profile hash establishes
internal consistency, without authenticating the producer.

### Derived output versions

| Command | Current format | Compatibility |
|---|---|---|
| `explain` | 1.4.0 | Adds subject identity, nullable local URL and cognitive measurement fields. 1.3.0 remains registered. |
| `compare --explain` | 1.1.0 | Existing fields. Keys identify subjects where available. |
| `reproduce` | 1.2.0 | Execution outcome, selected count, write observations and nullable network use. 1.1.0 remains registered. |
| `perf baseline` | 1.1.0 | Hash covers the profile including samples and statistics. A valid 1.0.0 profile is readable but incomparable across versions. |

Use `metrolith schema list` to identify installed schema names. These
versions evolve separately from the Run Artifact Schema and the metric
contracts.

## Report a history study

The [seven-commit walkthrough](RESEARCH_WORKFLOW.md) shows how the four
research commands share evidence. For an independent replication, retain
the commands and original JSON for each stage. The following items make a
reported result interpretable even when readers cannot access the source.

| Record | Why it matters |
|---|---|
| Metrolith version and commit or wheel digest, Python and Git versions, platform, dependency lock | Two installations can report the same version while containing different code. |
| Repository, full endpoint SHAs, first-parent order, shallow status, included and excluded roots | A branch can move. A filtered or truncated history changes the population. |
| Unit of observation, counts before and after exclusions, coverage and unresolved matches | A function appearing at six cutoffs contributes up to six observations. |
| Metrics, thresholds, tie treatment and matching rule | A metric can change a review list even when the file total stays fixed. |
| Lookback, horizon, stride, cohort, cost model, packing, seed and draws | A review budget expressed as a function count can cover very different amounts of code. |
| For Lineage, event file, source of each mapping, tool version and review status | An extracted helper can belong to more than one caller. The supplied event determines the group. |

Use the fields that apply to the study. For example, a snapshot ranking
has no follow-up window. For a temporal comparison, report **edited, stable
and unknown** counts separately. Include bounds for unknown outcomes and
identify any uncertainty from sampled tie orders. A range over missing
outcomes answers a different question from a statistical confidence interval.

To check a saved study, reopen it with the original command and `--from-json`
without changing its settings. Compare coverage and measurements at the same
commits. Backtest and Lineage also record `decision_sha256` at each cutoff.
When testing whether a future suffix affects earlier decisions, compare
the digest at the same cutoff under identical pre-cutoff inputs and settings.
Later outcomes can change independently. A matching decision hash alone
cannot establish the accuracy of the mappings or the authenticity of the source.

Before sharing files, inspect paths, repository names and embedded source
evidence. Retain the original evidence privately if it cannot be published.
See the [backtest study checklist](TEMPORAL_BACKTESTING.md#plan-a-defensible-comparison)
and [Lineage evidence contract](COMPLEXITY_REDISTRIBUTION.md#json-contract-and-python-api).

## Standalone output contracts

| Surface | Equality boundary |
|---|---|
| Canonical run bundle | Includes UUID, timestamps, logs, durations, platform evidence and absolute workspace/cache/input/output paths. Whole-directory byte identity is not promised. |
| Measurement-semantic projection | Its versioned semantic section/hash excludes run IDs, clocks and environment evidence. Equal hashes do not prove equal environments or evaluator builds. |
| Policy/check JSON | Stable canonical bytes for the same admitted Run, Policy, Program version and result; invalid-input details may reflect the supplied paths. |
| SARIF projection | Canonical bytes for the same Check result and Program version. Hosted ingestion/annotations are separate service behavior. |
| Direct Revision Diff JSON | Same resolved source states, configuration, contracts and Program version; source/Git failures may change refusal diagnostics. |
| Duplication JSON | Byte-identical only for the same snapshot, requested kinds, configuration, contracts, Program revision and parser/runtime environment. |
| Changed-Code JSON | Byte-identical only for the same two committed Git objects/history, configuration, contracts, Program revision, Git and parser environment. |
| [Function evolution JSON](FUNCTION_EVOLUTION.md) | Byte-identical only for the same request spelling, local subject identity, reachable Git objects and shallow state, measured scope, configuration, matching strategy, contracts, Program revision, Git and parser/runtime environment. Timing and Run directories are excluded. |
| [Metric sensitivity JSON](METRIC_SENSITIVITY.md) | Preserve the complete JSON including `settings` and `source_sha256`. Canonical replay without overrides regenerates the same bytes from valid canonical JSON. For independent measurement also retain the exact source, measurement environment and Runs. Worktrees can change at the same HEAD. |
| [Temporal backtest JSON](TEMPORAL_BACKTESTING.md) | Preserve the full `metrolith-backtest` document. Replay checks the source hash and recomputes every decision and outcome. Match `decision_sha256` at the same cutoff when changing follow-up. For remeasurement pin Git objects, shallow state, request spellings, path scope, parser and Python versions, code revision, settings and contracts. Seeded permutations depend on the Python runtime. |
| [Lineage JSON](COMPLEXITY_REDISTRIBUTION.md) | Save the entire `metrolith-lineage` document, exact event bytes and detector build. Offline replay verifies the embedded observations, sites, groups, probability fractions, review costs and outcomes. Remeasurement also requires the same Git objects, scope, request spellings, parser and Python versions, exclusion policy, upstream inputs and program revision. Compare `decision_sha256` before varying the future. Source authenticity and human label validity require independent checks. |
| Hotspots JSON | Byte-identical only for the same admitted ledgers, mapped repositories, reachable history, Program revision, Git and runtime environment. Missing history is explicitly unavailable. |
| Wheel/sdist | A recorded filename, size and SHA-256 identifies the verified artifact. Cross-platform repeat-build byte equality requires observation; archive metadata can differ. |

Use `metrolith schema list` and `metrolith schema export --help` for installed
contract versions. `validation.artifact_io.schema_store` validates native and
supported historical documents. `validation.scripts.semantic_projection`
provides the measurement projection. Dossier output remains derived and cannot
replace its authoritative Run or evidence inputs.

CLI machine output is UTF-8; Check JSON/SARIF stdout contains the requested
document. Analyze progress is human output. Check text/JSON with `--output`
writes Check JSON; `--format sarif` writes SARIF. Check output failures exit 2.
Source acquisition and partial-data treatment are described in [USAGE](USAGE.md).

The developer lock is `requirements/release-verification.lock` and the complete
committed-release verifier is `tools/release_verify.py`. Its manifest records
the exact environment, source, artifacts, checks and platform limitations;
its success applies only to those bytes and checks. See [DEVELOPMENT](DEVELOPMENT.md) for
focused tests and builds without private Git history.
