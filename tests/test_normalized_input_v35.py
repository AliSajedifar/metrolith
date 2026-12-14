"""Phase 5 tests: complete normalized-input ledger and its derivations.

Plan section 11. The ledger must retain every accepted source row — disabled
rows, identical duplicates, and repositories whose acquisition failed — and the
frozen and retry artifacts must be derivable from it.
"""

import csv
import hashlib
import shutil
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from modules.acquisition import AcquiredRepository, AcquisitionRecord
from modules.benchmark_runner import run_benchmark
from modules.config import PROGRAM_VERSION, AnalysisConfig
from modules.normalized_input import (
    DISPOSITION_FAILED_ACQUISITION,
    DISPOSITION_SKIPPED_DISABLED,
    DISPOSITION_SKIPPED_DUPLICATE,
    DUPLICATE_IDENTICAL,
    DUPLICATE_REPRESENTATIVE,
    NORMALIZED_INPUT_COLUMNS,
    derive_frozen_rows,
    derive_retry_rows,
    normalize_input_files,
    normalize_specs,
    reconcile_counts,
)
from modules.repository_input import InputValidationError, RepositorySpec

SHA_A = "a" * 40
SHA_B = "b" * 40
SHA_REQUESTED = "c" * 40


def spec(url, *, enabled=True, sha=None, line=2, file="repositories.csv", notes=""):
    return RepositorySpec(
        url=url, architecture_type="monolith", expected_language="Python",
        commit_sha=sha, enabled=enabled, notes=notes, input_file=file, input_line=line,
    )


class PopulationCompletenessTests(unittest.TestCase):
    def test_local_subjects_are_distinct_and_results_are_matched_independent_of_order(self):
        from modules.normalized_input import apply_results

        with tempfile.TemporaryDirectory() as root:
            subjects = []
            for name in ("left", "right"):
                path = Path(root) / name
                path.mkdir()
                subjects.append(RepositorySpec(url="", architecture_type="unknown",
                                               local_path=str(path), subject_key=name))
            result = normalize_specs([*subjects, subjects[0]])
        self.assertEqual(len(result.executing_rows()), 2)
        apply_results(result, [
            {"subject_key": "right", "analysis_status": "failed",
             "acquisition": {"commit_verification_status": "failed"}},
            {"subject_key": "left", "analysis_status": "complete",
             "acquisition": {"analyzed_commit_sha": SHA_A, "commit_verification_status": "verified"}},
        ])
        self.assertEqual([row.execution_disposition for row in result.rows],
                         ["executed", "failed_acquisition", "skipped_duplicate"])
        self.assertEqual(result.rows[0].analyzed_sha, SHA_A)
        self.assertEqual(result.rows[1].commit_verification_state, "not_evaluable")
        self.assertEqual(derive_frozen_rows(result), [])
        self.assertEqual(derive_retry_rows(result), [])

    def test_disabled_rows_are_retained(self):
        result = normalize_specs([
            spec("https://github.com/acme/one", line=2),
            spec("https://github.com/acme/two", enabled=False, line=3),
        ])
        self.assertEqual(result.accepted_row_count, 2)
        self.assertEqual(result.disabled_row_count, 1)
        disabled = result.by_url("https://github.com/acme/two")[0]
        self.assertFalse(disabled.normalized_enabled)
        self.assertEqual(disabled.original_enabled, "FALSE")
        self.assertEqual(disabled.execution_disposition, DISPOSITION_SKIPPED_DISABLED)
        # It must not appear in the execution set.
        self.assertEqual(len(result.executing_rows()), 1)

    def test_identical_duplicates_are_retained_and_traceable(self):
        result = normalize_specs([
            spec("https://github.com/acme/one", line=2),
            spec("https://github.com/acme/one", line=7),
        ])
        self.assertEqual(result.accepted_row_count, 2)
        self.assertEqual(result.duplicate_rows_dropped, 1)

        rows = sorted(result.rows, key=lambda item: item.original_row_index)
        self.assertEqual(rows[0].duplicate_classification, DUPLICATE_REPRESENTATIVE)
        self.assertEqual(rows[1].duplicate_classification, DUPLICATE_IDENTICAL)
        # The dropped duplicate points back at its representative.
        self.assertEqual(rows[1].duplicate_representative_source_row, 0)
        self.assertEqual(rows[1].execution_disposition, DISPOSITION_SKIPPED_DUPLICATE)
        self.assertEqual(rows[1].original_input_line, 7)
        self.assertEqual(len(result.executing_rows()), 1)

    def test_requested_sha_is_retained_on_every_row(self):
        result = normalize_specs([spec("https://github.com/acme/one", sha=SHA_REQUESTED)])
        self.assertEqual(result.rows[0].requested_sha, SHA_REQUESTED)

    def test_source_row_index_is_stable_and_dense(self):
        result = normalize_specs([
            spec("https://github.com/acme/one", line=2),
            spec("https://github.com/acme/two", enabled=False, line=3),
            spec("https://github.com/acme/one", line=4),
        ])
        self.assertEqual(
            [row.original_row_index for row in result.rows], [0, 1, 2]
        )

    def test_same_named_csv_files_keep_distinct_portable_hashes_and_physical_lines(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        files = []
        for source in ("one", "two"):
            path = root / source / "repos.csv"
            path.parent.mkdir()
            path.write_bytes((
                '\ufeffurl,notes\r\n'
                f'https://github.com/acme/{source},"first\r\nsecond"\r\n'
                '\r\n'
                f'https://github.com/acme/{source}-extra,more\r\n'
            ).encode("utf-8"))
            files.append(path)

        forward = normalize_input_files(files)
        reverse = normalize_input_files(reversed(files))
        self.assertEqual(forward.aggregate_hash, reverse.aggregate_hash)
        self.assertEqual(set(forward.source_files), {"repos.csv#1", "repos.csv#2"})
        self.assertEqual([row.original_input_line for row in forward.rows], [2, 5, 2, 5])
        self.assertEqual(
            [row.source_input_file_sha256 for row in forward.rows],
            [hashlib.sha256(path.read_bytes()).hexdigest() for path in files for _ in range(2)],
        )
        self.assertEqual(forward.rows[0].notes, "first\r\nsecond")
        files[0].write_bytes(files[0].read_bytes().replace(b"more", b"changed"))
        self.assertNotEqual(forward.aggregate_hash, normalize_input_files(files).aggregate_hash)

    def test_no_absolute_path_is_stored_in_a_portable_field(self):
        private_path = Path(tempfile.gettempdir()).resolve() / "secret" / "place" / "repositories.csv"
        self.assertTrue(private_path.is_absolute())
        result = normalize_specs([
            spec("https://github.com/acme/one", file=str(private_path)),
        ])
        self.assertEqual(result.rows[0].source_input_file_id, "repositories.csv")


class ConflictingDuplicateTests(unittest.TestCase):
    """Conflicting duplicates stay fatal; they never reach a ledger."""

    def test_conflicting_duplicate_is_fatal_and_names_every_row(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "repositories.csv"
            path.write_text(
                "url,architecture_type,expected_language,commit_sha,enabled,notes\n"
                "https://github.com/acme/one,monolith,Python,,true,first\n"
                "https://github.com/acme/one,microservices,Python,,true,second\n",
                encoding="utf-8",
            )
            with self.assertRaises(InputValidationError) as caught:
                normalize_input_files([path])
        joined = "\n".join(caught.exception.errors)
        self.assertIn("conflicting duplicate", joined)
        self.assertIn(":2", joined)
        self.assertIn(":3", joined)


class DerivationTests(unittest.TestCase):
    def _executed_result(self):
        result = normalize_specs([
            spec("https://github.com/acme/ok", sha=SHA_REQUESTED, line=2),
            spec("https://github.com/acme/failed", sha=SHA_REQUESTED, line=3),
            spec("https://github.com/acme/disabled", enabled=False, line=4),
        ])
        from modules.normalized_input import apply_results

        apply_results(result, [
            {
                "repository_url": "https://github.com/acme/ok",
                "analysis_status": "complete",
                "acquisition": {
                    "analyzed_commit_sha": SHA_A,
                    "commit_verification_status": "verified",
                },
            },
            {
                "repository_url": "https://github.com/acme/failed",
                "analysis_status": "failed",
                "requested_commit_sha": SHA_REQUESTED,
                "acquisition": {
                    "analyzed_commit_sha": None,
                    "commit_verification_status": "not_evaluable",
                },
            },
        ])
        return result

    def test_failed_acquisition_keeps_its_requested_sha(self):
        # Finding F-5. This is the 7ep control's shape.
        result = self._executed_result()
        failed = result.by_url("https://github.com/acme/failed")[0]
        self.assertEqual(failed.execution_disposition, DISPOSITION_FAILED_ACQUISITION)
        self.assertIsNone(failed.analyzed_sha)
        self.assertEqual(failed.requested_sha, SHA_REQUESTED)
        self.assertFalse(failed.measured_scope_inclusion)

    def test_retry_derivation_falls_back_to_the_requested_sha(self):
        rows = {row["url"]: row for row in derive_retry_rows(self._executed_result())}
        self.assertEqual(rows["https://github.com/acme/failed"]["commit_sha"], SHA_REQUESTED)
        self.assertEqual(rows["https://github.com/acme/ok"]["commit_sha"], SHA_A)

    def test_frozen_derivation_requires_a_verified_analyzed_sha(self):
        rows = {row["url"]: row for row in derive_frozen_rows(self._executed_result())}
        self.assertIn("https://github.com/acme/ok", rows)
        # A failed acquisition must never enter the frozen set: a frozen input
        # asserts reproducibility that an unacquired repository cannot support.
        self.assertNotIn("https://github.com/acme/failed", rows)
        self.assertEqual(rows["https://github.com/acme/ok"]["commit_sha"], SHA_A)

    def test_disabled_rows_never_enter_frozen_or_retry(self):
        result = self._executed_result()
        urls = {row["url"] for row in derive_frozen_rows(result)}
        urls |= {row["url"] for row in derive_retry_rows(result)}
        self.assertNotIn("https://github.com/acme/disabled", urls)

    def test_dropped_duplicates_never_enter_derivations(self):
        result = normalize_specs([
            spec("https://github.com/acme/one", line=2),
            spec("https://github.com/acme/one", line=3),
        ])
        from modules.normalized_input import apply_results

        apply_results(result, [{
            "repository_url": "https://github.com/acme/one",
            "analysis_status": "complete",
            "acquisition": {
                "analyzed_commit_sha": SHA_A, "commit_verification_status": "verified",
            },
        }])
        self.assertEqual(len(derive_frozen_rows(result)), 1)
        self.assertEqual(len(derive_retry_rows(result)), 1)


class ReconciliationTests(unittest.TestCase):
    def test_counts_reconcile_with_a_matching_manifest(self):
        result = normalize_specs([
            spec("https://github.com/acme/one", line=2),
            spec("https://github.com/acme/two", enabled=False, line=3),
            spec("https://github.com/acme/one", line=4),
        ])
        self.assertEqual(reconcile_counts(result, {
            "input_row_count": 3,
            "skipped_disabled_count": 1,
            "duplicate_rows_dropped": 1,
        }), [])

    def test_count_disagreement_is_reported(self):
        result = normalize_specs([spec("https://github.com/acme/one")])
        problems = reconcile_counts(result, {"input_row_count": 99})
        self.assertEqual(len(problems), 1)
        self.assertIn("manifest records 99", problems[0])


class EndToEndLedgerTests(unittest.TestCase):
    """The ledger must actually be emitted by a real run."""

    @classmethod
    def setUpClass(cls):
        temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        cls.root = Path(temporary.name)
        cls.repo = cls.root / "fixture"
        cls.repo.mkdir()
        (cls.repo / "app.py").write_text(
            "class App:\n    def run(self):\n        return 1\n", encoding="utf-8"
        )
        cls.input = cls.root / "repositories.csv"
        cls.input.write_text(
            "url,architecture_type,expected_language,commit_sha,enabled,notes\n"
            f"https://github.com/acme/mono,monolith,Python,{SHA_A},true,one\n"
            f"https://github.com/acme/micro,microservices,Python,{SHA_B},true,two\n"
            f"https://github.com/acme/off,monolith,Python,,false,disabled row\n"
            f"https://github.com/acme/mono,monolith,Python,{SHA_A},true,one\n",
            encoding="utf-8",
        )

        # The assertions below only read this completed run.
        cls.run_path = cls._build_run()

    @classmethod
    @contextmanager
    def _acquire(cls, spec_, config, mode="latest", progress=None):
        del config, mode, progress
        sha = SHA_A if spec_.repository_name == "mono" else SHA_B
        yield AcquiredRepository(
            cls.repo,
            AcquisitionRecord(
                repository_url=spec_.url,
                repository_owner=spec_.owner,
                repository_name=spec_.repository_name,
                requested_commit_sha=spec_.commit_sha,
                analyzed_commit_sha=sha,
                resolved_ref="refs/heads/main",
                default_branch="main",
                acquisition_mode="offline",
                cache_status="reused",
                remote_checked=False,
                fetch_timestamp=None,
                checkout_timestamp="2026-08-01T00:00:00Z",
                commit_verification_status="verified",
                fetch_method="offline_cache",
            ),
        )

    @classmethod
    def _build_run(cls):
        config = AnalysisConfig.from_env(
            output_root=cls.root / "output",
            cache_root=cls.root / "cache",
            temporary_directory=cls.root / "temp",
            workers=1,
        )
        with (
            patch("modules.benchmark_runner.acquire_repository", cls._acquire),
            patch("modules.benchmark_runner._distribution_version", return_value=PROGRAM_VERSION),
        ):
            summary = run_benchmark(
                [cls.input], config, "offline", command_line_arguments=["test"]
            )
        return Path(summary["run_directory"])

    def _ledger(self, run):
        with (run / "normalized_input.csv").open(encoding="utf-8", newline="") as handle:
            return list(csv.DictReader(handle))

    def test_normalized_input_is_emitted_with_the_contract_columns(self):
        run = self.run_path
        path = run / "normalized_input.csv"
        self.assertTrue(path.is_file(), "normalized_input.csv must be a mandatory artifact")
        with path.open(encoding="utf-8", newline="") as handle:
            header = next(csv.reader(handle))
        self.assertEqual(tuple(header), NORMALIZED_INPUT_COLUMNS)

    def test_native_ledger_preserves_every_source_row_and_disposition(self):
        from validation.artifact_io.reader import open_run
        from validation.artifact_io.schema_store import validate_document

        rows = open_run(self.run_path).normalized_input
        self.assertEqual([row["original_row_index"] for row in rows], [0, 1, 2, 3])
        self.assertEqual([row["requested_sha"] for row in rows], [SHA_A, SHA_B, None, SHA_A])
        self.assertFalse(rows[2]["normalized_enabled"])
        self.assertEqual(rows[2]["execution_disposition"], "skipped_disabled")
        self.assertEqual(rows[3]["duplicate_classification"], "identical_duplicate")
        self.assertEqual(rows[3]["duplicate_representative_source_row"], 0)
        for row in rows:
            with self.subTest(index=row["original_row_index"]):
                self.assertEqual(validate_document("normalized_input_row", dict(row), "normalized_input.csv"), [])

    def test_frozen_artifact_is_derivable_from_the_ledger(self):
        run = self.run_path

        with (run / "repositories_frozen.csv").open(encoding="utf-8", newline="") as handle:
            emitted = list(csv.DictReader(handle))
        ledger = self._ledger(run)
        analyzed = {
            row["canonical_url"]: row["analyzed_sha"]
            for row in ledger
            if row["commit_verification_state"] == "verified"
            and row["duplicate_classification"] != "identical_duplicate"
        }
        self.assertEqual(
            {row["url"]: row["commit_sha"] for row in emitted}, analyzed
        )

    def test_validation_and_reproduction_reconcile_the_entire_population(self):
        from modules.cli.reproduce_command import STATE_COMPATIBLE, STATE_INVALID, preflight
        from validation.artifact_io.reader import open_run
        from validation.scripts.validate_outputs import validate_run

        run = shutil.copytree(self.run_path, self.root / "damaged")
        original = self._ledger(run)
        report = validate_run(run)
        self.assertTrue(report["passed"], report["failures"])
        self.assertEqual(preflight(open_run(run))["assurance_state"], STATE_COMPATIBLE)
        for label, change in (
            ("truncated", lambda rows: rows.pop()),
            ("lost disabled row", lambda rows: rows.pop(2)),
            ("repeated index", lambda rows: rows[1].update(original_row_index="0")),
            ("different subject", lambda rows: rows[1].update(subject_key="other")),
            ("new locator", lambda rows: rows[1].update(canonical_url="https://github.com/acme/other")),
            ("missing locator", lambda rows: rows[1].update(canonical_url="")),
            ("different SHA", lambda rows: rows[1].update(analyzed_sha=SHA_A)),
            ("different resolved SHA", lambda rows: rows[1].update(resolved_sha=SHA_A)),
            ("contradictory verification", lambda rows: rows[1].update(commit_verification_state="mismatch")),
            ("failed acquisition", lambda rows: rows[1].update(acquisition_outcome="failed")),
            ("originally disabled", lambda rows: rows[1].update(original_enabled="FALSE")),
            ("disabled with SHA", lambda rows: rows[2].update(analyzed_sha=SHA_A)),
            ("spurious representative", lambda rows: rows[1].update(duplicate_representative_source_row="0")),
            ("wrong metadata", lambda rows: rows[1].update(expected_language="Java")),
            ("wrong duplicate", lambda rows: rows[3].update(duplicate_representative_source_row="1")),
            ("changed disposition", lambda rows: rows[1].update(execution_disposition="not_attempted")),
        ):
            with self.subTest(case=label):
                rows = [dict(row) for row in original]
                change(rows)
                with (run / "normalized_input.csv").open("w", encoding="utf-8", newline="") as stream:
                    writer = csv.DictWriter(stream, fieldnames=NORMALIZED_INPUT_COLUMNS)
                    writer.writeheader()
                    writer.writerows(rows)
                report = validate_run(run)
                self.assertFalse(report["passed"])
                self.assertIn("normalized_input.csv", " ".join(report["failures"]))
                self.assertEqual(preflight(open_run(run))["assurance_state"], STATE_INVALID)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
