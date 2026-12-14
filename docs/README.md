# Documentation paths

## Choose a path

- **Beginner:** [PyPI quickstart](../README.md#quickstart-from-pypi) →
  [Usage](USAGE.md#first-successful-analysis) → [packaged examples](../examples/README.md).
- **Investigating results:** [recorded walkthrough](RECORDED_WALKTHROUGH.md) →
  [reproducibility](REPRODUCIBILITY.md) → [full command reference](USAGE.md#commands).
- **Checking a rerun** — [Subject alignment](REPRODUCIBILITY.md#comparing-runs),
  [pinned inputs](REPRODUCIBILITY.md#re-executing-a-pinned-selection) and
  [performance comparisons](REPRODUCIBILITY.md#measuring-performance).
- **Following a function through Git history** — [Function evolution](FUNCTION_EVOLUTION.md)
  covers direct comparisons, first-parent trajectories and uncertainty about identity.
- **Choosing a review metric** — [Metric sensitivity](METRIC_SENSITIVITY.md)
  compares rankings, directions and threshold decisions on a fixed population.
- **Evaluating review lists over time** — [Budget-aware temporal backtesting](TEMPORAL_BACKTESTING.md)
  compares later body edits under function count, code volume and mixed budgets.
- **Tracing a refactoring** — [Complexity redistribution](COMPLEXITY_REDISTRIBUTION.md)
  accounts for callers, shared helpers, predicates, review costs and subsequent edits.
- **Contributor:** [Development](DEVELOPMENT.md) → [Architecture](ARCHITECTURE.md)
  → the relevant contract and focused tests.
- **Maintainer:** [publication record](PYPI_PUBLISHING.md) →
  [release checklist](PUBLIC_RELEASE_CHECKLIST.md). Full release qualification is deliberate.

## Terms used throughout the guides

| Term | Meaning |
|---|---|
| Run | One analysis's directory of recorded evidence and derived views. |
| Policy | Rules and thresholds selected by the user, evaluated against admitted evidence. |
| Ratchet | Comparison with a retained baseline using selected rules and tolerances. |
| Source identity | The recorded directory snapshot, working state or exact Git revision measured. |
| Scope | Included/excluded populations and the configuration defining them. |
| Measurement status | Whether a value is complete, partial, unavailable, not applicable or not requested; zero is a value. |
| Provenance | Recorded producer, source and configuration identity; protected trust needs external authentication. |

## Version map

The [component table](USAGE.md#command-and-component-reference) lists product,
metric, complexity, exclusion, inventory, artifact and Check versions.
These components have independent versions. For example, Metrolith 4.1.0
writes Artifact Schema 1.13.0. List the [installed schemas](USAGE.md#commands) with
`metrolith schema list`.

Frozen `archlens-*` format names, schema identifiers and historical fixtures are
compatibility contracts. They are not stale branding to replace. The recorded
demo includes older producer evidence; its [provenance](RECORDED_WALKTHROUGH.md)
differs from the production PyPI package.

This guide covers [Metrolith 4.1.0](../README.md#run-the-410-examples).
For the original 4.0.0 and 4.0.1 file identities and release dates, see the
[publication record](PYPI_PUBLISHING.md).
