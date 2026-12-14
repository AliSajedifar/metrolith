# Development

## First contribution

To use the CLI, start with the [installation guide](../README.md#run-the-410-examples).
For a contribution, start in an empty directory with Git and CPython 3.13.9.
If you already have a clone, enter it and create your topic branch there.

```console
git clone https://github.com/AliSajedifar/metrolith.git
cd metrolith
git switch -c my-change
```

Use the [locked setup](#reproducible-source-setup) below. Find
the owning module in [Architecture](ARCHITECTURE.md), read its contract, make the
smallest change and run the specific affected test module. Describe observed
before/after behavior and exact checks in your pull request. Preserve fixtures
and independently versioned contracts; do not regenerate expectations just to pass.

`pipeline.py` and `modules/cli` dispatch commands. `acquisition.py` and
`local_source.py` select the source, and `inventory.py` accounts for scope.
`source_frontend.py` and `core_metrics.py` parse and measure the files.
`callable_analysis` computes callable metrics. `modules/evolution` pairs measured
functions across committed revisions. [Metric sensitivity](METRIC_SENSITIVITY.md)
in `modules/sensitivity` compares review decisions on those pairs or on one Run.
[Temporal backtesting](TEMPORAL_BACKTESTING.md) in `modules/backtest` freezes
rankings at each cutoff and evaluates them against subsequent edits.
[Complexity redistribution](COMPLEXITY_REDISTRIBUTION.md) in `modules/lineage`
checks explicit Python relations and accounts for distinct members and sites.
`validation/artifact_io` reads evidence
for `report_view.py`, `policy` and `ratchet`. See [Architecture](ARCHITECTURE.md)
for implementation links.

## Reproducible source setup

Use CPython 3.13.9 and Git on PATH on x86-64 Windows or Ubuntu. Start in
the root of your checkout or an extracted source copy containing `pyproject.toml`.
Local builds create ignored `build/` and egg-info directories. Keep the
environments and distributions outside the tree. Use an empty sibling
directory for each environment and choose the block for your platform.
The last line of each block puts the development tools first on PATH in
the current shell. No global installation or PowerShell policy change is needed.

## Maintainer build/test environment

In PowerShell, check that `py -3.13` selects CPython 3.13.9. A quoted
absolute interpreter path with `&` also works.

```powershell
py -3.13 --version
git --version
py -3.13 -m venv ../metrolith-dev
& ../metrolith-dev/Scripts/python.exe -m pip install --require-hashes -r requirements/release-verification.lock
& ../metrolith-dev/Scripts/python.exe -m pip install --no-build-isolation --no-deps -e .
& ../metrolith-dev/Scripts/python.exe -m pip check
& ../metrolith-dev/Scripts/python.exe -m build --no-isolation --outdir ../metrolith-dist
$env:PATH = "$((Resolve-Path '../metrolith-dev/Scripts').Path);$env:PATH"
```

Ubuntu:

```bash
python3.13 --version
git --version
python3.13 -m venv ../metrolith-dev
../metrolith-dev/bin/python -m pip install --require-hashes -r requirements/release-verification.lock
../metrolith-dev/bin/python -m pip install --no-build-isolation --no-deps -e .
../metrolith-dev/bin/python -m pip check
../metrolith-dev/bin/python -m build --no-isolation --outdir ../metrolith-dist
export PATH="$(cd ../metrolith-dev/bin && pwd):$PATH"
```

This intentionally uses the complete hash-verified build environment with
`--no-isolation`. It does not rely on `PIP_CONSTRAINT` leaking into an isolated
backend. Ordinary source installation still uses the exact backend pin in
`pyproject.toml`. Do not pass the full runtime/test lock as build constraints.

Start with tests affected by your change. For documentation changes, run
these checks in the same shell from the source root.

```console
python -m pytest -p no:cacheprovider tests/test_release_documentation.py
metrolith doctor --format text
```

Verify examples in a new directory outside the checkout. The
[research walkthrough](RESEARCH_WORKFLOW.md) supplies the expected values
for one complete experiment. To test the installed wheel independently
of the editable checkout, see [Build & smoke](#build--smoke-scope).

Fixtures may deliberately contain invalid syntax, excluded directory names or
legacy formats. Do not compile or rename them indiscriminately. Historical
reader fixtures and conformance expectations retain their original bytes and
identity manifests. Tests use independent oracles where the metric contract
requires them; current producer output is not an oracle.

`pipeline.py` supplies the CLI; `modules/` contains the engine. `config/` and
`examples/` supply installed data. `validation/artifact_io`, `resources`,
`scripts` and `conformance` provide runtime readers, schemas, validators and
packaged conformance resources. Other retained validation directories are
maintainer test corpora/reference implementations, not runtime dependencies.
Optional external reference adapters require their separately installed tools;
the regular engine does not acquire them.

## Test the historical research commands

The focused checks create temporary local Git repositories and require no
remote. The budget oracle enumerates tie permutations with exact fractions.
The contract tests change future commits and require identical prior
decisions. Git integration compares all five languages against Evolution.
Lineage tests exercise the Python attribution boundaries, detector adapters,
disagreements, both refactoring directions, shared charges and loss of identity.
The optional [replication](COMPLEXITY_REDISTRIBUTION.md#reproduce-the-benchmark)
uses separately acquired data and runs outside the unit suite.

```console
python -m pytest -q tests/test_backtest_budgets.py tests/test_backtest_contract.py tests/test_backtest_git.py tests/test_backtest_cli.py
python -m pytest -q tests/test_lineage_events.py tests/test_lineage_bindings.py tests/test_lineage_sites.py tests/test_lineage_review.py
python -m pytest -q tests/test_lineage_contract.py tests/test_lineage_git.py tests/test_lineage_cli.py
python -m pytest -q tests/test_evolution_git.py tests/test_sensitivity_git.py tests/test_release_documentation.py tests/test_final_release_hardening.py
```

Run `python -m pytest` for the full suite, including the installed-package
and standalone contract checks.

## Exercise the local and artifact paths

Run these checks in the locked development environment.

```console
python -m pytest -q tests/test_local_analysis.py tests/test_preflight.py tests/test_repository_input_v2.py
python -m pytest -q tests/test_phase_a_source.py tests/test_acquisition_v2.py tests/test_pipeline.py tests/test_duplication_d5.py
python -m pytest -q tests/test_artifact_streams.py tests/test_compare_explain_v35.py tests/test_explain_v35.py
python -m pytest -q tests/test_diagnostic_consistency_v35.py tests/test_reproduce_preflight_v35.py tests/test_report_reproduce_perf_v35.py
python -m pytest -q tests/test_semantic_projection.py tests/test_validation_samples.py tests/test_revision_diff.py
```

The offline reproduction test creates a local Git mirror, moves it, and
checks the semantic payload after replay with a small file limit. No
network or user repository is needed. The ledger test forces two local
subjects into separate partitions. It checks both the accounting and the
number of reads used by the report. Tests that mutate a Run use their
own copy. Keep the larger historical cohorts for compatibility cases
that need those populations.

The report and dossier consume the callable ledger once. Their summaries
retain counts per distinct measurement, subject and language. The report
also keeps a batch and the current ranking leaders. Memory for the summaries
therefore depends on the number of distinct values. The underlying Run view
and rendered output can still grow with the input. `CallableReportTests`
checks retention using references to individual rows, preserves the order
of tied values across batches and verifies percentiles against sorted data.
Keep the cognitive aggregate and each distribution column's eligibility
rules separate.

The Git retry test delays a progress reporter until a later attempt is
running. Each attempt owns its clock and cancellation event. A bounded
join can return while an earlier callback is still blocked.

Local regression cases exercise a workspace inside the source, custom output
and temporary roots, file and directory replacements, real links and index
entries on hosts without native link privileges. Use LF bytes for control
files in line-ending fixtures. A test that commits CRLF by accident can
change its result with the developer's `core.autocrlf` setting. Keep the
intentionally noncanonical fixture separate from these controls.

### Optional differential reference tests

The standard test suite and the release verifier need Git and the locked
development environment. To include independent parser and
complexity comparisons, set `ARCHLENS_DIFFVAL_REFS` before starting
Python. It defaults to `.metrolith-reference`. Relative paths resolve
from the starting directory. Keep the research packages separate from
the measurement environment.

| Reference under that root | Windows | Linux and macOS |
|---|---|---|
| Python 3.13.9 | `pyref/Scripts/python.exe` | `pyref/bin/python` |
| Node 22.20.0 | `node-v22.20.0-win-x64/node.exe` | `node/bin/node` |
| Go 1.23.12 | `go/bin/go.exe` | `go/bin/go` |
| Java structural adapter | `jdk/bin/javac.exe` and `java.exe` | `jdk/bin/javac` and `java` |
| TypeScript 5.6.3 | `nodepkgs/node_modules/typescript` | same |

Set `METROLITH_REFERENCE_JDK` to override the JDK `bin` directory. The
Java entity comparison also needs `javac` and `java` on `PATH`. The Python
parser uses Parso 0.8.7. The external cyclomatic comparisons use Lizard
in the reference interpreter, or ESLint and `@typescript-eslint/parser`
under `nodepkgs/node_modules` for TypeScript. See the [tool pins](../validation/differential/reference/environment.py)
and [adapter drivers](../validation/differential/reference/complexity_drivers.py).

```sh
python -m pytest -q -rs tests/test_differential_validation.py tests/test_reference_complexity_adapters_c4.py tests/test_reference_java_adapter_c4.py tests/test_reference_jsts_adapter_c4.py tests/test_complexity_campaign_c4d.py
```

Check the reasons printed by `-rs`. An absent optional tool or historical
archive can leave a case untested. Count only executed comparisons as
evidence. The JavaScript entity tests run all five inputs together when
Node and TypeScript are present. A failed process or a mismatched version
in that environment fails the check.
The five-language entity study also checks that unavailable comparisons
have evidence paths, an explicit reason and no numeric difference.

#### Cognitive reference tests

The external comparisons use the [study pins](../validation/differential/cognitive_definitions.py)
in a separate environment. Set `ARCHLENS_DIFFVAL_REFS` to its root, then
run `python -m pytest -q -rs tests/test_cognitive_harness_g2a.py`. The
live probes check each available language independently. The Python probe
needs the cognitive package in the isolated reference interpreter. A
parser-only reference environment is insufficient. The Go probe reads
the embedded build information from `gocognit`. The compiler used to
build that binary and the toolchain used for measurement have separate
pins. Suffixes permitting automatic toolchain selection are rejected.

Historical 1.9 and 1.10 persistence checks use the original Run archives
under `l2c4/layer2-go-shop` and `g1c/go-shop`, respectively, and report a
skip when an archive is absent. Current persistence and mutation tests
create their own Runs. Report skips with their reasons in research results.

When measuring startup, run each CLI in a new interpreter. For large
tables, check row counts and content as well as time and peak allocations.
Keep timing measurements out of correctness assertions. See the
[performance guide](REPRODUCIBILITY.md#measuring-performance).

## Build & smoke scope

[Build & smoke](../.github/workflows/package-smoke.yml) is a secretless Ubuntu
24.04 / CPython 3.13.9 job: standalone sdist and wheel build, strict Twine,
`tests/test_release_documentation.py`, `tests/test_pypi_preparation.py`,
`tests/test_pypi_patch_release.py` and the CLI identity and trust checks
listed in `check_release_surface`, then an
isolated wheel installation, pip check, version/help/doctor and one packaged
local example with report/explain/validate. It exercises the four installed
research commands on a bundled local repository and reopens each JSON file
as HTML. The documentation checks resolve local links, compare the command
table with the parser and parse distinct CLI examples without executing
Markdown. The workflow has a 20-minute timeout and read-only
repository permissions. It uploads nothing and has no publishing privileges.
Normal branch pushes and pull requests run it; manual dispatch supports a bounded
check after a `[skip ci]` documentation commit. Its main-branch badge follows
current workflow state, not a permanently pinned successful commit.

The [CI workflow](../.github/workflows/ci.yml) runs the full verifier on
Windows and Ubuntu 24.04. Use `ubuntu-24.04` for Linux jobs that install
CPython 3.13.9, including the protected workflow and the local Action example.
The Ubuntu 26.04 runner could not resolve that exact build. Check interpreter
availability on both platforms before changing the runner matrix.

Record skipped jobs as **NOT RUN**. Measure performance and review protected
policy admission separately. For documentation changes, use Build & smoke. The manual
[publisher](PYPI_PUBLISHING.md) requires the exact reviewed runtime and
producer identities for the intended version.

## Release engineering: separate artifact-validation environment

Stay in the same source root. The complete pinned Twine closure in
[artifact-validation.lock](../requirements/artifact-validation.lock) includes
the platform-specific Windows/Linux dependencies. It is not a runtime extra.

PowerShell:

```powershell
python -m venv ../metrolith-validate
& ../metrolith-validate/Scripts/python.exe -m pip install --require-hashes -r requirements/artifact-validation.lock
& ../metrolith-validate/Scripts/python.exe -m pip check
& ../metrolith-validate/Scripts/python.exe -m twine check --strict ../metrolith-dist/metrolith-4.1.0-py3-none-any.whl ../metrolith-dist/metrolith-4.1.0.tar.gz
```

Ubuntu:

```bash
python3.13 -m venv ../metrolith-validate
../metrolith-validate/bin/python -m pip install --require-hashes -r requirements/artifact-validation.lock
../metrolith-validate/bin/python -m pip check
../metrolith-validate/bin/python -m twine check --strict ../metrolith-dist/metrolith-4.1.0-py3-none-any.whl ../metrolith-dist/metrolith-4.1.0.tar.gz
```

Strict Twine checks metadata and README rendering; it does not scan for
vulnerabilities. Advisory scanning is a separate maintainer operation requiring
its own explicitly provisioned scanner environment and dated database evidence.
Neither scanning nor Twine uploads the package in this procedure.

An extracted sdist is independently buildable without a Git repository or
private sibling inputs, using the same locked build steps. Install the exact
resulting wheel in a fresh user environment and run `pip check`, version/help/
doctor, the packaged tutorial, schemas and affected installed tests outside the
source copy. Include a plain directory and the tutorial with Git absent from
PATH. Then restore Git for the working tree, revision and history checks.

For a committed release, `python tools/release_verify.py --output EXTERNAL_PATH`
requires a clean committed tree, the reviewed lock and supported interpreter.
The verifier compares filenames and SHA-256 digests with the Git export and
compiles the program, release tools and reference adapters. Its first test pass
checks release rules, action metadata, static guards and packaging diagnostics.
The full suite then runs every test module, including the action integrations
and the wheel policy build. The evidence records the exact preflight selectors.
The verifier also builds the distributions and checks installed conformance.

Release verification and package preparation ignore inherited `PYTEST_ADDOPTS`,
`PYTEST_PLUGINS` and `PYTHONOPTIMIZE` and disable plugin discovery. This prevents
a local filter or `--collect-only` from turning a partial run into a successful
release check. Direct `python -m pytest` commands keep your local options.
Source archive normalization uses a temporary uncompressed tar on disk to sort
members and stream their contents. Allow room for that file in the build
directory. Windows and Ubuntu CI run the verifier independently.

Normative references: [METRIC_CONTRACT_V3](METRIC_CONTRACT_V3.md), [COMPLEXITY_CONTRACT_V1](COMPLEXITY_CONTRACT_V1.md),
[COMPLEXITY_CONTRACT_V2](COMPLEXITY_CONTRACT_V2.md), [ARTIFACT_CONTRACTS_V35](ARTIFACT_CONTRACTS_V35.md),
[ANALYSIS_SCOPE_HASH_V2](ANALYSIS_SCOPE_HASH_V2.md), [REPORT_VIEW_CONTRACT_V1](REPORT_VIEW_CONTRACT_V1.md), and the three
`DUPLICATION_*_CONTRACT_V1.md` files in this directory. The earlier metric
contract remains a compatibility reference.

See [optional differential reference tests](#optional-differential-reference-tests)
for local tool layouts. No external research acquisitions are shipped.
