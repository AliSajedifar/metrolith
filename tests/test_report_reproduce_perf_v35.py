"""Phase 11-13 tests: HTML report, reproduction execution gates, performance."""

import argparse
import io
import json
import re
import shutil
import tempfile
import unittest
import weakref
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from modules.cli import performance_command as perf
from modules.cli.performance_command import (
    COMPARABLE,
    INCOMPARABLE_ENVIRONMENT,
    INCOMPARABLE_SHAPE,
    build_profile,
    compare_profiles,
)
from modules.cli.report_command import escape_html, render_report
from modules.cli.reproduce_command import (
    LARGE_RUN_REPOSITORY_THRESHOLD,
    add_parser,
    authorize_execution,
    preflight,
    selected_repositories,
)
from validation.artifact_io.reader import open_run

REPOSITORY = Path(__file__).resolve().parent.parent

from tests import historical_fixtures


def find_run(version="1.4.0"):
    """The tracked historical fixture for `version`.

    Resolved from the fixture manifest rather than by scanning the tree. The
    scan it replaces could satisfy itself from gitignored local output, so a
    fresh clone found nothing and the caller skipped -- silently reporting no
    historical coverage as a pass. A missing fixture now raises.
    """
    return historical_fixtures.run_for(version)


class RequiresRun(unittest.TestCase):
    """Each class shares a private copy. Mutations have their own class."""

    VERSION = "1.4.0"

    @classmethod
    def setUpClass(cls):
        temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        cls.root = Path(temporary.name)
        cls.run_path = cls.root / "run"
        shutil.copytree(find_run(cls.VERSION), cls.run_path)
        cls.view = open_run(cls.run_path)


# ---------------------------------------------------------- Phase 11 HTML ---

class CallableReportTests(unittest.TestCase):
    def test_one_pass_keeps_only_ranked_rows_and_exact_grouped_counts(self):
        from modules import complexity_distribution, complexity_view
        from modules.cli.report_command import RANKING_LIMIT, _ReportCallables

        class Row(dict):
            pass

        calls = 0
        references = []

        def stream():
            nonlocal calls
            calls += 1
            for index in range(1031):
                row = Row(
                    index=index, subject_key="a" if index % 2 == 0 else "b",
                    detected_language="Python" if index % 4 else "Go",
                    relative_path="shared", qualified_name="f", start_line="1",
                    structural_complexity_status="complete", nloc_status="failed",
                    cognitive_complexity=str(index % 17), nloc=None,
                )
                references.append(weakref.ref(row))
                yield row

        view = SimpleNamespace(has_callable_artifact=True, stream_callables=stream)
        report = _ReportCallables(view)
        winners = report.rankings["cognitive_complexity"]
        # Identical keys across subjects and batches keep the earliest rows.
        self.assertEqual([row["index"] for row in winners], list(range(16, 1031, 17))[:RANKING_LIMIT])
        self.assertEqual(sum(ref() is not None for ref in references), len(winners))
        for key, offset in (("a", 0), ("b", 1)):
            result = {"subject_key": key, "complexity": {
                "status": "complete", "cognitive_measurement_state": "measured",
            }}
            group = report.for_result(result)
            observed = complexity_distribution.presentation(result, group)
            combined = {entry["field"]: entry for entry in observed["combined"]["distributions"]}
            values = sorted(i % 17 for i in range(offset, 1031, 2))
            self.assertEqual(combined["nloc"]["unmeasured_count"], len(values))
            series = combined["cognitive_complexity"]
            self.assertEqual(series["cumulative"][-1]["at_or_below"], len(values))
            self.assertEqual(series["percentiles"], {
                f"p{p}": values[(p * len(values) - 1) // 100] for p in (50, 75, 90, 95, 99)
            })
            presented = complexity_view.cognitive_presentation(result, group.cognitive)
            fields = {entry["field"]: entry["value"] for entry in presented["aggregate"]}
            self.assertEqual(fields["cognitive_complexity_total"], sum(values))
            self.assertEqual(fields["cognitive_complexity_median"], values[(len(values) - 1) // 2])
            self.assertEqual(set(presented["by_language"]), {"Python"} if offset else {"Python", "Go"})
            self.assertEqual(set(observed["by_language"]), set(presented["by_language"]))
        self.assertEqual(calls, 1)

    def test_invalid_cells_cannot_be_ranked_or_coerced_to_a_measured_zero(self):
        from modules import complexity_distribution, complexity_view

        field = "cognitive_complexity"
        rows = [{field: value, "detected_language": "Python", "structural_complexity_status": "partial"}
                for value in (False, True, 0.25, "missing", None, "")]
        self.assertEqual(complexity_view.rank_callables(rows, field), [])
        self.assertIsNone(complexity_view.cognitive_aggregate(rows)["cognitive_callable_count"])
        self.assertEqual(complexity_distribution.distribution(rows, field)["measured_count"], 0)
        result = {"complexity": {"cognitive_measurement_state": "measured"}}
        presented = complexity_view.cognitive_presentation(result, iter(rows))
        self.assertTrue(all(entry["value"] is None for entry in presented["by_language"]["Python"]))


class HtmlEscapingTests(unittest.TestCase):
    def test_html_metacharacters_are_escaped(self):
        rendered = escape_html('<script>alert("x")</script>')
        self.assertNotIn("<script>", rendered)
        self.assertIn("&lt;script&gt;", rendered)

    def test_quotes_are_escaped_for_attribute_context(self):
        rendered = escape_html('a" onload="evil()')
        self.assertNotIn('"', rendered)

    def test_control_and_bidi_are_rendered_visibly(self):
        for hostile in ("\u202e", "\x1b", "\r"):
            with self.subTest(character=repr(hostile)):
                self.assertNotIn(hostile, escape_html(f"a{hostile}b"))

    def test_null_renders_as_a_distinct_marker(self):
        self.assertEqual("not supplied", escape_html(None))
        self.assertNotEqual(escape_html(None), escape_html(0))


class HtmlSecurityTests(RequiresRun):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.document = render_report(cls.view)

    def test_no_script_element_or_event_handler(self):
        lowered = self.document.lower()
        self.assertNotIn("<script", lowered)
        self.assertNotIn("javascript:", lowered)
        for handler in ("onload=", "onerror=", "onclick=", "onmouseover="):
            with self.subTest(handler=handler):
                self.assertNotIn(handler, lowered)

    def test_no_external_resource_of_any_kind(self):
        lowered = self.document.lower()
        for pattern in ("src=", "@import", "<link", "<iframe", "<object", "<embed"):
            with self.subTest(pattern=pattern):
                self.assertNotIn(pattern, lowered)

    def test_no_external_scheme_href(self):
        for href in re.findall(r'href\s*=\s*"([^"]*)"', self.document, re.IGNORECASE):
            with self.subTest(href=href):
                self.assertFalse(href.lower().startswith(("http:", "https:", "//", "data:")))

    def test_no_absolute_host_path(self):
        self.assertNotIn(str(self.root), self.document)
        self.assertNotIn("D:\\", self.document)

    def test_no_raw_error_preview_is_reproduced(self):
        self.assertIn("not reproduced here", self.document)

    def test_document_is_self_contained_and_well_formed(self):
        self.assertTrue(self.document.startswith("<!DOCTYPE html>"))
        self.assertIn("</html>", self.document)
        self.assertEqual(self.document.count("<table>"), self.document.count("</table>"))

    def test_report_states_it_is_non_authoritative(self):
        self.assertIn("non-authoritative", self.document)
        self.assertIn("run_status.json", self.document)

    def test_rendering_is_deterministic_apart_from_the_generation_stamp(self):
        second = render_report(open_run(self.run_path))
        strip = lambda text: re.sub(r"<dd>2\d{3}-.*?</dd>", "<dd/>", text)
        self.assertEqual(strip(self.document), strip(second))

    def test_tables_have_scoped_headers_for_accessibility(self):
        self.assertIn('scope="col"', self.document)
        self.assertIn('scope="row"', self.document)


class HostileContentTests(RequiresRun):
    VERSION = "1.5.0"

    def test_a_crafted_repository_url_cannot_inject_markup(self):
        path = self.run_path / "analysis.json"
        payload = json.loads(path.read_text(encoding="utf-8"))
        payload[0]["repository_url"] = '<script>alert(1)</script>'
        path.write_text(json.dumps(payload), encoding="utf-8")

        document = render_report(open_run(self.run_path))
        self.assertNotIn("<script>alert(1)</script>", document)
        self.assertIn("&lt;script&gt;", document)


# --------------------------------------------- Phase 12 execution gating ---

def _args(**overrides):
    base = dict(
        execute=True, mode="offline", scope="resolved-subset", repository=None,
        allow_network=False, confirm_large_run=False, output_root=None, workers=1,
    )
    base.update(overrides)
    return SimpleNamespace(**base)


class ExecutionAuthorizationTests(RequiresRun):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.report = preflight(cls.view)
        cls.isolated = cls.root / "isolated-output"

    def _refusal(self, **overrides):
        return authorize_execution(_args(**overrides), self.view, self.report)

    def test_execution_requires_an_explicit_mode(self):
        self.assertIn("--mode", self._refusal(mode=None, output_root=self.isolated))

    def test_frozen_requires_explicit_network_authorization(self):
        refusal = self._refusal(mode="frozen", output_root=self.isolated)
        self.assertIn("--allow-network", refusal)

    def test_frozen_is_authorized_once_network_is_explicit(self):
        self.assertIsNone(self._refusal(
            mode="frozen", allow_network=True, output_root=self.isolated
        ))

    def test_offline_never_falls_back_to_frozen(self):
        # Offline plus network authorization is refused rather than quietly
        # upgraded: an Offline reproduction that reached the network would be a
        # different experiment wearing the same name.
        refusal = self._refusal(
            mode="offline", allow_network=True, output_root=self.isolated
        )
        self.assertIn("not meaningful with --mode offline", refusal)

    def test_execution_requires_an_explicit_output_root(self):
        self.assertIn("--output-root", self._refusal(output_root=None))

    def test_output_root_must_be_isolated_from_the_source(self):
        refusal = self._refusal(output_root=self.run_path.parent.parent)
        self.assertIn("isolated", refusal)

    def test_output_root_may_not_contain_the_source_run(self):
        self.assertIsNotNone(self._refusal(output_root=self.run_path))

    def test_full_scope_requires_the_normalized_input_ledger(self):
        refusal = self._refusal(scope="full", output_root=self.isolated)
        self.assertIn("normalized_input.csv", refusal)

    def test_repository_scope_requires_at_least_one_repo(self):
        refusal = self._refusal(
            scope="repository", repository=None, output_root=self.isolated
        )
        self.assertIn("--repo", refusal)

    def test_large_run_confirmation_applies_to_real_selected_pins(self):
        many = [f"https://github.com/acme/test-{index}" for index
                in range(LARGE_RUN_REPOSITORY_THRESHOLD + 1)]
        view = SimpleNamespace(
            run_directory=self.run_path, normalized_input=None,
            repositories=[{"repository_url": url, "acquisition": {
                "analyzed_commit_sha": "f" * 40,
            }} for url in many],
        )
        args = _args(scope="repository", repository=many, output_root=self.isolated)
        self.assertIn("--confirm-large-run", authorize_execution(args, view, self.report))
        args.confirm_large_run = True
        self.assertIsNone(authorize_execution(args, view, self.report))

    def test_unrecorded_or_duplicate_repositories_and_invalid_workers_are_refused(self):
        valid = selected_repositories(_args(), self.view)[0]
        for extra in (
            dict(repository=[valid]),
            dict(scope="repository", repository=["https://github.com/acme/missing"]),
            dict(scope="repository", repository=[valid, valid]),
            dict(workers=0),
        ):
            with self.subTest(extra=extra):
                self.assertIsNotNone(self._refusal(output_root=self.isolated, **extra))

    def test_a_blocked_preflight_refuses_execution(self):
        blocked = dict(self.report)
        blocked["assurance_state"] = "not_reproducible"
        refusal = authorize_execution(
            _args(output_root=self.isolated), self.view, blocked
        )
        self.assertIn("not_reproducible", refusal)

    def test_cli_defaults_to_read_only_with_one_worker(self):
        parser = argparse.ArgumentParser()
        add_parser(parser.add_subparsers())
        args = parser.parse_args(["reproduce", str(self.run_path)])
        self.assertFalse(args.execute)
        self.assertEqual(args.workers, 1)

    def test_refusal_never_starts_a_run(self):
        with patch("modules.benchmark_runner.run_benchmark") as runner:
            authorize_execution(_args(output_root=None), self.view, self.report)
        runner.assert_not_called()


class ScopeSelectionTests(RequiresRun):
    def test_resolved_subset_excludes_acquisition_failures(self):
        selected = selected_repositories(_args(), self.view)
        self.assertEqual(len(selected), 12)
        self.assertEqual(set(self.view.repositories_by_url) - set(selected),
                         {"https://github.com/7ep/demo"})
        named = [selected[3], selected[1]]
        self.assertEqual(selected_repositories(
            _args(scope="repository", repository=named), self.view), named)
        self.assertEqual(selected_repositories(_args(scope="full"), self.view), [])

    def test_full_scope_can_retry_an_input_pin_but_never_invents_one(self):
        url = "https://github.com/acme/app"
        row = dict(canonical_url=url, normalized_enabled=True, requested_sha="a" * 40)
        view = SimpleNamespace(normalized_input=[row], repositories=[])
        self.assertEqual(selected_repositories(_args(scope="full"), view), [url])
        self.assertEqual(selected_repositories(_args(), view), [])
        for change in (dict(canonical_url=None), dict(requested_sha="HEAD"),
                       dict(requested_sha="abc1234"), dict(requested_sha=None)):
            view.normalized_input = [dict(row, **change)]
            with self.subTest(change=change):
                self.assertEqual(selected_repositories(_args(scope="full"), view), [])


# ------------------------------------------------- Phase 13 performance ---

class PerformanceProfileTests(RequiresRun):
    VERSION = "1.5.0"

    def test_profile_checks_the_recorded_samples_and_rejects_stale_summaries(self):
        profile = build_profile(self.view)
        self.assertGreater(profile["sample_count"], 0)
        self.assertEqual(len(profile["raw_samples"]), profile["sample_count"])
        self.assertFalse(profile["blocking"])
        perf._check_profile(profile)
        change = dict(profile, raw_samples=[123.0])
        with self.assertRaisesRegex(ValueError, "hash"):
            perf._check_profile(change)
        for field, value in (("sample_count", 20), ("median_seconds", 999), ("percentiles", {})):
            with self.subTest(field=field):
                changed = dict(profile, **{field: value})
                changed["profile_hash"] = perf._profile_hash(changed)
                with self.assertRaisesRegex(ValueError, "raw_samples"):
                    perf._check_profile(changed)

    def test_no_samples_are_unavailable_and_cannot_pass_as_zero(self):
        source = self.view.repositories[0]
        view = SimpleNamespace(manifest=self.view.manifest, environment=self.view.environment,
                               repositories=[dict(source, repository_duration_seconds=None)])
        profile = build_profile(view)
        perf._check_profile(profile)
        report = compare_profiles(profile, profile)
        self.assertEqual(report["comparability_verdict"], perf.NOT_EVALUABLE)
        self.assertIsNone(report["within_noise_floor"])
        self.assertIsNone(report["candidate_median_seconds"])
        self.assertIn("Candidate median: unavailable", perf.render_text(report))

    def test_missing_durations_are_bound_to_their_subjects_and_platform_is_recorded(self):
        row = self.view.repositories[0]
        env = self.view.manifest["benchmark_environment"]

        def profile(missing, platform):
            return build_profile(SimpleNamespace(
                manifest=dict(self.view.manifest, benchmark_environment=dict(env, platform=platform)),
                environment=self.view.environment,
                repositories=[dict(row, subject_key=key,
                                   acquisition={"cache_hit": key == "a"},
                                   repository_duration_seconds=None if key == missing else 1.0)
                              for key in ("a", "b")],
            ))

        a = profile("a", "host-1")
        perf._check_profile(a)
        self.assertEqual(a["cache_mode"], "mixed")
        self.assertEqual(compare_profiles(a, profile("b", "host-1"))["comparability_verdict"],
                         INCOMPARABLE_SHAPE)
        self.assertEqual(compare_profiles(a, profile("a", "host-2"))["comparability_verdict"],
                         INCOMPARABLE_ENVIRONMENT)

    def test_check_validates_baseline_before_reporting_a_verdict(self):
        path = self.root / "profile.json"
        args = SimpleNamespace(run_directory=self.run_path, perf_command="check",
                               baseline=path, format="json")
        for payload in ("[]", '{"a":0,"a":1}', '{"a":NaN}', '{"a":1e999}',
                        json.dumps(dict(build_profile(self.view), profile_hash="f" * 64))):
            path.write_text(payload, encoding="utf-8")
            with self.subTest(payload=payload[:20]), redirect_stdout(io.StringIO()) as out, \
                    redirect_stderr(io.StringIO()) as err:
                self.assertEqual(perf.handle(args), perf.EXIT_ERROR)
                self.assertEqual(out.getvalue(), "")
                self.assertIn("[ERROR]", err.getvalue())
        profile = dict(build_profile(self.view), performance_format_version="1.0.0")
        profile["profile_hash"] = perf._profile_hash(profile)
        path.write_text(json.dumps(profile), encoding="utf-8")
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(perf.handle(args), perf.EXIT_OK)
        self.assertEqual(json.loads(out.getvalue())["comparability_verdict"], INCOMPARABLE_SHAPE)

    def test_host_class_carries_no_hostname_or_username(self):
        host = build_profile(self.view)["host_class"]
        import getpass
        import socket

        self.assertNotIn(socket.gethostname().lower(), host.lower())
        self.assertNotIn(getpass.getuser().lower(), host.lower())

    def test_timing_definition_names_the_normative_clock(self):
        definition = build_profile(self.view)["timing_definition"]
        self.assertIn("run_started_at", definition)
        self.assertIn("measurement_finished_at", definition)

    def test_profile_hash_is_stable_across_builds(self):
        self.assertEqual(
            build_profile(self.view)["profile_hash"],
            build_profile(open_run(self.run_path))["profile_hash"],
        )

    def test_identical_profiles_compare_as_comparable_and_within_noise(self):
        profile = build_profile(self.view)
        report = compare_profiles(profile, profile)
        self.assertEqual(report["comparability_verdict"], COMPARABLE)
        self.assertTrue(report["within_noise_floor"])
        self.assertFalse(report["blocking"])

    def test_workload_identity_is_order_independent_and_covers_measurement_settings(self):
        row = self.view.repositories[0]
        rows = [dict(row, subject_key=key, acquisition={"cache_hit": key == "a"})
                for key in ("a", "b")]

        def profile(subjects, **changes):
            manifest = dict(self.view.manifest)
            settings = dict(manifest["effective_configuration"])
            for key, value in changes.items():
                (manifest if key in ("execution_mode", "exclusion_policy_sha256") else settings)[key] = value
            manifest["effective_configuration"] = settings
            return build_profile(SimpleNamespace(
                manifest=manifest, environment=self.view.environment, repositories=subjects,
            ))

        baseline = profile(rows)
        self.assertEqual(baseline, profile(list(reversed(rows))))
        with self.assertRaisesRegex(ValueError, "duplicate"):
            profile(rows + rows)
        swapped = [dict(r, acquisition={"cache_hit": r["subject_key"] == "b"}) for r in rows]
        for field, candidate in (
            ("cache assignment", profile(swapped)),
            ("subjects", profile(rows[:1])),
            ("worker count", profile(rows, workers=8)),
            ("measurement mode", profile(rows, execution_mode="all")),
            ("file limit", profile(rows, max_source_file_size_bytes=100)),
            ("inventory", profile(rows, full_inventory=True)),
            ("exclusion policy", profile(rows, exclusion_policy_sha256="0" * 64)),
        ):
            with self.subTest(field=field):
                result = compare_profiles(baseline, candidate)
                self.assertEqual(result["comparability_verdict"], INCOMPARABLE_SHAPE)
                self.assertIsNone(result["median_delta_seconds"])
                self.assertIsNone(result["within_noise_floor"])

    def test_a_regression_is_reported_but_never_blocking(self):
        baseline = build_profile(self.view)
        candidate = dict(baseline, median_seconds=baseline["median_seconds"] + 100)
        report = compare_profiles(baseline, candidate)
        self.assertFalse(report["within_noise_floor"])
        self.assertFalse(report["blocking"])
        self.assertIn("Report-only", report["note"])


class TimingContractTests(RequiresRun):
    def test_timing_is_excluded_from_the_semantic_payload(self):
        from validation.scripts.validate_outputs import semantic_payload

        payload = json.dumps(semantic_payload(self.run_path), sort_keys=True)
        for field in (
            "repository_duration_seconds", "measurement_wall_seconds",
            "finalization_seconds", "run_wall_seconds",
            "finalization_finished_at", "measurement_finished_at",
        ):
            with self.subTest(field=field):
                self.assertNotIn(field, payload)

    def test_performance_profile_absence_does_not_fail_validation(self):
        from validation.scripts.validate_outputs import validate_run

        self.assertFalse((self.run_path / "performance_profile.json").exists())
        report = validate_run(self.run_path)
        self.assertTrue(report["passed"], report.get("failures"))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
