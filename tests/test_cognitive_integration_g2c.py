"""G2-C — ArchLens Cognitive Complexity product integration.

Two things are pinned here that nothing else pins:

**The three-way distinction survives every surface.** `absent` (no cognitive
measurement was ever attempted), `unavailable` (attempted, nothing usable) and
a **measured zero** are three different facts. Cognitive complexity makes this
sharper than the structural metric did: 0 is the commonest measured value, so a
renderer that prints `0` for an unavailable measurement is not making a cosmetic
mistake — it is inventing the most plausible-looking wrong answer there is.

**Cognitive comparability never blocks anything.** An older, failed or
differently-contracted cognitive measurement degrades cognitive deltas and
touches neither the four benchmark metrics nor the Complexity Contract 1.0.0
deltas. The compatibility matrix below is the whole point of the phase.
"""

from __future__ import annotations

import unittest

from modules import complexity_view


def _repository(
    *, contract: str | None = "2.0.0", status: str = "complete",
    cognitive: str | None = "measured", block: bool = True,
) -> dict:
    """One repository result, at a chosen artifact generation."""
    if not block:
        return {"repository_url": "https://x/none", "metrics": {}}
    inner: dict = {"status": status, "complexity_contract_version": contract}
    if cognitive is not None:
        inner["cognitive_measurement_state"] = cognitive
    return {"repository_url": "https://x/one", "metrics": {"complexity": inner}}


def _rows(*values, language: str = "Go") -> list[dict]:
    return [
        {"cognitive_complexity": value, "detected_language": language,
         "relative_path": "a.go", "qualified_name": f"f{index}"}
        for index, value in enumerate(values)
    ]


class AggregateDefinitionTests(unittest.TestCase):
    """The smallest justified set, and nothing beyond it."""

    def test_exactly_five_aggregates(self):
        self.assertEqual(
            complexity_view.COGNITIVE_AGGREGATE_FIELDS,
            (
                "cognitive_callable_count",
                "cognitive_complexity_total",
                "cognitive_complexity_mean",
                "cognitive_complexity_median",
                "cognitive_complexity_max",
            ),
        )

    def test_no_field_is_a_percentile_threshold_hotspot_or_composite(self):
        """Scanned on the FIELD NAMES and labels, not the prose.

        The definitions legitimately contain words like "score" inside
        negations -- "it is NOT a repository-wide comprehension score" -- and a
        scan that cannot tell a denial from a claim would force the prose to
        get vaguer to satisfy the test.
        """
        published = " ".join(
            f"{field} {label}"
            for field, label, _definition
            in complexity_view.COGNITIVE_AGGREGATE_DEFINITIONS
        ).lower()
        for word in (
            "percentile", "p90", "p95", "threshold", "hotspot", "score",
            "rating", "grade", "critical", "severity", "composite", "index",
            "ratio",
        ):
            with self.subTest(word):
                self.assertNotIn(word, published)

    def test_every_aggregate_ships_its_definition(self):
        for field, label, definition in complexity_view.COGNITIVE_AGGREGATE_DEFINITIONS:
            with self.subTest(field):
                self.assertTrue(label.strip())
                self.assertTrue(len(definition.strip()) > 30, definition)

    def test_the_median_is_the_lower_median_and_says_so(self):
        aggregate = complexity_view.cognitive_aggregate(_rows(1, 2, 3, 4))
        self.assertEqual(aggregate["cognitive_complexity_median"], 2)
        definition = dict(
            (field, note)
            for field, _label, note in complexity_view.COGNITIVE_AGGREGATE_DEFINITIONS
        )["cognitive_complexity_median"]
        self.assertIn("LOWER", definition)

    def test_the_count_excludes_unavailable_rows(self):
        """`cognitive_callable_count` counts MEASUREMENTS, not rows."""
        aggregate = complexity_view.cognitive_aggregate(_rows(0, 3, None, 5))
        self.assertEqual(aggregate["cognitive_callable_count"], 3)
        self.assertEqual(aggregate["cognitive_complexity_total"], 8)


class AbsentUnavailableZeroTests(unittest.TestCase):
    """The distinction the whole phase is built around."""

    def test_a_measured_zero_is_a_number(self):
        aggregate = complexity_view.cognitive_aggregate(_rows(0, 0, 0))
        self.assertEqual(aggregate["cognitive_complexity_total"], 0)
        self.assertEqual(aggregate["cognitive_complexity_max"], 0)
        self.assertEqual(aggregate["cognitive_callable_count"], 3)
        presented = complexity_view.cognitive_presentation(
            _repository(), _rows(0, 0, 0)
        )
        rendered = {row["field"]: row["rendered"] for row in presented["aggregate"]}
        self.assertEqual(rendered["cognitive_complexity_total"], "0")
        self.assertEqual(rendered["cognitive_complexity_max"], "0")

    def test_an_empty_population_is_unavailable_never_zero(self):
        aggregate = complexity_view.cognitive_aggregate([])
        self.assertEqual(set(aggregate.values()), {None})
        presented = complexity_view.cognitive_presentation(_repository(), [])
        for row in presented["aggregate"]:
            with self.subTest(row["field"]):
                self.assertEqual(row["rendered"], complexity_view.UNAVAILABLE)

    def test_the_three_absences_are_three_states(self):
        cases = {
            "pre-1.9 (no complexity block)": (
                _repository(block=False), complexity_view.COGNITIVE_ABSENT
            ),
            "1.9 (complexity, no cognitive)": (
                _repository(contract="1.0.0", cognitive=None),
                complexity_view.COGNITIVE_ABSENT,
            ),
            "1.10 failed": (
                _repository(status="failed", cognitive="failed"),
                complexity_view.COGNITIVE_FAILED,
            ),
            "1.10 measured": (_repository(), complexity_view.COGNITIVE_MEASURED),
        }
        for label, (result, expected) in cases.items():
            with self.subTest(label):
                self.assertEqual(complexity_view.cognitive_state_of(result), expected)

    def test_a_failed_measurement_never_renders_as_zero(self):
        presented = complexity_view.cognitive_presentation(
            _repository(status="failed", cognitive="failed"), _rows(0, 1, 2)
        )
        self.assertFalse(presented["evaluable"])
        for row in presented["aggregate"]:
            with self.subTest(row["field"]):
                self.assertEqual(row["rendered"], complexity_view.UNAVAILABLE)
                self.assertNotEqual(row["rendered"], "0")

    def test_every_state_carries_a_meaning(self):
        for state in complexity_view.COGNITIVE_STATE_MEANINGS:
            self.assertTrue(complexity_view.COGNITIVE_STATE_MEANINGS[state].strip())


class NamingDisciplineTests(unittest.TestCase):
    """G0's finding, enforced across every rendered string in the seam."""

    FORBIDDEN = ("sonar-compatible", "sonar compatible", "sonarqube", "sonarjs")

    def test_the_metric_name(self):
        self.assertEqual(
            complexity_view.COGNITIVE_METRIC_NAME, "Metrolith Cognitive Complexity"
        )

    def test_no_seam_string_claims_sonar_compatibility(self):
        blob = " ".join([
            complexity_view.COGNITIVE_METRIC_NAME,
            complexity_view.COGNITIVE_NAMING_STATEMENT,
            complexity_view.COGNITIVE_ZERO_STATEMENT,
            complexity_view.COGNITIVE_COVERAGE_LIMITATION,
            *complexity_view.COGNITIVE_STATE_MEANINGS.values(),
            *(note for _f, _l, note in complexity_view.COGNITIVE_AGGREGATE_DEFINITIONS),
        ]).lower()
        for word in self.FORBIDDEN:
            with self.subTest(word):
                self.assertNotIn(word, blob)

    def test_the_naming_statement_denies_compatibility_explicitly(self):
        statement = complexity_view.COGNITIVE_NAMING_STATEMENT
        self.assertIn("NOT Sonar Cognitive Complexity", statement)
        self.assertIn("no compatibility", statement.lower())


class ProvenanceTests(unittest.TestCase):
    def test_provenance_carries_the_five_required_facts(self):
        record = complexity_view.cognitive_provenance(
            {"complexity_contract_version": "2.0.0"},
            {**_repository(), "analysis_scope_hash": "abc",
             "source_mode": "worktree", "acquisition": {"analyzed_commit_sha": "def"}},
        )
        self.assertEqual(record["metric_name"], "Metrolith Cognitive Complexity")
        self.assertEqual(record["complexity_contract_version"], "2.0.0")
        self.assertEqual(record["measurement_state"], "measured")
        self.assertEqual(record["analyzed_scope"]["analysis_scope_hash"], "abc")
        self.assertEqual(record["analyzed_scope"]["analyzed_commit_sha"], "def")
        self.assertEqual(
            set(record["aggregate_definitions"]),
            set(complexity_view.COGNITIVE_AGGREGATE_FIELDS),
        )
        self.assertTrue(record["zero_statement"])
        self.assertTrue(record["naming"])


class DiffCompatibilityMatrixTests(unittest.TestCase):
    """Task 4's matrix, on the verdict function rather than on whole runs.

    Whole-run diffs are exercised by `test_complexity_integration_c5` and by the
    acceptance suite; what is pinned here is that each combination produces the
    right verdict and that the verdict never blocks.
    """

    class _Side:
        def __init__(self, label, repository, version="2.0.0"):
            self.spec = type("S", (), {"label": label})()
            self.repository = repository
            self.view = type("V", (), {"manifest": {"complexity_contract_version": version}})()
            self.subject_key = "k"

    def _verdict(self, left, right):
        from modules.revision_diff import assess_cognitive_comparability

        return assess_cognitive_comparability(left, right)

    def test_1_10_versus_1_10_is_evaluable(self):
        verdict = self._verdict(
            self._Side("from", _repository()), self._Side("to", _repository())
        )
        self.assertTrue(verdict["evaluable"])
        self.assertIsNone(verdict["not_evaluable_reason"])
        self.assertFalse(verdict["blocks_diff"])

    def test_1_10_versus_1_9_is_absent_not_zero(self):
        verdict = self._verdict(
            self._Side("from", _repository(contract="1.0.0", cognitive=None), "1.0.0"),
            self._Side("to", _repository()),
        )
        self.assertFalse(verdict["evaluable"])
        self.assertIn("absent", verdict["not_evaluable_reason"])
        self.assertIn("not the same as a measured zero", verdict["not_evaluable_reason"])
        self.assertFalse(verdict["blocks_diff"])

    def test_failed_or_unavailable_is_never_read_as_zero(self):
        verdict = self._verdict(
            self._Side("from", _repository(status="failed", cognitive="failed")),
            self._Side("to", _repository()),
        )
        self.assertFalse(verdict["evaluable"])
        self.assertIn("never read as zero", verdict["not_evaluable_reason"])
        self.assertFalse(verdict["blocks_diff"])

    def test_different_complexity_contracts_are_not_comparable(self):
        verdict = self._verdict(
            self._Side("from", _repository(contract="2.0.0")),
            self._Side("to", _repository(contract="3.0.0")),
        )
        self.assertFalse(verdict["evaluable"])
        self.assertIn("different Complexity Contracts", verdict["not_evaluable_reason"])
        self.assertFalse(verdict["blocks_diff"])

    def test_the_verdict_never_blocks_in_any_combination(self):
        combinations = (
            (_repository(), _repository()),
            (_repository(contract="1.0.0", cognitive=None), _repository()),
            (_repository(status="failed", cognitive="failed"), _repository()),
            (_repository(block=False), _repository()),
            (_repository(contract="2.0.0"), _repository(contract="9.9.9")),
        )
        for index, (left, right) in enumerate(combinations):
            with self.subTest(index):
                verdict = self._verdict(
                    self._Side("from", left), self._Side("to", right)
                )
                self.assertFalse(verdict["blocks_diff"])
                self.assertIn("never blocks", verdict["note"])


class DiffIsolationTests(unittest.TestCase):
    """Cognitive must not be reachable from the benchmark or structural paths."""

    def test_benchmark_and_structural_dimensions_exclude_cognitive_values(self):
        from modules import revision_diff

        for dimension in (*revision_diff.AGGREGATE_DIMENSIONS,
                          *revision_diff.COMPLEXITY_AGGREGATE_DIMENSIONS):
            self.assertNotIn("cognitive", dimension)

    def test_direct_diff_aggregates_by_path_even_when_row_ids_move(self):
        from pathlib import Path
        from types import SimpleNamespace
        from unittest.mock import Mock

        from modules import revision_diff

        def side(label, paths):
            records = [
                dict(row, subject_key="chosen", relative_path=path, callable_row_id=str(index))
                for index, (row, path) in enumerate(zip(_rows(1, 4), paths, strict=True))
            ]
            records.append(dict(records[0], subject_key="other", cognitive_complexity=99))
            view = SimpleNamespace(
                has_callable_artifact=True, stream_callables=Mock(return_value=iter(records)),
            )
            return revision_diff.ResolvedSide(
                revision_diff.SideSpec(label, "existing_run"), Path("."), view, {}, "chosen"
            )

        left = side("from", ["a.go", "b.go"])
        right = side("to", ["b.go", "a.go"])
        verdict = {"evaluable": True}
        self.assertEqual(revision_diff.build_cognitive_aggregate_deltas(left, right, verdict), [])
        self.assertEqual(revision_diff.build_cognitive_language_deltas(left, right, verdict), [])
        files = revision_diff.build_cognitive_file_deltas(left, right, verdict)
        totals = {
            row["relative_path"]: row["delta"] for row in files["deltas"]
            if row["dimension"] == "cognitive_complexity_total"
        }
        self.assertEqual(totals, {"a.go": 3, "b.go": -3})
        left.view.stream_callables.assert_called_once_with()
        right.view.stream_callables.assert_called_once_with()

        # A present, measured ledger with zero rows remains evaluable.
        empty = side("from", ["a.go", "b.go"])
        empty.view.stream_callables.return_value = iter(())
        self.assertEqual(revision_diff.build_cognitive_language_deltas(empty, empty, verdict), [])
        self.assertTrue(revision_diff.build_cognitive_file_deltas(empty, empty, verdict)["evaluable"])
        absent = side("to", ["a.go", "b.go"])
        absent.view.has_callable_artifact = False
        self.assertFalse(revision_diff.build_cognitive_file_deltas(empty, absent, verdict)["evaluable"])
        absent.view.stream_callables.assert_not_called()


class ExplainAndReportSurfaceTests(unittest.TestCase):
    def test_explanation_keeps_the_cognitive_fields_on_each_entry(self):
        from validation.artifact_io.schema_store import load_schema

        entry = load_schema("explain_output")["properties"]["groups"]["items"]["properties"]["entries"]["items"]
        self.assertTrue({"cognitive_state", "cognitive_metric_name"} <= set(entry["required"]))

    def test_revision_diff_version_moved_for_the_new_fields(self):
        from modules.revision_diff import REVISION_DIFF_FORMAT_VERSION

        self.assertEqual(REVISION_DIFF_FORMAT_VERSION, "1.2.0")

    def test_the_diagnostic_declares_the_cognitive_fields(self):
        from modules.diagnostics import RepositoryDiagnostic

        annotations = RepositoryDiagnostic.__annotations__
        self.assertIn("cognitive_state", annotations)
        self.assertIn("cognitive_metric_name", annotations)
        defaults = {
            field.name: field.default
            for field in RepositoryDiagnostic.__dataclass_fields__.values()
        }
        # Absent by default: every pre-1.10 run, and never a measured zero.
        self.assertEqual(defaults["cognitive_state"], "absent")

    def test_cognitive_is_a_separate_evaluable_dimension_from_complexity(self):
        from modules.diagnostics import project_repository

        for state in ("absent", "failed", "measured"):
            with self.subTest(state=state):
                block = {"status": "complete"}
                if state != "absent":
                    block["cognitive_measurement_state"] = state
                diagnostic = project_repository(
                    {"subject_key": "test", "metrics": {"complexity": block}},
                    has_inventory=True, has_contribution_ledger=True,
                )
                self.assertEqual(diagnostic.cognitive_state, state)
                self.assertTrue(diagnostic.evaluable_dimensions["complexity"])
                self.assertEqual(diagnostic.evaluable_dimensions["cognitive_complexity"], state == "measured")

    def test_cognitive_ranking_excludes_missing_values_and_retains_stable_ties(self):
        field = "cognitive_complexity"
        self.assertIn(field, dict(complexity_view.RANKING_FIELDS))
        rows = [
            {field: value, "relative_path": path, "id": index}
            for index, (value, path) in enumerate((
                (None, "a"), (4, "b"), (3, "a"), (4, "a"), (4, "b"), (0, "0"),
            ))
        ]
        for limit in (0, 1, 2, 4, 10):
            with self.subTest(limit=limit):
                ranked = complexity_view.rank_callables(iter(rows), field, limit=limit)
                self.assertEqual([r["id"] for r in ranked], [3, 1, 4, 2, 5][:limit])




if __name__ == "__main__":
    unittest.main()
