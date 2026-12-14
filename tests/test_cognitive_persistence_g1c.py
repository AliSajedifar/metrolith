"""G1-C: Artifact Schema 1.10.0 persistence for ArchLens Cognitive Complexity.

Two integrity questions were settled before the rest of the gate was written,
and both are pinned here so neither can regress silently:

**Where the repository complexity summary lives.** Artifact 1.9's schema declares
it at the document's top level; the producer has always written it under
`metrics.complexity`, and `complexity_view` reads that path first. No fixture
anywhere carries a top-level block. That is a **pre-existing C3 schema/producer
location mismatch**, not a G1-C regression -- a preserved native 1.9 run behaves
identically -- and 1.10 corrects it by declaring the block where it is written.

**Whether cognitive needs its own per-file status.** It does not, and that is
proved rather than asserted: cognitive complexity is computed on the same call
path, from the same body node, in the same traversal as the structural metrics,
so no state exists in which structural is `complete` and cognitive is
unavailable.
"""

from __future__ import annotations

import ast
import csv
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent
SCHEMAS = REPOSITORY_ROOT / "validation/resources/schemas"

#: A native 1.10 run and a preserved native 1.9 run, both produced by the real
#: pipeline. Skipped as a capability statement when the reference tree is absent.
NATIVE_1_10 = Path(os.environ.get("ARCHLENS_DIFFVAL_REFS", ".metrolith-reference")) / 'g1c/go-shop'
NATIVE_1_9 = Path(os.environ.get("ARCHLENS_DIFFVAL_REFS", ".metrolith-reference")) / 'l2c4/layer2-go-shop'


def latest(root: Path) -> Path:
    pointer = json.loads((root / "latest_run.json").read_text(encoding="utf-8"))
    return root / pointer["run_directory"]


def repository_documents(run: Path) -> list[dict]:
    return [
        json.loads(path.read_text(encoding="utf-8"))
        for path in sorted((run / "repositories").glob("*.json"))
    ]


class SchemaLocationTests(unittest.TestCase):
    """The schema must describe the block where the producer writes it."""

    def _load(self, name: str) -> dict:
        return json.loads((SCHEMAS / name).read_text(encoding="utf-8"))

    def test_1_10_declares_the_complexity_block_under_metrics(self):
        document = self._load("repository_document-1.10.schema.json")
        metrics = document["properties"]["metrics"]
        self.assertIn("complexity", metrics.get("properties", {}))
        self.assertNotIn(
            "complexity", document["properties"],
            "1.9 declared the block at the top level, where nothing writes it; "
            "1.10 must not inherit that location",
        )

    def test_the_1_10_block_carries_the_cognitive_state(self):
        document = self._load("repository_document-1.10.schema.json")
        block = document["properties"]["metrics"]["properties"]["complexity"]
        self.assertIn("cognitive_measurement_state", block["properties"])

    def test_1_9_keeps_its_own_declaration_untouched(self):
        """Frozen bytes stay frozen, wrong location and all."""
        document = self._load("repository_document-1.9.schema.json")
        self.assertIn("complexity", document["properties"])
        self.assertNotIn(
            "cognitive_measurement_state",
            document["properties"]["complexity"]["properties"],
        )

    def test_the_consumer_prefers_the_producer_location(self):
        from modules import complexity_view

        nested = {"metrics": {"complexity": {"status": "complete"}}}
        self.assertEqual(
            complexity_view.repository_block(nested), {"status": "complete"}
        )


class PersistedBytesTests(unittest.TestCase):
    """Check each genuine archive even if the other one is unavailable."""

    def _check_archive(self, root: Path, version: str, *, cognitive: bool):
        from validation.artifact_io.reader import open_run

        if not (root / "latest_run.json").is_file():
            self.skipTest(f"preserved {version} run not provisioned")
        run = latest(root)
        view = open_run(run)
        self.assertEqual(view.declared_artifact_schema, version)
        self.assertFalse(view.structural_errors)
        documents = repository_documents(run)
        self.assertTrue(documents)
        for document in documents:
            self.assertNotIn("complexity", document)
            block = document["metrics"]["complexity"]
            self.assertIsInstance(block, dict)
            for record in (view.status, block):
                if cognitive:
                    self.assertEqual(record["cognitive_measurement_state"], "measured")
                else:
                    self.assertNotIn("cognitive_measurement_state", record)
        if not cognitive:
            with (run / "callables.csv").open(encoding="utf-8", newline="") as stream:
                self.assertNotIn("cognitive_complexity", next(csv.reader(stream)))
        self.assertTrue(view.has_callable_artifact)
        count = 0
        for row in view.stream_callables():
            self.assertEqual("cognitive_complexity" in row, cognitive)
            count += 1
        self.assertGreater(count, 0)

    def test_the_1_9_run_has_no_cognitive_column_at_all(self):
        self._check_archive(NATIVE_1_9, "1.9.0", cognitive=False)

    def test_the_terminal_status_declares_the_run_level_state(self):
        self._check_archive(NATIVE_1_10, "1.10.0", cognitive=True)


class FileStatusSufficiencyTests(unittest.TestCase):
    """The two measurements succeed or fail together in each visitor."""

    def test_selective_metric_failure_cannot_produce_a_complete_record(self):
        from unittest.mock import patch

        from modules.callable_analysis import analyze_callables
        from modules.core_metrics import ParserRegistry

        parsers = ParserRegistry()
        for language, extension, visitor, source in (
            ("Go", ".go", "go", "package app\nfunc f(x int) int { if x > 0 { return x }; return 0 }"),
            ("Java", ".java", "java", "class App { int f(int x) { if (x > 0) return x; return 0; } }"),
            ("JavaScript", ".js", "js_ts", "function f(x) { if (x > 0) return x; return 0; }"),
            ("TypeScript", ".ts", "js_ts", "function f(x: number) { if (x > 0) return x; return 0; }"),
            ("Python", ".py", "python", "def f(x):\n    if x > 0: return x\n    return 0\n"),
        ):
            with self.subTest(language=language):
                raw = source.encode()
                arguments = {}
                if language == "Python":
                    root = ast.parse(source)
                    arguments = {"raw_text": source, "masked_text": source}
                else:
                    root = parsers.get(language, extension).parse(raw).root_node
                args = language, root, raw, "app" + extension
                result = analyze_callables(*args, **arguments)
                self.assertEqual(len(result.records), 1)
                self.assertEqual(result.records[0].structural_complexity_status, "complete")
                self.assertEqual(result.records[0].cognitive_complexity, 1)
                target = f"modules.callable_analysis.{visitor}.measure_cognitive"
                if language == "Python":
                    target += "_python"
                with patch(target, side_effect=RuntimeError("measurement failed")):
                    with self.assertRaisesRegex(RuntimeError, "measurement failed"):
                        analyze_callables(*args, **arguments)


class CognitiveCompletenessMutationTests(unittest.TestCase):
    """Exercise native persisted bytes without an external reference archive."""

    @classmethod
    def setUpClass(cls):
        from modules.benchmark_runner import run_benchmark
        from modules.config import AnalysisConfig
        from modules.repository_input import RepositorySpec

        root = Path(cls.enterClassContext(tempfile.TemporaryDirectory()))

        def analyze(name: str, code: str) -> Path:
            source = root / name
            source.mkdir()
            (source / "app.py").write_text(code, encoding="utf-8")
            summary = run_benchmark(
                config=AnalysisConfig.from_env(workspace=root / (name + "_workspace"), workers=1),
                repository_specs=[RepositorySpec(
                    url="", architecture_type="unknown", local_path=str(source), subject_key=name,
                )],
                acquisition_mode="offline",
            )
            return Path(summary["run_directory"])

        cls.source = analyze(
            "measured",
            "def straight(x):\n    return x\n\ndef choose(x):\n    if x: return 1\n    return 0\n",
        )
        cls.empty = analyze("empty", "VALUE = 1\n")

    def _copy(self, source: Path | None = None) -> Path:
        target = Path(self.enterContext(tempfile.TemporaryDirectory())) / "run"
        shutil.copytree(source or self.source, target)
        return target

    def _problems(self, run_dir: Path) -> list[str]:
        from modules.run_artifacts import RunArtifacts

        artifacts = RunArtifacts.__new__(RunArtifacts)
        artifacts.run_dir = run_dir
        return artifacts._complexity_completeness_problems(run_dir / "run_status.json")

    def _rewrite_rows(self, run_dir: Path, mutate) -> None:
        path = run_dir / "callables.csv"
        with open(path, encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            fieldnames = list(reader.fieldnames or [])
            rows = [dict(row) for row in reader]
        fieldnames, rows = mutate(fieldnames, rows)
        with open(path, "w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(rows)

    def test_the_persisted_rows_carry_measured_zeros_not_nulls(self):
        """0 is an ordinary cognitive value; a null would mean unavailable."""
        run = self.source
        self.assertEqual(self._problems(run), [])
        with open(run / "callables.csv", encoding="utf-8", newline="") as handle:
            rows = list(csv.DictReader(handle))
        self.assertTrue(rows)
        self.assertIn("cognitive_complexity", rows[0])
        values = [row["cognitive_complexity"] for row in rows]
        self.assertEqual([value for value in values if value == ""], [])
        self.assertIn("0", values, "the corpus must exercise a measured zero")
        self.assertTrue(any(value not in ("0", "") for value in values))

    def test_the_cognitive_column_removed_entirely(self):
        run_dir = self._copy()

        def drop(fieldnames, rows):
            fieldnames = [name for name in fieldnames if name != "cognitive_complexity"]
            for row in rows:
                row.pop("cognitive_complexity", None)
            return fieldnames, rows

        self._rewrite_rows(run_dir, drop)
        problems = self._problems(run_dir)
        self.assertTrue(problems)
        self.assertIn("cognitive_complexity", " ".join(problems))

    def test_an_unavailable_measurement_written_as_zero(self):
        """The sharpest trap: 0 is a legitimate value, so this must be caught."""
        run_dir = self._copy()

        def corrupt(fieldnames, rows):
            rows[0]["structural_complexity_status"] = "failed"
            rows[0]["cognitive_complexity"] = "0"
            return fieldnames, rows

        self._rewrite_rows(run_dir, corrupt)
        problems = self._problems(run_dir)
        self.assertTrue(problems)
        joined = " ".join(problems)
        self.assertIn("under a failed status", joined)
        self.assertIn("never 0", joined)

    def test_a_measured_callable_with_no_value(self):
        run_dir = self._copy()

        def blank(fieldnames, rows):
            rows[0]["cognitive_complexity"] = ""
            return fieldnames, rows

        self._rewrite_rows(run_dir, blank)
        problems = self._problems(run_dir)
        self.assertTrue(problems)
        self.assertIn("0 is a measured value", " ".join(problems))

    def test_invalid_cognitive_values_are_not_measurements(self):
        run_dir = self._copy()

        def negative(fieldnames, rows):
            rows[0]["cognitive_complexity"] = "-1"
            return fieldnames, rows

        self._rewrite_rows(run_dir, negative)
        self.assertIn("cognitive_complexity", " ".join(self._problems(run_dir)))

    def test_a_verified_zero_is_still_distinguished_from_a_missing_artifact(self):
        run_dir = self._copy(self.empty)
        status = json.loads((run_dir / "run_status.json").read_bytes())
        self.assertEqual(status["cognitive_measurement_state"], "measured")
        with (run_dir / "callables.csv").open(encoding="utf-8", newline="") as stream:
            self.assertEqual(list(csv.DictReader(stream)), [])
        self.assertEqual(self._problems(run_dir), [])
        (run_dir / "callables.csv").unlink()
        shutil.rmtree(run_dir / "callables")
        self.assertIn("no callable artifact", " ".join(self._problems(run_dir)))


class ProjectionInvarianceTests(unittest.TestCase):
    def test_absent_null_and_zero_project_differently(self):
        """Three states, three canonical serializations.

        Exercised through the projection's own allowlist selector, which is
        where absence is either preserved or lost.
        """
        from validation.scripts import semantic_projection as projection

        fields = ("callable_row_id", "cognitive_complexity")
        absent = projection._select({"callable_row_id": "x"}, fields)
        null = projection._select(
            {"callable_row_id": "x", "cognitive_complexity": None}, fields
        )
        zero = projection._select(
            {"callable_row_id": "x", "cognitive_complexity": 0}, fields
        )
        self.assertNotIn("cognitive_complexity", absent)
        self.assertIn("cognitive_complexity", null)
        self.assertIsNone(null["cognitive_complexity"])
        self.assertEqual(zero["cognitive_complexity"], 0)
        serialized = {
            projection._serialize(item) for item in (absent, null, zero)
        }
        self.assertEqual(len(serialized), 3)

    def test_a_preserved_1_9_run_still_projects(self):
        """2.3.0 must not refuse or alter a pre-1.10 run."""
        if not (NATIVE_1_9 / "latest_run.json").is_file():
            self.skipTest("preserved 1.9 run not provisioned")
        from validation.scripts.semantic_projection import (
            hash_measurement_projection, measurement_semantic_hash, semantic_projection,
        )

        run = latest(NATIVE_1_9)
        projected = semantic_projection(run)
        self.assertEqual(hash_measurement_projection(projected), measurement_semantic_hash(run))
        for repo in projected["semantic"]["repositories"]:
            record = repo["measurement"]
            self.assertNotIn("cognitive_measurement_state", record["complexity"])
            for row in record["callable_records"]:
                self.assertNotIn("cognitive_complexity", row)


class VersionTests(unittest.TestCase):
    def test_complexity_contract_has_one_writable_authority(self):
        declarations: list[str] = []
        for path in sorted((REPOSITORY_ROOT / "modules").rglob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                targets = []
                if isinstance(node, (ast.Assign, ast.AnnAssign)):
                    targets = (
                        node.targets if isinstance(node, ast.Assign) else [node.target]
                    )
                if any(
                    isinstance(target, ast.Name)
                    and target.id == "COMPLEXITY_CONTRACT_VERSION"
                    for target in targets
                ):
                    declarations.append(
                        path.relative_to(REPOSITORY_ROOT).as_posix()
                    )
        self.assertEqual(declarations, ["modules/config.py"])

        from modules import callable_ledger, core_metrics
        from modules.callable_analysis import model
        from modules.config import COMPLEXITY_CONTRACT_VERSION

        self.assertEqual(COMPLEXITY_CONTRACT_VERSION, "2.0.0")
        self.assertIs(
            model.COMPLEXITY_CONTRACT_VERSION,
            COMPLEXITY_CONTRACT_VERSION,
        )
        self.assertIs(
            callable_ledger.COMPLEXITY_CONTRACT_VERSION,
            COMPLEXITY_CONTRACT_VERSION,
        )
        self.assertIs(
            core_metrics.COMPLEXITY_CONTRACT_VERSION,
            COMPLEXITY_CONTRACT_VERSION,
        )

    def test_1_9_remains_readable_through_an_adapter(self):
        from validation.artifact_io.compatibility import SUPPORTED_ARTIFACT_SCHEMAS

        self.assertEqual(SUPPORTED_ARTIFACT_SCHEMAS[(1, 9)]["support"], "adapter")
        # 1.10 became an adapter generation when Artifact 1.11 took the native
        # slot. It stays fully readable: the cognitive artifacts this campaign
        # persisted are unaffected by an admission-only version bump.
        self.assertEqual(SUPPORTED_ARTIFACT_SCHEMAS[(1, 10)]["support"], "adapter")
        self.assertEqual(SUPPORTED_ARTIFACT_SCHEMAS[(1, 11)]["support"], "adapter")
        self.assertEqual(SUPPORTED_ARTIFACT_SCHEMAS[(1, 12)]["support"], "adapter")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
