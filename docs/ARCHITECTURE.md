# How Metrolith turns source code into evidence

Metrolith's CLI coordinates acquisition, inventory, language-specific measurement
and evidence writing. Consumers validate the evidence before rendering a
report or evaluating a rule. The linked contracts define the measurements.
For a runnable example, follow the [research walkthrough](RESEARCH_WORKFLOW.md).

## Source analysis and reporting

```mermaid
flowchart LR
  A[CLI and source selection] --> B[Acquisition and inventory]
  B --> C[Language-specific parsing and metrics]
  C --> D[Versioned Run evidence]
  D --> E[Validation and immutable readers]
  E --> F[Offline report and explanation]
  E --> G[Policy and Ratchet]
  H[Optional duplication and history evidence] --> G
```

1. **Select and acquire.** [pipeline.py](../pipeline.py) and
   [CLI handlers](../modules/cli/) dispatch requests. [Local source](../modules/local_source.py),
   [revision source](../modules/revision_source.py) and [acquisition](../modules/acquisition.py)
   distinguish directory/working snapshots from committed Git objects. Outputs,
   caches and temporary materializations belong to the selected workspace.
2. **Account for scope.** [Inventory](../modules/inventory.py) applies versioned
   exclusions and records inclusion reasons, encoding and dialect evidence.
   [Source frontend](../modules/source_frontend.py) shares parser selection between
   consumers; it does not decide inclusion or write metrics.
3. **Parse and measure.** Python uses CPython `ast`; Java, JavaScript, TypeScript/TSX
   and Go use their respective Tree-sitter grammars. Shared orchestration does
   not imply a universal parser or identical language capabilities.
   [Core metrics](../modules/core_metrics.py), [syntax predicates](../modules/syntax_predicates.py),
   [callable analysis](../modules/callable_analysis/) and the
   [callable ledger](../modules/callable_ledger.py) define populations and aggregation.
   JavaScript/TypeScript recovery remains explicit in diagnostics; see the
   [compatibility contract](JAVASCRIPT_COMPATIBILITY_FALLBACK.md).
4. **Persist evidence.** [Run artifacts](../modules/run_artifacts.py),
   [summary](../modules/summary.py) and per-subject outputs retain source identity,
   contracts, measurements and diagnostic states. [Artifact contracts](ARTIFACT_CONTRACTS_V35.md)
   and the [metric](METRIC_CONTRACT_V3.md)/[complexity](COMPLEXITY_CONTRACT_V2.md)
   contracts define what those values mean.
5. **Read and validate.** [Artifact readers](../validation/artifact_io/) and
   [validation](../validation/scripts/validate_outputs.py) check structure and
   cross-file consistency. Versioned [schemas](../validation/resources/schemas/)
   and independently retained conformance fixtures constrain producer behavior.
   A current producer's output is not an independent correctness oracle.
6. **Derive and evaluate.** [Report View](../modules/report_view.py),
   [presentation](../modules/presentation.py) and [Dossier](../modules/dossier.py)
   create derived views. [Policy](../modules/policy/) and [Ratchet](../modules/ratchet/)
   admit matching evidence before evaluating user-selected rules. Optional
   [duplication](../modules/duplication/), [Hotspots](../modules/hotspots.py),
   [Changed Code](../modules/changed_code.py) and [function evolution](../modules/evolution/)
   have separate evidence contracts.

## How the four history analyses connect

The commands share source measurements and matching rules. Each answers
a different question and writes its own versioned document. You can start
with any one of them.

```mermaid
flowchart TD
  G[Local Git objects] --> E[Function evolution]
  R[One snapshot or Run] --> S[Metric sensitivity]
  E -->|Matched functions| S
  G --> B[Temporal backtest]
  E -->|Full history with body evidence| B
  S -->|Embedded full history| B
  G --> L[Complexity redistribution]
  M[Reviewed or detected Python events] --> L
  B -.->|Optional history for verification| L
```

- **Identity** comes from symbols and syntax. Metrics enter the comparison
  after functions have been paired.
- **Review decisions** use only the information available at the cutoff.
  The temporal analyses record the decision hash before following later edits.
- **Refactoring events** can connect multiple callers and helpers. They
  require explicit relationships and local Git objects even when a prior
  study supplies the history. [Supported inputs](COMPLEXITY_REDISTRIBUTION.md#reuse-existing-metrolith-history)
  include complete Evolution and Sensitivity histories as well as Backtest.

## Function evolution

[Revision resolution](../modules/revision_source.py) pins the two local commits
and optionally enumerates their first-parent chain. The [Git extractor](../modules/git_change_extractor.py)
identifies changes between each pair of trees. Evolution uses entire file
populations and skips per-file hunk extraction. For `--all-files`, the
[planner](../modules/evolution/analysis.py) enumerates the base source tree once
and updates that inventory with each diff. The ordinary metrics pipeline
produces one finalized Run per distinct commit.

[Evidence loading](../modules/evolution/evidence.py) checks file contributions
and callable ledgers against the requested SHA. [Body indexing](../modules/evolution/bodies.py)
can add syntax evidence from matching Git bytes. The [matcher](../modules/evolution/matching.py)
sees only symbol and syntax evidence. [Comparison](../modules/evolution/comparison.py)
then joins the measurements, accounts for unmatched populations and connects
the pairs into trajectories. The [validator](../modules/evolution/validation.py)
replays deterministic matches and reconciles the derived document before
rendering. The [CSV export](../modules/evolution/table.py) and
[HTML report](../modules/evolution/html.py) share the same trajectory points
and filters. [Function evolution](FUNCTION_EVOLUTION.md) specifies these rules.

## Metric sensitivity

The [command](../modules/cli/sensitivity_command.py) reuses the evolution
measurement path or opens a [single snapshot](../modules/sensitivity/snapshot.py).
The latter checks the callable and contribution ledgers against the selected
repository's persisted analysis. [Population selection](../modules/sensitivity/population.py)
fixes the observation IDs for all metrics within a step and language group.
The [statistical routines](../modules/sensitivity/statistics.py) operate only on
these IDs and integer measurements. They never influence matching.

The [analysis and validator](../modules/sensitivity/analysis.py) regenerate
rank intervals, overlap bounds and paired decisions from embedded evidence.
[Review projections](../modules/sensitivity/review.py) apply search and display
filters after ranking. [Metric sensitivity](METRIC_SENSITIVITY.md) specifies
the statistical definitions, null states and replay contract.

## Budget-aware temporal backtesting

The [command](../modules/cli/backtest_command.py) takes one local Git root or
one offline document. The [Git reader](../modules/backtest/history.py) checks
first-parent changes against the starting tree and verifies the reconstructed
final tree. The [measurement pass](../modules/backtest/measurement.py) supplies
immutable blob bytes to the inventory, core metrics and Evolution body
fingerprinter. A path, file kind, object ID and JavaScript dialect context identify
a file version within one measurement pass. The [importer](../modules/backtest/evidence.py)
can reconstruct a history from all-files Evolution evidence.

[Population selection](../modules/backtest/population.py) applies the Evolution
matcher to adjacent snapshots and looks backwards from each cutoff.
The [budget selector](../modules/backtest/budgets.py) receives only scores,
sizes, settings and a cutoff key. It uses Sensitivity's tie boundaries for
count budgets. The [analysis](../modules/backtest/analysis.py) hashes the
decisions before following each candidate to the first body edit or gap.
Shared tie orders preserve the covariance in paired simulation errors.
Replay regenerates the windows and summary from the embedded source.
[Tables](../modules/backtest/table.py) and the [offline report](../modules/backtest/html.py)
filter the resulting detail rows. The [guide](TEMPORAL_BACKTESTING.md)
defines costs, outcome bounds, sampling and the limits of interpretation.

## Refactoring-aware complexity redistribution

The [Lineage command](../modules/cli/lineage_command.py) reuses the Backtest
Git reader, callable measurements and Evolution's exact correspondence rules.
[Measurement](../modules/lineage/measurement.py) can compare older complete
histories with the local objects before opening a second, bounded syntax pass.
[Adapters](../modules/lineage/events.py) retain declaration locators and raw
input digests. [Site evidence](../modules/lineage/sites.py) records syntax
hashes, source positions and call-name hashes only for requested declarations.

[Binding](../modules/lineage/bindings.py) separates one-to-one identity from
explicit many-to-many relations. Connected components are confined to an
adjacent parent and child. [Accounting](../modules/lineage/accounting.py)
deduplicates members and reconciles each side to the measured CC increments.
[Agreement](../modules/lineage/agreement.py) compares independent signals to
the supplied review votes. [Ranking](../modules/lineage/ranking.py) uses the
Sensitivity tie bands under both observed and fixed competitor populations.

[Review](../modules/lineage/review.py) receives the cutoff frame and earlier
links. It prices each set of inspected functions, saves its order and keeps
unpaid exposure separate. Only after the decision hash is fixed does the
outcome pass follow later links. [Replay](../modules/lineage/analysis.py)
reconstructs the results from the embedded source. The [guide](COMPLEXITY_REDISTRIBUTION.md)
defines the evidence and its limits.

## Boundaries that matter

**State is separate from value.** Zero counted classes and unavailable class
measurement are different observations. Keeping status alongside value prevents
a consumer from treating missing evidence as success. This is visible in both
the contracts and admission code, not a quality score inferred by the UI.

**Evidence is separate from presentation.** HTML reports, Story/Explorer and
Dossiers are derived views. They cannot replace the authoritative inputs used
to make them. The hosted application is separately implemented and is not part
of the installed CLI architecture.

**Validation is separate from trust.** A structurally and semantically consistent
Run is not proof that its claimed source was honestly acquired. Protected Policy
evaluation binds independently controlled evaluator/source identities and
evidence receipts. [Usage](USAGE.md#author-and-evaluate-policy) explains the
local versus protected boundary.

As an engineering interpretation, shared selection and immutable readers reduce
opportunities for producer/consumer drift; they do not establish parser completeness
or universal cross-language comparability. The [reproducibility guide](REPRODUCIBILITY.md)
states the narrower equality guarantees.
