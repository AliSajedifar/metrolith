# Changelog

## 4.1.0 - unreleased

### Research workflows

[Follow one seven-commit example](docs/RESEARCH_WORKFLOW.md) through all four commands.

- Add `metrolith evolution` for direct comparisons and first-parent histories.
  Trace cyclomatic and cognitive complexity, inspect proposed renames and moves,
  and find increases hidden by file aggregates. Include stable files with
  `--all-files`. Review text, Markdown or interactive offline HTML, or export
  observations to CSV. Reopen saved `metrolith-evolution` JSON
  format 1.0.0 without repeating the analysis. Existing Run, Changed Code
  and Policy contracts retain their meanings.
- Add `metrolith sensitivity` for snapshots, completed Runs and Git transitions.
  Compare rankings, review budgets with ties, directions and user-defined
  thresholds, including the exact range that keeps every flag stable.
  Save replayable JSON, function and decision CSVs, text, Markdown
  or a self-contained HTML report. See the [guide](docs/METRIC_SENSITIVITY.md).
- Add `metrolith backtest` for [budget-aware temporal backtesting](docs/TEMPORAL_BACKTESTING.md).
  Compare function rankings against later body edits over first-parent Git
  history, vary review costs and separate unknown outcomes from sampling error.
  Reopen versioned studies offline and export an interactive HTML report,
  text, Markdown or four CSV tables.
- Add `metrolith lineage` for [refactoring-aware complexity redistribution](docs/COMPLEXITY_REDISTRIBUTION.md).
  Bind reviewed or imported Python Extract Method and Inline Method events
  to first-parent Git snapshots. Reconcile predicate sites, price shared
  helpers once, compare live and fixed rankings, and follow later body edits.
  Include versioned offline replay, HTML and research CSVs, a seven-commit
  demo and a pinned replication for Texar, dit and ffmpeg-python.

### Installation and verification

- Report Git as optional in `doctor` until a source mode requires it. Plain
  directories and the local tutorial work with a Git-free installation.
- Exercise all four research commands and their offline HTML reports from
  the installed wheel. Align the installation guide, command table, citation
  and manual release checks with the 4.1.0 package.
- Update the locked build backend, certificate bundle and HTTP client used
  for verification. Keep the application dependencies unchanged.
- Prevent inherited pytest options from silently skipping release tests.
  Run the wheel policy build and action integration cases in the full suite
  once. Stream source archive normalization and compare exported file hashes
  to reduce memory use during packaging.

### Measurement, performance and compatibility

- Resolve repository roots consistently when reporting endpoint, test and
  database paths. Relative inputs such as `.` and Windows short paths now
  produce the same repository-relative names as the full path.
- Check actual backtest cohorts before rejecting a large decision estimate.
  Count excluded functions once per cutoff, skip comparisons for empty
  cohorts and charge draws only to sampled rankings. Retain the resource
  ceilings and the original decision and outcome definitions. Avoid repeated
  body comparisons for unchanged functions along a history link.
- Fix local analysis, comparisons and reproduction. Plain directories and
  the packaged tutorial work without Git. Local revisions use verified Git
  blobs. Tracked-only snapshots respect the selected working tree. File
  and callable ledgers, normalized inputs and comparisons keep separate
  local subjects even when their URLs are empty.
- Recognize Metrolith's own Runs inside a workspace without skipping
  unrelated files. Keep worktree snapshots valid across file, directory
  and link replacements. Use the prepared external temporary directory.
  Remove HTTP user information and URL parameters from recorded Git origins.
  Preserve case in POSIX path digests for local subject keys.
- Expose file-size and Git timeout settings for local measurements and
  research commands. Support `--no-full-inventory` for explicit overrides
  and accept mixed-case language names. Use one effective configuration
  for duplication, Git enumeration and analysis. Diagnose invalid numeric
  settings before acquisition. See the [CLI guide](docs/USAGE.md#control-file-size-git-timeouts-and-inventory-detail).
- Skip policy-pruned blobs when capturing a local commit while retaining
  exclusion boundaries, Git entry counts and link-target evidence.
- Bind progress reporting to each Git attempt. A delayed reporter now
  stops when its attempt ends, including during a retry.
- Share exact frequency counts between HTML reports and dossiers. Keep
  ranking leaders in ledger order across batches and compute percentiles
  from observed counts. Ignore boolean and fractional cells in integer
  rankings and aggregates. Remove the superseded dossier admission code.
- Accept full SHA-256 object IDs from local Git repositories in validation
  and duplication reports. Report malformed Run headers and result rows
  consistently across commands. Check Run identity across status and manifest.
- Write Artifact Schema 1.13.0 with corrected normalized input, contribution
  and retry row contracts. Inventory 1.8 accepts non-source files without
  a detected language and preserves unknown sizes for skipped links,
  submodules and failed reads. Keep prior versions readable. Reconcile input
  counts, duplicate representatives and result identities before reproduction.
- Disambiguate colliding artifact names and source input filenames. Hash
  the original input bytes during parsing and preserve physical line
  numbers. Reconcile commit verification and acquisition outcomes,
  inventory records, callable counts and per-language file contributions.
  Distinguish unavailable measurements from measured zeros. Report failures even when a valid
  Run was written. Preserve planned and processed counts under fail-fast.
- Include contracts, subject and scope identity, file contributions and
  individual callable values in the default `compare` command. It now
  exits 3 for invalid evidence. Exit 1 indicates an observed difference.
  Keep the historical validation digest and projection hashes separate.
- Fix generated-file header detection when source follows a block comment.
  Repair the independent file and entity comparison scripts and label
  historical remeasurements explicitly.
- Preserve execution mode, inventory selection and file size limits when
  rerunning pinned inputs. Report failed attempts and unresolved scopes.
  Add `reproduce --cache-root` to select the same mirror directory for
  preflight and execution. Document [comparison and reproduction](docs/REPRODUCIBILITY.md#comparing-runs).
- Update the Explain, Reproduction and Performance output formats to
  1.4.0, 1.2.0 and 1.1.0 respectively. Retain the earlier schema files.
  Check timing profile identity and raw samples before reporting a delta.
- Reduce CLI startup work and repeated filesystem and parser probes.
  Validate JSON documents one at a time in `--schema-only` mode.
  Stream CSV and JSON Lines, check declared ledger partitions and row
  counts, and read the callable ledger once per HTML report. Reuse syntax
  trees on unchanged source bytes, avoid repeated ledger reads in `diff`
  and traverse deeply nested syntax without Python recursion. Consolidate
  repeated test setups and keep separate mutable fixtures for error cases.
  Run optional cognitive reference checks for each available language.
  Use platform-specific paths for [reference tools](docs/DEVELOPMENT.md#optional-differential-reference-tests)
  and report missing optional packages separately from comparison failures.
- Local revision reads use the original Git objects and ignore inherited
  paths for other repositories. Bounded JSON reads size the initial buffer
  from the observed file size and keep the original limit if the file grows.

## 4.0.1 - 2026-09-15

[Metrolith 4.0.1](https://pypi.org/project/metrolith/4.0.1/) was published on
**2026-09-15 UTC** from `bb04e053ad35d6940779eaf1fd37a23b436c4ed5` in
[run 34944902313](https://github.com/AliSajedifar/metrolith/actions/runs/34944902313).

- Prepare Python token byte coordinates once per selected-source extraction,
  retaining body-local admission, spans and output semantics. In a bounded
  hosted comparison of one Python-heavy repository, Duplication took about
  6.04 seconds instead of 12.18 seconds; mean total time was 25.606 instead of
  31.669 seconds (two runs per variant). One moderate repository pair took
  23.619 instead of 24.682 seconds. These are workload-specific observations,
  not a universal speedup guarantee.
- Preserve Policy, validation and the existing optional-Duplication provenance
  limitation. This release does not change schema initialization or concurrency.
- Improve current documentation, PyPI onboarding, recorded examples and package smoke checks.
  These changes are not included in the already published 4.0.0 distributions.

## 4.0.0 - 2026-09-13

Released on [production PyPI](https://pypi.org/project/metrolith/4.0.0/).
Date convention: first production upload in UTC, as recorded by
[PyPI file metadata](https://pypi.org/pypi/metrolith/4.0.0/json).
[Publishing run](https://github.com/AliSajedifar/metrolith/actions/runs/34788631105)
used source `0fba1c9d0b57fa16524ca8bb9ac4315430442f95`.


- Make `metrolith` the canonical console command and distribution. Retain
  `archlens`/`arch-bench` aliases, environment fallbacks and frozen format IDs.
- Provide local directory, working-tree, tracked-only and exact-revision analysis,
  packaged offline examples, Run explanations and derived dossiers.
- Preserve installed evaluator provenance and explicit partial/unavailable states.
- Validate native snapshot Check output and protect exporter inputs, including
  handwritten files with generic Markdown/HTML prefixes.

### Hotspot and Duplication Policy integration

Policy admits matching optional `hotspots` and Duplication evidence through `--hotspots` and `--duplication`. Policy 2.1 and Policy 2.2 retain their respective
versioned evidence contracts; missing evidence cannot silently pass a rule.

## 3.8.0 - unreleased

The earlier command family supplied `archlens diff`, `archlens duplication` and
`archlens changed` under their versioned contracts. Existing machine identifiers
and supported artifact readers remain compatible; this note does not assert a
historical public package release.
