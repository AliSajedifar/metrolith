# Metrolith documentation

New to Metrolith? [Install 4.1.0](../README.md#quickstart) and [run the local example](USAGE.md#first-successful-analysis).
If you already have results, start with the question you need to answer.

## Choose a path

| I want to… | Start here | Read the result |
|---|---|---|
| Inspect my own project | [First analysis](USAGE.md#first-successful-analysis) | Open `summary.md` and generate `report.html` in the printed Run directory. |
| Try a specific analysis | [Bundled examples](../examples/README.md) | Each example creates local input and gives an expected result. |
| Follow one refactoring from measurement to review | [One refactoring, four research questions](RESEARCH_WORKFLOW.md) | Compare a function, its callers and the complete group. |
| Compare revisions or inspect repeated code | [Optional investigations](USAGE.md#optional-investigations) | Inspect source ranges, coverage, duplicate groups and change history. |
| Check a rule or compare with a baseline | [Policy](USAGE.md#author-and-evaluate-policy) and [Ratchet](USAGE.md#baseline-and-ratchet) | Check which evidence was admitted and which rules ran. |
| Repeat a measurement | [Comparing Runs](REPRODUCIBILITY.md#comparing-runs) and [pinned inputs](REPRODUCIBILITY.md#re-executing-a-pinned-selection) | Compare source identity, scope, measurement projections and environment. |
| Find a command or resolve a failure | [Command table](USAGE.md#commands) and [installation help](USAGE.md#advanced-installation) | Check the version, exit code and recorded status. |

## Research guides

Each guide starts with a local experiment and includes a real case with pinned revisions.
Save the study as JSON to reopen it. Use HTML to inspect it and CSV for further analysis.

| Guide | Required input for the first measurement | Replication case |
|---|---|---|
| [Function evolution](FUNCTION_EVOLUTION.md) | Two Git revisions or their first-parent history | [Two changes that cancel in a file total](FUNCTION_EVOLUTION.md#inspect-a-real-change) |
| [Metric sensitivity](METRIC_SENSITIVITY.md) | One snapshot, a Run or a Git comparison | [A method falls on one metric and rises on another](METRIC_SENSITIVITY.md#reproduce-a-change-in-black) |
| [Budget-aware temporal backtesting](TEMPORAL_BACKTESTING.md) | History spanning a lookback and follow-up window | [Review budgets on three Python projects](TEMPORAL_BACKTESTING.md#reproduce-the-comparison-on-real-history) |
| [Refactoring-aware complexity redistribution](COMPLEXITY_REDISTRIBUTION.md) | Local Python history and explicit extraction or inline events | [An extraction that retains all seven increments](COMPLEXITY_REDISTRIBUTION.md#reproduce-the-texar-extraction) |

For a paper or replication package, see [what to record](REPRODUCIBILITY.md#report-a-history-study)
and the [software citation](../CITATION.cff).

## Terms used throughout the guides

| Term | Meaning |
|---|---|
| Run | The evidence directory from a source analysis. A standalone study has its own JSON format. |
| Source identity | The recorded directory, working state or exact Git revision measured. |
| Scope | The files and functions considered, the exclusions and the settings that selected them. |
| Measurement status | Whether a measurement is complete, partial, unavailable, not applicable or not requested. Zero is a value. |
| Provenance | The recorded producer, source and configuration. Protected use also requires independent authentication. |
| Policy | User-selected rules and thresholds evaluated against admitted evidence. |
| Ratchet | A comparison with a retained baseline under selected rules and tolerances. |

## Version map

The [component table](USAGE.md#command-and-component-reference) lists the versions
for this checkout. Metrolith 4.1.0 writes Artifact Schema 1.13.0. Use
`metrolith schema list` to check installed schemas. Older `archlens-*` format
names and fixture identities remain part of the compatibility contracts.

- **Measurement** — [Metric definitions](METRIC_CONTRACT_V3.md), [complexity](COMPLEXITY_CONTRACT_V2.md), [source selection](ANALYSIS_SCOPE_HASH_V2.md) and [JavaScript fallback](JAVASCRIPT_COMPATIBILITY_FALLBACK.md).
- **Duplication** — [Lexical](DUPLICATION_LEXICAL_CONTRACT_V1.md), [structural](DUPLICATION_STRUCTURAL_CONTRACT_V1.md) and [grouping](DUPLICATION_STRUCTURAL_GROUPING_CONTRACT_V1.md) contracts.
- **Evidence** — [Artifact reader reference](ARTIFACT_CONTRACTS_V35.md), [report view](REPORT_VIEW_CONTRACT_V1.md) and [standalone outputs](REPRODUCIBILITY.md#standalone-output-contracts).
- **Implementation** — [Architecture](ARCHITECTURE.md), [development and tests](DEVELOPMENT.md) and [performance comparisons](REPRODUCIBILITY.md#measuring-performance).
- **Distribution** — [Release checklist](PUBLIC_RELEASE_CHECKLIST.md), [publication record](PYPI_PUBLISHING.md) and [changelog](../CHANGELOG.md).

The [recorded website walkthrough](RECORDED_WALKTHROUGH.md) uses earlier producer
evidence. The installed CLI builds its own offline reports.
