"""Mechanical guards for the shipped command and release-documentation surface."""

from __future__ import annotations

import argparse
import datetime
import re
import shlex
import tomllib
import unittest
from pathlib import Path

import pipeline
from modules.config import ARTIFACT_SCHEMA_VERSION, INVENTORY_SCHEMA_VERSION, PROGRAM_VERSION


REPOSITORY = Path(__file__).resolve().parent.parent


class ReleaseDocumentationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.readme = (REPOSITORY / "README.md").read_text(encoding="utf-8")
        cls.usage = (REPOSITORY / "docs/USAGE.md").read_text(encoding="utf-8")
        cls.changelog = (REPOSITORY / "CHANGELOG.md").read_text(encoding="utf-8")
        cls.checklist = (
            REPOSITORY / "docs" / "PUBLIC_RELEASE_CHECKLIST.md"
        ).read_text(encoding="utf-8")
        cls.reproducibility = (
            REPOSITORY / "docs" / "REPRODUCIBILITY.md"
        ).read_text(encoding="utf-8")

    def test_usage_command_table_covers_the_actual_root_parser(self):
        parser = pipeline.build_cli()
        subparsers = next(
            action for action in parser._actions
            if isinstance(action, argparse._SubParsersAction)
        )
        for command in sorted(subparsers.choices):
            with self.subTest(command=command):
                self.assertIn(f"| `metrolith {command}` |", self.usage)

    def test_current_commands_are_not_denied_or_omitted(self):
        self.assertNotIn("There is no `metrolith analyze` command", self.readme)
        for command in ("analyze", "diff", "duplication", "changed", "evolution", "sensitivity", "backtest", "lineage"):
            with self.subTest(command=command):
                self.assertIn(f"metrolith {command}", self.readme + self.usage)

    def test_documented_cli_examples_parse_without_running_commands(self):
        """Catch obsolete flags and invalid combinations without executing Markdown."""
        parser = pipeline.build_cli()
        documents = [
            REPOSITORY / "README.md",
            REPOSITORY / "examples" / "README.md",
            *sorted((REPOSITORY / "docs").glob("*.md")),
        ]
        fences = re.compile(r"^```(?:console|powershell|bash|sh)\n(.*?)^```$", re.M | re.S)
        for path in documents:
            for block in fences.findall(path.read_text(encoding="utf-8")):
                for line in block.splitlines():
                    if not line.startswith("metrolith "):
                        continue
                    args = shlex.split(line)[1:]
                    if "--help" in args or "--version" in args:
                        continue  # These actions exit before normal argument validation.
                    with self.subTest(path=path.relative_to(REPOSITORY), command=line):
                        parser.parse_args(args)

    def test_function_evolution_examples_and_matching_contract_are_discoverable(self):
        guide = (REPOSITORY / "docs/FUNCTION_EVOLUTION.md").read_text(encoding="utf-8")
        for entry in (self.usage, self.readme, self.reproducibility):
            self.assertIn("FUNCTION_EVOLUTION.md", entry)
        for flag in ("--history", "--matching", "--from-json", "--max-steps", "--function",
                     "--path", "--format html", "--format csv", "--all-files", "--progress", "--timings"):
            self.assertIn(flag, guide)
        self.assertIn("metrolith-evolution", guide)
        self.assertIn("examples.evolution_demo", guide)

    def test_sensitivity_guide_covers_replay_and_comparison_choices(self):
        guide = (REPOSITORY / "docs/METRIC_SENSITIVITY.md").read_text(encoding="utf-8")
        for entry in (self.usage, self.readme, self.reproducibility):
            self.assertIn("METRIC_SENSITIVITY.md", entry)
        for flag in ("--run", "--from-json", "--revision", "--history", "--metrics", "--top-k",
                     "--threshold", "--by-language", "--format summary-csv", "--format html"):
            self.assertIn(flag, guide)
        self.assertIn("metrolith-sensitivity", guide)
        self.assertIn("examples.sensitivity_demo", guide)

    def test_backtest_study_design_and_replay_are_discoverable(self):
        guide = (REPOSITORY / "docs/TEMPORAL_BACKTESTING.md").read_text(encoding="utf-8")
        for entry in (self.usage, self.readme, self.reproducibility):
            self.assertIn("TEMPORAL_BACKTESTING.md", entry)
        for term in ("--lookback", "--horizon", "--stride", "--unit days", "--from-json", "--budgets",
                     "--cost-model", "--count-weight", "--packing", "--follow-matching", "--cohort",
                     "--format observations-csv", "--format summary-csv", "--format pairs-csv", "--format html",
                     "metrolith-backtest", "examples.backtest_demo", "decision_sha256"):
            self.assertIn(term, guide)

    def test_lineage_contract_and_examples_are_discoverable(self):
        guide = (REPOSITORY / "docs/COMPLEXITY_REDISTRIBUTION.md").read_text(encoding="utf-8")
        for entry in (self.usage, self.readme, self.reproducibility):
            self.assertIn("COMPLEXITY_REDISTRIBUTION.md", entry)
        for term in ("--events", "--events-format", "--history-json", "--from-json", "--horizon",
                     "--format members-csv", "--format sites-csv", "--format attempts-csv",
                     "--format decisions-csv", "--format selections-csv", "--format ranks-csv",
                     "--format html", "metrolith-lineage-events", "examples.lineage_demo",
                     "decision_sha256", "RefactoringMiner", "Inline Method"):
            self.assertIn(term, guide)

    def test_changelog_preserves_38_history_and_names_the_40_migration(self):
        # Authenticated first production upload date (UTC); no network or clock dependency.
        date = "2026-09-13"
        released = re.findall(r"^## 4\.0\.0 - (\d{4}-\d{2}-\d{2})$", self.changelog, re.M)
        self.assertEqual(released, [date])
        self.assertEqual(datetime.date.fromisoformat(released[0]).isoformat(), date)
        self.assertNotIn("## 4.0.0 - unreleased", self.changelog)
        citation = (REPOSITORY / "CITATION.cff").read_text(encoding="utf-8")
        project = tomllib.loads((REPOSITORY / "pyproject.toml").read_text(encoding="utf-8"))["project"]
        version = project["version"]
        self.assertEqual(PROGRAM_VERSION, version)
        self.assertIn(f"| Metrolith | {version} |", self.usage)
        self.assertIn(f"| Inventory Schema | {INVENTORY_SCHEMA_VERSION} |", self.usage)
        self.assertIn(f"| Artifact Schema | {ARTIFACT_SCHEMA_VERSION} |", self.usage)
        self.assertRegex(citation, rf'(?m)^version: "{re.escape(version)}"$')
        self.assertNotIn("date-released:", citation)  # Record the actual upload date after publication.
        self.assertNotIn("unreleased software", citation)
        publishing = (REPOSITORY / "docs/PYPI_PUBLISHING.md").read_text(encoding="utf-8")
        for doc in (self.changelog, publishing, self.checklist):
            self.assertIn(date, doc)
            self.assertIn("2026-09-15", doc)
            self.assertIn("34944902313", doc)
            self.assertIn("bb04e053ad35d6940779eaf1fd37a23b436c4ed5", doc)
            self.assertIn("34788631105", doc)
            self.assertIn("0fba1c9d0b57fa16524ca8bb9ac4315430442f95", doc)
        self.assertIn("## 3.8.0 - unreleased", self.changelog)
        self.assertIn("Make `metrolith` the canonical console command", self.changelog)
        for command in ("archlens diff", "archlens duplication", "archlens changed"):
            with self.subTest(command=command):
                self.assertIn(command, self.changelog)

    def test_package_description_links_resolve_outside_a_git_checkout(self):
        prefix = "https://github.com/AliSajedifar/metrolith/blob/main/"
        for name in ("README.md", "examples/README.md"):
            document = (REPOSITORY / name).read_text(encoding="utf-8")
            links = re.findall(r"\]\(([^)]+)\)", document)
            self.assertIn(prefix + "docs/USAGE.md", links)
            for link in links:
                with self.subTest(document=name, link=link):
                    target = link.partition("#")[0]
                    if link.startswith(prefix):
                        self.assertTrue((REPOSITORY / target.removeprefix(prefix)).is_file())
                    elif not link.startswith("https://"):
                        # The wheel includes example inputs and scripts, but no sibling docs tree.
                        self.assertEqual(name, "examples/README.md")
                        self.assertNotIn("..", Path(target).parts)
                        self.assertTrue((REPOSITORY / "examples" / target).is_file())

    def test_readme_documents_the_completed_policy_evidence_surface(self):
        self.assertNotIn(
            "not added to a run bundle, Policy, SARIF", self.readme + self.usage + self.changelog
        )
        for phrase in (
            "--hotspots hotspots.json --duplication duplication.json",
            "--hotspots",
            "--duplication",
            "matching optional",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.readme + self.usage + self.changelog)

    def test_changelog_summarizes_completed_policy_evidence_integration(self):
        for phrase in (
            "### Hotspot and Duplication Policy integration",
            "through `--hotspots` and `--duplication`",
            "Policy 2.1",
            "Policy 2.2",
            "matching optional `hotspots`",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.changelog)

    def test_release_checklist_has_no_obsolete_34_or_initial_commit_instruction(self):
        self.assertNotIn("3.4.0", self.checklist)
        self.assertNotIn("v3.4.0", self.checklist)
        self.assertNotIn("initial clean Git commit", self.checklist)

    def test_shipped_docs_use_the_single_release_verification_entry_point(self):
        for document in (self.readme, self.checklist, self.reproducibility):
            with self.subTest(document=document[:40]):
                self.assertIn("tools/release_verify.py", document)
        self.assertIn("requirements/release-verification.lock", self.readme)
        self.assertIn("requirements/release-verification.lock", self.reproducibility)

    def test_reproducibility_matrix_covers_every_required_surface_and_boundary(self):
        for phrase in (
            "Canonical run bundle",
            "Measurement-semantic projection",
            "SARIF projection",
            "Duplication JSON",
            "Changed-Code JSON",
            "Hotspots JSON",
            "Semantic equivalence does not imply byte identity",
            "Environment reproducibility does not imply measurement equivalence",
            "absolute workspace/cache/input/output paths",
            "UUID",
            "timestamps",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.reproducibility)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
