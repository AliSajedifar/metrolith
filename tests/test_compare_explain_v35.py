"""Phase 9 tests: ``compare --explain`` (plan section 15)."""

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from modules.cli.compare_command import (
    EXIT_DIFFERENT,
    EXIT_EQUAL,
    EXIT_INCOMPARABLE,
    EXIT_INVALID_ARTIFACTS,
    EXIT_USAGE,
    NOT_EVALUABLE,
    REPOSITORY_ABSENT_ONE_SIDE,
    build_comparison,
    render_text,
)
from modules.cli.performance_command import build_profile
from modules.subject import subject_key_of
from validation.artifact_io.reader import open_run

from tests.historical_fixtures import run_for

REPOSITORY = Path(__file__).resolve().parent.parent


class RequiresRuns(unittest.TestCase):
    def setUp(self):
        # Compact tracked run with a numeric repository and a real ledger.
        self.source = run_for("1.5.0")
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)

    def copy(self, name):
        target = self.root / name
        shutil.copytree(self.source, target)
        return target

    def edit_analysis(self, run, mutate):
        path = run / "analysis.json"
        payload = json.loads(path.read_text(encoding="utf-8"))
        mutate(payload)
        path.write_text(json.dumps(payload), encoding="utf-8")

class DefaultBehaviourTests(unittest.TestCase):
    """Exercise the N-run CLI independently of the two-run explanation."""

    def test_default_compare_accepts_multiple_candidates(self):
        run = str(run_for("1.5.0"))
        result = subprocess.run(
            [sys.executable, "pipeline.py", "compare", run, run, run],
            cwd=str(REPOSITORY), capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, EXIT_EQUAL, result.stderr)
        payload = json.loads(result.stdout)
        self.assertTrue(payload["all_semantically_equal"])
        self.assertEqual(len(payload["comparisons"]), 2)

    def test_default_compare_rejects_missing_run_and_explain_only_filter(self):
        for args in (["only-one"], ["a", "b", "--repo", "sample"]):
            with self.subTest(args=args):
                result = subprocess.run(
                    [sys.executable, "pipeline.py", "compare", *args],
                    cwd=str(REPOSITORY), capture_output=True, text=True,
                )
                self.assertEqual(result.returncode, EXIT_USAGE)


class ExplainExitCodeTests(RequiresRuns):
    def _run_cli(self, *arguments):
        return subprocess.run(
            [sys.executable, "pipeline.py", "compare", *arguments, "--explain"],
            cwd=str(REPOSITORY), capture_output=True, text=True,
        )

    def test_identical_runs_exit_zero(self):
        a, b = self.copy("a"), self.copy("b")
        self.assertEqual(self._run_cli(str(a), str(b)).returncode, EXIT_EQUAL)

    def test_differing_runs_exit_one(self):
        a, b = self.copy("a"), self.copy("b")
        self.edit_analysis(
            b, lambda payload: payload[0]["metrics"]["aggregate"].update(
                {"lines_of_code": 999999}
            )
        )
        self.assertEqual(self._run_cli(str(a), str(b)).returncode, EXIT_DIFFERENT)

    def test_three_runs_is_a_usage_error_in_explain_mode(self):
        result = self._run_cli(*([str(self.source)] * 3))
        self.assertEqual(result.returncode, EXIT_USAGE)
        self.assertIn("exactly two", result.stdout + result.stderr)

    def test_invalid_artifacts_exit_three(self):
        a, b = self.copy("a"), self.copy("b")
        (b / "run_manifest.json").write_text("{ not json", encoding="utf-8")
        self.assertEqual(self._run_cli(str(a), str(b)).returncode, EXIT_INVALID_ARTIFACTS)

    def test_metric_contract_mismatch_exits_four(self):
        a, b = self.copy("a"), self.copy("b")
        path = b / "run_manifest.json"
        payload = json.loads(path.read_text(encoding="utf-8"))
        payload["metric_contract_version"] = "9.9.9"
        path.write_text(json.dumps(payload), encoding="utf-8")
        self.assertEqual(self._run_cli(str(a), str(b)).returncode, EXIT_INCOMPARABLE)


class KeyAlignmentTests(RequiresRuns):
    def test_an_inserted_repository_does_not_cascade(self):
        a, b = self.copy("a"), self.copy("b")

        def insert(payload):
            clone = json.loads(json.dumps(payload[0]))
            clone["repository_url"] = "https://github.com/aaa/inserted-first"
            payload.insert(0, clone)

        self.edit_analysis(b, insert)
        payload = build_comparison(open_run(a), open_run(b))

        # Exactly one difference: the inserted repository is absent on one side.
        # Positional comparison would report every later repository as changed.
        self.assertEqual(len(payload["differences"]), 1)
        difference = payload["differences"][0]
        self.assertEqual(difference["key"], "https://github.com/aaa/inserted-first")
        self.assertEqual(difference["not_evaluable_reason"], REPOSITORY_ABSENT_ONE_SIDE)
        self.assertEqual(difference["evidence_level"], NOT_EVALUABLE)

    def test_argument_reversal_preserves_keys_and_negates_the_observed_delta(self):
        a, b = self.copy("a"), self.copy("b")
        index = 0
        original = json.loads((a / "analysis.json").read_text(encoding="utf-8"))
        base = original[index]["metrics"]["aggregate"]["lines_of_code"]
        self.edit_analysis(
            b, lambda payload: payload[index]["metrics"]["aggregate"].update(
                {"lines_of_code": base + 10}
            )
        )
        forward = build_comparison(open_run(a), open_run(b))
        reverse = build_comparison(open_run(b), open_run(a))

        self.assertEqual(
            {item["key"] for item in forward["differences"]},
            {item["key"] for item in reverse["differences"]},
        )

        def delta(payload):
            return next(
                item["observed_delta"] for item in payload["differences"]
                if item["dimension"] == "lines_of_code"
            )

        self.assertEqual(delta(forward), 10)
        self.assertEqual(delta(reverse), -10)


class MissingEvidenceTests(RequiresRuns):
    def test_historical_cohort_is_equal_with_aggregate_evidence_only(self):
        # Keep the complete 13-repository fixture as the pre-ledger control.
        historical = open_run(run_for("1.4.0"))
        payload = build_comparison(historical, historical)
        self.assertIn("No differences observed", render_text(payload))
        self.assertFalse(payload["exact_reconciliation_available"])
        self.assertTrue(
            any("contribution ledger" in item
                for item in payload["exact_reconciliation_blockers"])
        )

    def test_missing_inventory_is_reported_as_a_named_blocker(self):
        a, b = self.copy("a"), self.copy("b")
        shutil.rmtree(b / "file_inventory")
        payload = build_comparison(open_run(a), open_run(b))
        self.assertTrue(
            any("inventory" in item for item in payload["exact_reconciliation_blockers"])
        )

    def test_null_metric_is_not_evaluable_not_a_zero_delta(self):
        a, b = self.copy("a"), self.copy("b")
        index = 0
        self.edit_analysis(
            b, lambda payload: payload[index]["metrics"]["aggregate"].update(
                {"lines_of_code": None}
            )
        )
        payload = build_comparison(open_run(a), open_run(b))
        difference = next(
            item for item in payload["differences"]
            if item["dimension"] == "lines_of_code"
        )
        self.assertEqual(difference["evidence_level"], NOT_EVALUABLE)
        self.assertIsNone(difference["residual"])
        self.assertIn("never treated as zero", difference["not_evaluable_reason"])

    def test_missing_optional_projection_does_not_make_runs_incomparable(self):
        a, b = self.copy("a"), self.copy("b")
        shutil.rmtree(b / "repositories")
        payload = build_comparison(open_run(a), open_run(b))
        self.assertTrue(payload["comparable"])


class WordingTests(RequiresRuns):
    def test_text_and_json_agree_without_causal_claims(self):
        a, b = self.copy("a"), self.copy("b")
        self.edit_analysis(
            b, lambda payload: payload[0]["metrics"]["aggregate"].update(
                {"lines_of_code": 4242}
            )
        )
        payload = build_comparison(open_run(a), open_run(b))
        text = render_text(payload)
        self.assertTrue(payload["differences"])
        for phrase in ("caused by", "because of", "harmless", "safe to ignore"):
            self.assertNotIn(phrase, text.lower())
        for item in payload["differences"]:
            with self.subTest(key=item["key"], dimension=item["dimension"]):
                self.assertIn(item["key"], text)
                self.assertIn(item["dimension"], text)


class RepositoryFilterTests(RequiresRuns):
    def test_selects_one_subject_by_key_or_locator_and_never_accepts_an_empty_match(self):
        a, b = self.copy("a"), self.copy("b")
        url = json.loads((a / "analysis.json").read_bytes())[0]["repository_url"]

        def add_other(rows):
            other = json.loads(json.dumps(rows[0]))
            other["repository_url"] = "https://github.com/acme/other"
            rows.append(other)

        self.edit_analysis(b, add_other)
        self.edit_analysis(
            b, lambda rows: rows[0]["metrics"]["aggregate"].update(lines_of_code=777)
        )
        left, right = open_run(a), open_run(b)
        for selector in (url, subject_key_of(left.repositories[0])):
            payload = build_comparison(left, right, repository=selector)
            self.assertEqual([item["key"] for item in payload["differences"]], [url])
        unmatched = build_comparison(left, right, repository="absent")
        self.assertFalse(unmatched["comparable"])
        self.assertIn("No subject matches", unmatched["incomparable_reason"])

    def test_recorded_subject_matches_historical_identity_across_locators(self):
        a, b = self.copy("a"), self.copy("b")
        left = open_run(a)
        key = subject_key_of(left.repositories[0])
        self.edit_analysis(b, lambda rows: rows[0].update(subject_key=key, repository_url=None))
        right = open_run(b)
        self.assertEqual(build_comparison(left, right)["differences"], [])
        self.assertEqual(build_profile(left)["cohort_or_case_hash"], build_profile(right)["cohort_or_case_hash"])

    def test_ambiguous_locator_does_not_merge_distinct_subjects(self):
        a, b = self.copy("a"), self.copy("b")
        self.edit_analysis(b, lambda rows: rows[0].update(subject_key="other"))
        left, right = open_run(a), open_run(b)
        self.assertEqual(len(build_comparison(left, right)["differences"]), 2)
        url = left.repositories[0]["repository_url"]
        self.assertFalse(build_comparison(left, right, repository=url)["comparable"])


class MalformedEvidenceTests(RequiresRuns):
    def test_duplicate_subjects_wrong_shapes_and_bad_metrics_are_invalid(self):
        from validation.scripts.compare_semantic_runs import comparison_payload

        left = open_run(self.source)
        for name, mutate in (
            ("empty", lambda rows: rows.clear()),
            ("no-state", lambda rows: rows[0].pop("analysis_status")),
            ("unknown-state", lambda rows: rows[0].update(analysis_status="ok")),
            ("duplicate", lambda rows: rows.append(rows[0])),
            ("no-key", lambda rows: rows[0].update(repository_url=None)),
            ("bad-row", lambda rows: rows.append(1)),
            ("bad-metrics", lambda rows: rows[0].update(metrics=True)),
            ("missing-aggregate", lambda rows: rows[0].update(metrics={}, analysis_status="complete")),
            ("bad-status", lambda rows: rows[0]["metrics"]["aggregate"].update(loc_status={})),
            ("bad-metric", lambda rows: rows[0]["metrics"]["aggregate"].update(lines_of_code=True)),
        ):
            with self.subTest(case=name):
                b = self.copy(name)
                self.edit_analysis(b, mutate)
                result = build_comparison(left, open_run(b))
                self.assertTrue(result["invalid_artifacts"])
                self.assertFalse(result["comparable"])
                self.assertFalse(result["exact_reconciliation_available"])
                with self.assertRaises(ValueError):
                    comparison_payload(b)

    def test_unfinished_failed_and_unknown_contracts_cannot_establish_equality(self):
        for state in ("running", "failed", "unidentified"):
            with self.subTest(state=state):
                run = self.copy(state)
                manifest = state == "unidentified"
                path = run / ("run_manifest.json" if manifest else "run_status.json")
                data = json.loads(path.read_bytes())
                if manifest:
                    del data["metric_contract_version"]
                else:
                    data["status"] = state
                path.write_text(json.dumps(data), encoding="utf-8")
                view = open_run(run)
                result = build_comparison(view, view)
                self.assertFalse(result["comparable"])
                self.assertEqual(bool(result["invalid_artifacts"]), not manifest)
                if manifest:
                    self.assertIn("Metric Contract", result["incomparable_reason"])

    def test_lazy_inventory_damage_is_not_reported_as_equality(self):
        b = self.copy("b")
        next((b / "file_inventory").glob("*.json")).write_bytes(b"{")
        result = build_comparison(open_run(self.source), open_run(b))
        self.assertTrue(result["invalid_artifacts"])
        self.assertFalse(result["comparable"])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
