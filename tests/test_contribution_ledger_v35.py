"""Phase 8 tests: per-file metric-contribution ledger (plan section 14)."""

import csv
import json
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from modules.acquisition import AcquiredRepository, AcquisitionRecord
from modules.benchmark_runner import run_benchmark
from modules.config import PROGRAM_VERSION, AnalysisConfig
from modules.contribution_ledger import (
    CONTRIBUTION_COLUMNS,
    RECONCILIATION_EXACT,
    RECONCILIATION_NOT_EVALUABLE,
    RECONCILIATION_RESIDUAL,
    join_to_inventory,
    reconcile_repository,
    reconcile_run,
)
from modules.core_metrics import (
    ENTITY_KEYS,
    LOC_KEYS,
    compute_repository_metrics,
    derive_classes_structs,
    derive_lines_of_code,
    derive_methods_functions,
)
from modules.inventory import RepositoryInventory

SHA_A = "a" * 40


class RowContractTests(unittest.TestCase):
    def test_columns_match_the_packaged_schema(self):
        from validation.artifact_io.schema_store import load_schema

        schema = load_schema("contribution_row")
        self.assertEqual(set(CONTRIBUTION_COLUMNS), set(schema["properties"]))

    def test_every_raw_loc_and_entity_component_is_persisted(self):
        for key in (*LOC_KEYS, *ENTITY_KEYS):
            with self.subTest(component=key):
                self.assertIn(key, CONTRIBUTION_COLUMNS)

    def test_derived_values_are_persisted_alongside_raw_components(self):
        for key in ("lines_of_code", "classes_structs", "methods_functions",
                    "source_files_contribution"):
            with self.subTest(derived=key):
                self.assertIn(key, CONTRIBUTION_COLUMNS)


class SingleMetricImplementationTests(unittest.TestCase):
    """The ledger must not contain a second metric calculation."""

    def test_derived_functions_are_the_only_expressions(self):
        components = {
            "code_lines": 7, "classes": 2, "records": 1, "structs": 3,
            "module_functions": 4, "class_methods": 5, "receiver_methods": 6,
        }
        self.assertEqual(derive_lines_of_code(components), 7)
        self.assertEqual(derive_classes_structs(components), 6)
        self.assertEqual(derive_methods_functions(components), 15)


class ContributionCaptureTests(unittest.TestCase):
    def _metrics(self, files):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        for name, content in files.items():
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        inventory = RepositoryInventory(root)
        return compute_repository_metrics(inventory), inventory

    def test_population_matches_the_sorted_included_files(self):
        metrics, inventory = self._metrics({
            "z.py": b"z = 1\n", "a.py": b"a = 1\n", "m.py": b"m = 1\n",
            "notes.md": b"not code\n",
        })
        paths = [row["relative_path"] for row in metrics["file_contributions"]]
        self.assertEqual(paths, sorted(r.relative_path for r in inventory if r.included_in_metrics))
        self.assertEqual(paths, ["a.py", "m.py", "z.py"])

    def test_file_and_aggregate_use_the_same_derived_metrics(self):
        from modules import core_metrics

        # Substitute distinguishable values so copying the arithmetic into
        # either projection would break the test even on this simple file.
        with (
            patch.object(core_metrics, "derive_lines_of_code", return_value=41),
            patch.object(core_metrics, "derive_classes_structs", return_value=11),
            patch.object(core_metrics, "derive_methods_functions", return_value=23),
        ):
            metrics, _ = self._metrics({"a.java": b"public class A {\n    void run() {}\n}\n"})
        row, = metrics["file_contributions"]
        for key in (*LOC_KEYS, *ENTITY_KEYS):
            with self.subTest(component=key):
                self.assertIs(type(row[key]), int)
        for values in (row, metrics["by_language"]["java"], metrics["aggregate"]):
            self.assertEqual(values["lines_of_code"], 41)
            self.assertEqual(values["classes_structs"], 11)
            self.assertEqual(values["methods_functions"], 23)


class ReconciliationTests(unittest.TestCase):
    def _result(self, aggregate, rows):
        return (
            {"repository_url": "https://x/a", "metrics": {"aggregate": aggregate}},
            [{"repository_url": "https://x/a", "contribution_state": "contributed", **row}
             for row in rows],
        )

    def test_exact_reconciliation_when_components_sum(self):
        result, rows = self._result(
            {"source_files": 2, "code_lines": 10, "loc_status": "complete",
             "lines_of_code": 10},
            [
                {"source_files_contribution": 1, "code_lines": 4},
                {"source_files_contribution": 1, "code_lines": 6},
            ],
        )
        found = {item.dimension: item for item in reconcile_repository(result, rows)}
        self.assertEqual(found["code_lines"].outcome, RECONCILIATION_EXACT)
        self.assertEqual(found["source_files"].outcome, RECONCILIATION_EXACT)
        self.assertEqual(found["lines_of_code"].outcome, RECONCILIATION_EXACT)
        # Entity fields are unavailable. Both files still have measured LOC.
        self.assertIsNone(found["lines_of_code"].reason)

    def test_residual_is_reported_when_components_do_not_sum(self):
        result, rows = self._result(
            {"source_files": 2, "code_lines": 99, "loc_status": "complete"},
            [
                {"source_files_contribution": 1, "code_lines": 4},
                {"source_files_contribution": 1, "code_lines": 6},
            ],
        )
        found = {item.dimension: item for item in reconcile_repository(result, rows)}
        self.assertEqual(found["code_lines"].outcome, RECONCILIATION_RESIDUAL)
        self.assertEqual(found["code_lines"].residual, 89)

    def test_null_on_failed_is_not_evaluable_never_zero(self):
        # Plan section 14.4 rule 4. This is the rule most likely to be violated
        # by an implementation that "helpfully" treats null as zero.
        result, rows = self._result(
            {"source_files": 1, "loc_status": "failed", "lines_of_code": None,
             "code_lines": None},
            [{"source_files_contribution": 1, "code_lines": None}],
        )
        found = {item.dimension: item for item in reconcile_repository(result, rows)}
        for dimension in ("code_lines", "lines_of_code"):
            with self.subTest(dimension=dimension):
                self.assertEqual(found[dimension].outcome, RECONCILIATION_NOT_EVALUABLE)
                self.assertIsNone(found[dimension].residual)
                self.assertIn("failed", found[dimension].reason)

    def test_a_partial_repository_reconciles_over_its_recorded_rows(self):
        """A file that recorded nothing contributed nothing to the aggregate.

        `core_metrics` adds a file's components only when the extraction
        produced them, so the aggregate for a partial repository is the sum over
        the files that succeeded. Reconciliation follows the same rule, and the
        rows that recorded nothing are reported alongside rather than hidden.
        """
        result, rows = self._result(
            {"source_files": 2, "code_lines": 4, "loc_status": "partial"},
            [
                {"source_files_contribution": 1, "code_lines": 4},
                {"source_files_contribution": 1, "code_lines": None},
            ],
        )
        found = {item.dimension: item for item in reconcile_repository(result, rows)}
        self.assertEqual(found["code_lines"].outcome, RECONCILIATION_EXACT)
        self.assertEqual(found["code_lines"].contribution_sum, 4)
        self.assertIn("recorded no value", found["code_lines"].reason)

    def test_a_partial_repository_that_does_not_sum_reports_a_residual(self):
        # The aggregate claims 10 but only 4 is accounted for. A null row cannot
        # explain the other 6, so this is a genuine unexplained residual.
        result, rows = self._result(
            {"source_files": 2, "code_lines": 10, "loc_status": "partial"},
            [
                {"source_files_contribution": 1, "code_lines": 4},
                {"source_files_contribution": 1, "code_lines": None},
            ],
        )
        found = {item.dimension: item for item in reconcile_repository(result, rows)}
        self.assertEqual(found["code_lines"].outcome, RECONCILIATION_RESIDUAL)
        self.assertEqual(found["code_lines"].residual, 6)

    def test_unsupported_language_rows_do_not_contribute(self):
        result = {"repository_url": "https://x/a",
                  "metrics": {"aggregate": {"source_files": 1, "code_lines": 4,
                                            "loc_status": "complete"}}}
        rows = [
            {"repository_url": "https://x/a", "contribution_state": "contributed",
             "source_files_contribution": 1, "code_lines": 4},
            {"repository_url": "https://x/a",
             "contribution_state": "no_contribution_unsupported_language",
             "source_files_contribution": 0, "code_lines": None},
        ]
        found = {item.dimension: item for item in reconcile_repository(result, rows)}
        self.assertEqual(found["source_files"].outcome, RECONCILIATION_EXACT)
        self.assertEqual(found["code_lines"].outcome, RECONCILIATION_EXACT)


class InventoryJoinTests(unittest.TestCase):
    def test_every_row_joins_to_exactly_one_inventory_record(self):
        inventories = {"a": {
            "repository_url": "https://x/a",
            "files": [{"relative_path": "a.py", "content_hash": "h1"}],
        }}
        rows = [{"repository_url": "https://x/a", "relative_path": "a.py",
                 "content_sha256": "h1"}]
        self.assertEqual(join_to_inventory(rows, inventories), [])

    def test_an_unjoinable_row_is_reported(self):
        inventories = {"a": {
            "repository_url": "https://x/a",
            "files": [{"relative_path": "a.py", "content_hash": "h1"}],
        }}
        rows = [{"repository_url": "https://x/a", "relative_path": "ghost.py",
                 "content_sha256": "h2"}]
        problems = join_to_inventory(rows, inventories)
        self.assertEqual(len(problems), 1)
        self.assertIn("ghost.py", problems[0])


class EndToEndLedgerTests(unittest.TestCase):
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
        (cls.repo / "helper.py").write_text(
            "def helper():\n    return 2\n", encoding="utf-8"
        )
        (cls.repo / "notes.md").write_text("# not a source file\n", encoding="utf-8")
        cls.input = cls.root / "repositories.csv"
        cls.input.write_text(
            "url,architecture_type,expected_language,commit_sha,enabled,notes\n"
            f"https://github.com/acme/mono,monolith,Python,{SHA_A},true,one\n",
            encoding="utf-8",
        )

        # The assertions below only read this completed run.
        cls.run_path = cls._build_run()

    @classmethod
    @contextmanager
    def _acquire(cls, spec_, config, mode="latest", progress=None):
        del config, mode, progress
        yield AcquiredRepository(
            cls.repo,
            AcquisitionRecord(
                repository_url=spec_.url, repository_owner=spec_.owner,
                repository_name=spec_.repository_name,
                requested_commit_sha=spec_.commit_sha, analyzed_commit_sha=SHA_A,
                resolved_ref="refs/heads/main", default_branch="main",
                acquisition_mode="offline", cache_status="reused",
                remote_checked=False, fetch_timestamp=None,
                checkout_timestamp="2026-08-01T00:00:00Z",
                commit_verification_status="verified", fetch_method="offline_cache",
            ),
        )

    @classmethod
    def _build_run(cls):
        config = AnalysisConfig.from_env(
            output_root=cls.root / "output", cache_root=cls.root / "cache",
            temporary_directory=cls.root / "temp", workers=1,
        )
        with (
            patch("modules.benchmark_runner.acquire_repository", cls._acquire),
            patch("modules.benchmark_runner._distribution_version", return_value=PROGRAM_VERSION),
        ):
            summary = run_benchmark(
                [cls.input], config, "offline", command_line_arguments=["test"]
            )
        return Path(summary["run_directory"])

    def test_ledger_and_container_descriptor_are_emitted(self):
        run = self.run_path
        self.assertTrue((run / "contributions.csv").is_file())
        descriptor = json.loads(
            (run / "contributions" / "container.json").read_text(encoding="utf-8")
        )
        self.assertEqual(descriptor["container_format"], "single_csv")
        from validation.artifact_io.schema_store import schema_version

        self.assertEqual(descriptor["row_contract_version"], schema_version("contribution_row"))
        self.assertIn("selection_evidence", descriptor)

    def test_ledger_header_matches_the_fixed_row_contract(self):
        run = self.run_path
        with (run / "contributions.csv").open(encoding="utf-8", newline="") as handle:
            header = next(csv.reader(handle))
        self.assertEqual(tuple(header), CONTRIBUTION_COLUMNS)

    def test_typed_ledger_reconciles_with_measurements_and_inventory(self):
        from validation.artifact_io.reader import open_run
        from validation.artifact_io.schema_store import validate_document

        view = open_run(self.run_path)
        self.assertTrue(view.has_contribution_ledger)
        rows = list(view.stream_contributions())
        self.assertEqual([row["relative_path"] for row in rows], ["app.py", "helper.py"])
        for row in rows:
            self.assertEqual(validate_document("contribution_row", dict(row), "contributions.csv"), [])
            self.assertEqual(row["lines_of_code"], derive_lines_of_code(row))
            self.assertEqual(row["classes_structs"], derive_classes_structs(row))
            self.assertEqual(row["methods_functions"], derive_methods_functions(row))

        report = reconcile_run(view.repositories, rows)
        self.assertTrue(report["reconciled"], json.dumps(report, indent=2)[:2000])
        self.assertEqual(report["residual_count"], 0)
        self.assertGreater(report["exact_count"], 0)
        self.assertEqual(join_to_inventory(rows, view.inventories, results=view.repositories), [])

    def test_validation_detects_inconsistent_inventory_and_repeated_measurement_errors(self):
        import shutil

        from validation.scripts.validate_outputs import validate_run

        run = shutil.copytree(self.run_path, self.root / "damaged")
        clean = validate_run(run)
        self.assertTrue(clean["passed"], clean["failures"])
        path, = (run / "file_inventory").glob("*.json")
        original = path.read_bytes()
        for field, value in (
            ("inventory_schema_version", "1.6.0"),
            ("relative_path", "absent.py"),
            ("detected_language", "Java"),
            ("content_hash", "0" * 64),
            ("size_bytes", 0),
        ):
            with self.subTest(field=field):
                inventory = json.loads(original)
                target = inventory if field == "inventory_schema_version" else inventory["files"][0]
                target[field] = value
                path.write_text(json.dumps(inventory), encoding="utf-8")
                report = validate_run(run)
                self.assertFalse(report["passed"])
                self.assertIn("inventory", " ".join(report["failures"]))
        path.write_bytes(original)

        # All three projections agree on the wrong file value. The
        # independently checked aggregate must still expose the discrepancy.
        repo, = (run / "repositories").glob("*.json")
        for path in (repo, run / "analysis.json"):
            doc = json.loads(path.read_bytes())
            subject = doc[0] if isinstance(doc, list) else doc
            subject["metrics"]["file_contributions"][0]["lines_of_code"] += 1
            path.write_text(json.dumps(doc), encoding="utf-8")
        path = run / "contributions.csv"
        with path.open(encoding="utf-8", newline="") as stream:
            rows = list(csv.DictReader(stream))
        rows[0]["lines_of_code"] = str(int(rows[0]["lines_of_code"]) + 1)
        with path.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=CONTRIBUTION_COLUMNS)
            writer.writeheader()
            writer.writerows(rows)
        report = validate_run(run)
        self.assertFalse(report["passed"])
        self.assertIn("sum of file contributions", " ".join(report["failures"]))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
