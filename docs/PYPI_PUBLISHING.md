# PyPI publication record and future releases

## Metrolith 4.1.0

The [4.1.0 changelog](../CHANGELOG.md#410---2026-12-16) describes this release.
The [manual workflow](#manual-workflow-for-410) prepares both archives from
one commit. Check the [project on PyPI](https://pypi.org/project/metrolith/)
for the published files. The records below identify the earlier releases.

## Completed 4.0.1 publication

[Metrolith 4.0.1](https://pypi.org/project/metrolith/4.0.1/) was published on
**2026-09-15 UTC** from `bb04e053ad35d6940779eaf1fd37a23b436c4ed5` in
[run 34944902313](https://github.com/AliSajedifar/metrolith/actions/runs/34944902313).
The [PyPI release metadata](https://pypi.org/pypi/metrolith/4.0.1/json)
and the downloaded files identify this baseline.

| File | Bytes | SHA-256 |
|---|---:|---|
| `metrolith-4.0.1-py3-none-any.whl` | 1,012,121 | `f4e62135b24aa1c3a932776844e960a76e66b10133f16af3570980f8fe29172d` |
| `metrolith-4.0.1.tar.gz` | 9,395,016 | `002468f5663b019251e09ce8cdfb68242efd46520519c06f2ca1c73b2939ff7f` |

## Completed 4.0.0 publication

[Metrolith 4.0.0](https://pypi.org/project/metrolith/4.0.0/) was published to
production PyPI on **2026-09-13**, using the first production upload date in UTC.
The wheel arrived at `2026-09-13T23:09:04.37946Z`; the sdist followed at
`2026-09-13T23:09:06.49975Z`.
[PyPI JSON](https://pypi.org/pypi/metrolith/4.0.0/json) records the file identities.
[Publishing run 34788631105](https://github.com/AliSajedifar/metrolith/actions/runs/34788631105)
completed successfully from commit
[`0fba1c9d0b57fa16524ca8bb9ac4315430442f95`](https://github.com/AliSajedifar/metrolith/commit/0fba1c9d0b57fa16524ca8bb9ac4315430442f95).

| Published file | SHA-256 |
|---|---|
| `metrolith-4.0.0-py3-none-any.whl` | `bddeca14d71485529f54c5639c43d0ba193694a45a011b93336751ac85c38a5a` |
| `metrolith-4.0.0.tar.gz` | `0c93efa7485c5a2a38ae5904069e8abbd2a5fadeec1a72b781248f6df955c95f` |

PyPI also exposes [wheel provenance](https://pypi.org/integrity/metrolith/4.0.0/metrolith-4.0.0-py3-none-any.whl/provenance)
and [sdist provenance](https://pypi.org/integrity/metrolith/4.0.0/metrolith-4.0.0.tar.gz/provenance).
The retained statements identify those hashes and the GitHub publishing workflow.
Downloading and hashing files checks file identity; it does not independently
perform every cryptographic attestation verification step.

The retrospective [GitHub Release](https://github.com/AliSajedifar/metrolith/releases/tag/v4.0.0)
was published on **2026-09-15 UTC**, separately from the original PyPI upload.
Its `v4.0.0` tag targets the publishing commit above. Its attached wheel and sdist
are those unchanged PyPI files, accompanied by `SHA256SUMS.txt`; no new PyPI
upload occurred. Later main documentation is outside the original tagged source.

The original packaged README was source-first, and its changelog/citation still
called 4.0.0 unreleased. Current GitHub documentation corrects these statements.
It does **not** modify the long description, citation or other bytes embedded in
published 4.0.0. Source metadata now links the website; published metadata remains
as uploaded. Carry revised documentation into a separately approved new version.
Do not re-upload, delete, yank or cosmetically relabel the existing files.

## Manual workflow for 4.1.0

[`publish-pypi.yml`](../.github/workflows/publish-pypi.yml) is manual, restricted
to this repository's `main`, with `publish` defaulting to false. Its protected
`pypi` environment separates preparation from the OIDC upload job. Only upload
has `id-token: write`; that job downloads its own run's exact artifact by ID and
verifies manifest/file hashes before the pinned PyPA publishing action.

Preparation checks 441 runtime members, the reviewed installed payload
digest and the ProducerIdentity from an actual local Run. It builds from a
clean Git export using CPython 3.13.9 and locked tools, builds the wheel from
the sdist, checks wheel members against source bytes, validates both archives
with strict Twine, and runs the installed tutorial. It also measures the
bundled Git example and reopens evolution, sensitivity, backtest and lineage
JSON as offline HTML outside the checkout.

The upload job checks the repository, source commit, run, attempt, preparation
results, filenames, wheel metadata, sizes and digests before consulting PyPI.
It requires both non-yanked 4.0.1 files above and an unused 4.1.0 version.
An unexpected baseline, network error or existing version stops the job.
There is no automatic retry or replacement.

The owner reviews the exact same-run artifacts at the `pypi` environment
gate. The separate `ci.yml` invokes `tools/release_verify.py` on Windows
and Ubuntu. Run full verification on the source intended for publication.

## Future release procedure

1. Obtain approval for the new version and exact intended source. Follow the
   [release checklist](PUBLIC_RELEASE_CHECKLIST.md), including deliberate full
   qualification and review of new documentation and installed data identities.
2. For any later release, review the frozen publisher before use. Update
   version and file expectations, installed payload and producer digests,
   baseline identities and unused-version checks together. Preserve
   fail-closed behavior, immutable artifact binding and approval separation.
3. Confirm the owner's PyPI Trusted Publisher and GitHub `pypi` environment
   controls: repository `AliSajedifar/metrolith`, workflow `publish-pypi.yml`,
   environment `pypi`, allowed branch `main`, and required owner review. A YAML
   environment name alone does not prove that these controls are configured.
4. After that workflow update is separately reviewed, prepare one publishing run
   with upload held at the personal environment approval gate. Review its exact source SHA, metadata, README rendering,
   standalone archives, hashes, installed resources and check evidence. Retain
   copies before temporary Actions artifacts expire.
5. Only with explicit publication authorization, request publication and have
   the owner approve that run's exact pair. Do not substitute an earlier build's
   hashes. Keep uploading isolated from checkout, builds and installation; never
   add `skip-existing` to disguise a conflict.
6. Read production PyPI file metadata and provenance back, authenticate downloads,
   and test fresh index installations outside the checkout. Record historical
   upload time separately from any later GitHub Release creation time.

A GitHub Release is independent of PyPI success. A retrospective `v4.0.0` must
target the publishing commit above, never a later docs or performance commit.
The current unrestricted `ci.yml` push trigger also reacts to tags; creating a
tag can launch full qualification. Review event effects before any tag/release
write. No tag is needed for installation from PyPI.

References: [Trusted Publishing](https://docs.pypi.org/trusted-publishers/using-a-publisher/),
[GitHub environments](https://docs.github.com/en/actions/how-tos/deploy/configure-and-manage-deployments/manage-environments),
[PyPI README guidance](https://packaging.python.org/en/latest/guides/making-a-pypi-friendly-readme/).
