# Releasing Metrolith

## Published baseline for the 4.1.0 workflow

[Metrolith 4.0.1](https://pypi.org/project/metrolith/4.0.1/) was published on
**2026-09-15 UTC** from `bb04e053ad35d6940779eaf1fd37a23b436c4ed5` in
[run 34944902313](https://github.com/AliSajedifar/metrolith/actions/runs/34944902313).

4.0.0 was published on **2026-09-13 UTC**, from
`0fba1c9d0b57fa16524ca8bb9ac4315430442f95` in
[run 34788631105](https://github.com/AliSajedifar/metrolith/actions/runs/34788631105).
See the [publication record](PYPI_PUBLISHING.md) for exact PyPI file hashes.
Current documentation corrections do not replace published bytes.

## Checklist for 4.1.0

The manual publisher checks the 4.0.1 hashes and requires 4.1.0 to be
absent on PyPI. It cannot replace an existing release.
A later release needs its own version, payload and ProducerIdentity review.
Build & smoke covers the installed examples. Use both release verification
jobs for full qualification.

1. Confirm version, license, maintainer metadata and controlled repository URLs.
   Do not infer identity, citation status or publication rights.
2. Review exactly the source being released, including corrected working files.
   For an authorized committed release, install the reviewed lock and run
   `tools/release_verify.py` with its evidence output outside the repository.
3. Build a new sdist and wheel, verify standalone sdist builds, installed runtime
   resources, applicable tests and strict Twine checks. Record filenames,
   sizes and SHA-256 identities for those exact artifacts.
4. Review the GitHub tree, sdist and wheel separately. Check the README links,
   citation, examples, schemas, packaged assets, licenses and intended fixtures.
   Exclude private evidence, local paths, credentials, caches and working data.
5. Confirm protected CI provenance and baseline source configuration. Review
   the evaluator commit, source digest, runtime lock digest and compatible
   producer with the owner before changing any protected baseline. Local checks
   do not establish protected authority.
6. Publish only the approved version, source and exact distribution artifacts
   to the approved destinations. A changed artifact needs a new identity.

Build instructions are in [DEVELOPMENT](DEVELOPMENT.md); equivalence limits are in
[REPRODUCIBILITY](REPRODUCIBILITY.md). This checklist performs no upload or Git operation.

Navigation: [usage](USAGE.md) · [project README](../README.md).
