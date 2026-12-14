"""Phase 10 tests: reproduction preflight safety (plan section 16)."""

import io
import json
import shutil
import socket
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from modules.cli import reproduce_command
from modules.cli.reproduce_command import (
    STATE_COMPATIBLE,
    STATE_INVALID,
    STATE_NOT_REPRODUCIBLE,
    STATE_SUBSET,
    preflight,
    render_text,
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
    def setUp(self):
        self.source = find_run("1.5.0")
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.run = self.root / "run"
        shutil.copytree(self.source, self.run)


class NoWriteTests(RequiresRun):
    """Preflight must not modify anything, anywhere."""

    @staticmethod
    def _snapshot(root: Path):
        return {
            path.relative_to(root).as_posix(): (path.stat().st_mtime_ns, path.stat().st_size)
            for path in sorted(root.rglob("*")) if path.is_file()
        }

    def test_no_file_is_created_modified_or_removed(self):
        before = self._snapshot(self.run)
        preflight(open_run(self.run))
        after = self._snapshot(self.run)
        self.assertEqual(before, after)

    def test_preflight_declares_that_it_wrote_nothing(self):
        payload = preflight(open_run(self.run))
        self.assertFalse(payload["wrote_anything"])
        self.assertFalse(payload["executed"])
        self.assertIsNone(payload["output_root"])

    def test_open_is_never_called_for_writing(self):
        real_open = open
        opened_for_write = []

        def spy(file, mode="r", *args, **kwargs):
            if any(flag in mode for flag in ("w", "a", "x", "+")):
                opened_for_write.append((str(file), mode))
            return real_open(file, mode, *args, **kwargs)

        with patch("builtins.open", spy):
            preflight(open_run(self.run))
        self.assertEqual(opened_for_write, [])


class NoNetworkTests(RequiresRun):
    """Preflight must not open a network connection."""

    def test_no_socket_connection_is_attempted(self):
        attempts = []
        real_connect = socket.socket.connect

        def spy(self, address, *args, **kwargs):
            attempts.append(address)
            return real_connect(self, address, *args, **kwargs)

        with patch.object(socket.socket, "connect", spy):
            preflight(open_run(self.run))
        self.assertEqual(attempts, [])

    def test_git_is_invoked_read_only_and_without_a_remote(self):
        commands = []
        import subprocess as _subprocess

        real_run = _subprocess.run

        def spy(args, *rest, **kwargs):
            commands.append(list(args) if isinstance(args, (list, tuple)) else [args])
            return real_run(args, *rest, **kwargs)

        with patch("modules.cli.reproduce_command.subprocess.run", spy):
            preflight(open_run(self.run))

        for command in commands:
            with self.subTest(command=command):
                # Only object-existence checks are permitted; anything that
                # contacts a remote is forbidden.
                self.assertEqual(command[0], "git")
                self.assertIn("cat-file", command)
                for forbidden in ("fetch", "clone", "pull", "ls-remote", "push"):
                    self.assertNotIn(forbidden, command)


class NoMeasurementTests(RequiresRun):
    def test_no_parser_or_metric_extraction_runs(self):
        with patch("modules.core_metrics.compute_repository_metrics") as metrics:
            preflight(open_run(self.run))
        metrics.assert_not_called()

    def test_no_worktree_directory_is_created(self):
        before = {p.as_posix() for p in self.root.rglob("*") if p.is_dir()}
        preflight(open_run(self.run))
        after = {p.as_posix() for p in self.root.rglob("*") if p.is_dir()}
        self.assertEqual(before, after)


class AssuranceStateTests(RequiresRun):
    def test_a_worktree_head_does_not_make_snapshot_bytes_replayable(self):
        path = self.run / "analysis.json"
        rows = json.loads(path.read_bytes())
        self.assertEqual(preflight(open_run(self.run))["assurance_state"], STATE_COMPATIBLE)
        rows[0]["source_mode"] = "local_worktree_snapshot"
        path.write_text(json.dumps(rows), encoding="utf-8")
        report = preflight(open_run(self.run))
        self.assertEqual(report["assurance_state"], STATE_NOT_REPRODUCIBLE)
        self.assertIn("replayable_sources", [item["check"] for item in report["blockers"]])

    def test_execution_outcome_controls_exit_code_and_preserves_machine_output(self):
        from validation.artifact_io.schema_store import validate_document

        args = SimpleNamespace(
            run_directory=self.run, execute=True, scope="resolved-subset", workers=1,
            mode="offline", format="json", output_root=self.root / "isolated",
        )
        new_run = args.output_root / "runs" / "new"
        new_run.mkdir(parents=True)
        for status in ("exception", "failed", "completed_with_errors", "completed"):
            def runner(status=status, **kwargs):
                print("progress")
                if status == "exception":
                    raise RuntimeError("execution stopped")
                return {"status": status, "run_directory": str(new_run),
                        "failure_count": int(status == "completed_with_errors")}

            with self.subTest(status=status), redirect_stdout(io.StringIO()) as out, \
                    redirect_stderr(io.StringIO()) as err, \
                    patch("modules.benchmark_runner.run_benchmark", side_effect=runner) as run:
                code = reproduce_command.handle(args)
                self.assertIn("progress", err.getvalue())
                payload = json.loads(out.getvalue())
                self.assertEqual(validate_document("reproduction_output", payload, "output"), [])
                self.assertTrue(payload["execution_attempted"])
                self.assertEqual(payload["executed"], status == "completed")
                self.assertEqual(code, 0 if status == "completed" else 1)
                self.assertEqual(payload["selected_repository_count"], 1)
                self.assertEqual(run.call_args.kwargs["repository_specs"][0].commit_sha,
                                 open_run(self.run).repositories[0]["acquisition"]["analyzed_commit_sha"])

    def test_run_without_normalized_input_is_resolved_subset_only(self):
        payload = preflight(open_run(find_run("1.4.0")))
        self.assertEqual(payload["assurance_state"], STATE_SUBSET)

    def test_exact_state_is_unreachable_without_a_profiler_commit(self):
        payload = preflight(open_run(find_run("1.4.0")))
        self.assertNotEqual(payload["assurance_state"], "exact_environment_ready")
        profiler = next(
            item for item in payload["checks"] if item["check"] == "profiler_revision"
        )
        self.assertEqual(profiler["outcome"], "not_evaluable")
        self.assertIn("no immutable revision", profiler["detail"])

    def test_unsupported_schema_is_not_reproducible(self):
        path = self.run / "run_manifest.json"
        payload = json.loads(path.read_text(encoding="utf-8"))
        payload["artifact_schema_version"] = "1.0.0"
        path.write_text(json.dumps(payload), encoding="utf-8")
        report = preflight(open_run(self.run))
        self.assertIn(
            report["assurance_state"], {STATE_NOT_REPRODUCIBLE, STATE_INVALID}
        )

    def test_non_finalized_run_is_blocked(self):
        path = self.run / "run_status.json"
        payload = json.loads(path.read_text(encoding="utf-8"))
        payload["status"] = "running"
        path.write_text(json.dumps(payload), encoding="utf-8")
        report = preflight(open_run(self.run))
        self.assertEqual(report["assurance_state"], STATE_NOT_REPRODUCIBLE)
        self.assertTrue(
            any(item["check"] == "lifecycle" for item in report["blockers"])
        )

    def test_unknown_or_incompatible_measurement_settings_are_blockers(self):
        path = self.run / "run_manifest.json"
        original = path.read_bytes()
        for field, value, reason in (
            ("metric_contract_version", "9.9.9", "metric_contract_version"),
            ("metric_contract_version", None, "metric_contract_version"),
            ("exclusion_policy_sha256", "0" * 64, "exclusion_policy_sha256"),
            ("max_source_file_size_bytes", True, "measurement_settings"),
            ("max_source_file_size_bytes", 2 ** 60, "measurement_settings"),
            ("full_inventory", "false", "measurement_settings"),
            ("execution_mode", "typo", "measurement_settings"),
        ):
            with self.subTest(field=field, value=value):
                payload = json.loads(original)
                target = payload if field in payload else payload["effective_configuration"]
                target[field] = value
                path.write_text(json.dumps(payload), encoding="utf-8")
                report = preflight(open_run(self.run))
                self.assertEqual(report["assurance_state"], STATE_NOT_REPRODUCIBLE)
                self.assertIn(reason, [item["check"] for item in report["blockers"]])

    def test_missing_cache_is_reported_not_guessed(self):
        report = preflight(open_run(self.run))
        cache = next(
            item for item in report["checks"]
            if item["check"] == "offline_cache_readiness"
        )
        self.assertIn(cache["outcome"], {"passed", "failed", "not_evaluable"})
        self.assertIsNotNone(cache["detail"])

    def test_output_feasibility_is_advisory_only(self):
        report = preflight(open_run(self.run))
        feasibility = next(
            item for item in report["checks"]
            if item["check"] == "output_path_feasibility"
        )
        self.assertEqual(feasibility["outcome"], "advisory")


class OutputTests(RequiresRun):
    def test_text_and_json_carry_the_same_checks(self):
        payload = preflight(open_run(self.run))
        text = render_text(payload)
        for item in payload["checks"]:
            with self.subTest(check=item["check"]):
                self.assertIn(item["check"], text)

    def test_text_states_the_read_only_guarantee(self):
        text = render_text(preflight(open_run(self.run)))
        self.assertIn("read-only", text)
        self.assertIn("wrote nothing", text)

    def test_format_version_is_declared(self):
        # Pinned to the registered schema rather than a literal, so the emitted
        # version and the schema describing it cannot drift apart again — which
        # is exactly how F-P3-9 went unnoticed.
        from validation.artifact_io.schema_store import schema_version

        self.assertEqual(
            preflight(open_run(self.run))["reproduction_format_version"],
            schema_version("reproduction_output"),
        )

    def test_output_is_deterministic(self):
        first = preflight(open_run(self.run))
        second = preflight(open_run(self.run))
        self.assertEqual(
            json.dumps(first, sort_keys=True), json.dumps(second, sort_keys=True)
        )

    def test_execution_fields_are_all_inert_in_preflight(self):
        payload = preflight(open_run(self.run))
        self.assertIsNone(payload["mode"])
        self.assertIsNone(payload["scope"])
        self.assertFalse(payload["network_authorized"])
        self.assertFalse(payload["large_run_confirmed"])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
