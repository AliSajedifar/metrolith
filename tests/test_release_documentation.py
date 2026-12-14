"""Check runnable examples, shipped links and release identities against their sources."""

from __future__ import annotations

import argparse
import re
import shlex
import unittest
from pathlib import Path
from urllib.parse import unquote, urlsplit

import pipeline
from modules.config import ARTIFACT_SCHEMA_VERSION, INVENTORY_SCHEMA_VERSION, PROGRAM_VERSION


ROOT = Path(__file__).resolve().parents[1]
GUIDES = [ROOT / "README.md", ROOT / "examples/README.md", *sorted((ROOT / "docs").glob("*.md"))]
GITHUB_SOURCE = "https://github.com/AliSajedifar/metrolith/blob/main/"


class ReleaseDocumentationTests(unittest.TestCase):
    def test_usage_table_matches_the_root_commands(self):
        parser = pipeline.build_cli()
        subcommands = next(
            action for action in parser._actions if isinstance(action, argparse._SubParsersAction)
        )
        usage = (ROOT / "docs/USAGE.md").read_text(encoding="utf-8")
        rows = re.findall(r"^\| `metrolith ([\w-]+)` \|", usage, re.M)
        self.assertCountEqual(rows, subcommands.choices.keys())

    def test_documented_cli_examples_parse_without_running_commands(self):
        """Parse each distinct invocation once. Never execute commands from Markdown."""
        parser = pipeline.build_cli()
        fences = re.compile(r"^```(?:console|powershell|bash|sh)\n(.*?)^```$", re.M | re.S)
        seen = set()
        for path in GUIDES:
            for block in fences.findall(path.read_text(encoding="utf-8")):
                for line in block.splitlines():
                    if not line.startswith("metrolith ") or line in seen:
                        continue
                    seen.add(line)
                    args = shlex.split(line)[1:]
                    if "--help" in args or "--version" in args:
                        continue  # These actions exit before normal argument validation.
                    with self.subTest(path=path.relative_to(ROOT), command=line):
                        parser.parse_args(args)

    def test_guide_links_resolve_in_their_distribution(self):
        """PyPI has no checkout and the wheel ships examples without the docs tree."""
        for path in [*GUIDES, ROOT / "CHANGELOG.md"]:
            text = path.read_text(encoding="utf-8")
            links = set(re.findall(r"\]\(([^)]+)\)", text))
            if path in (ROOT / "README.md", ROOT / "examples/README.md"):
                self.assertIn(GITHUB_SOURCE + "docs/USAGE.md", links)
            for link in sorted(links):
                if link.startswith("#"):
                    continue
                with self.subTest(document=path.relative_to(ROOT), link=link):
                    if link.startswith(GITHUB_SOURCE):
                        base = ROOT
                        link = link.removeprefix(GITHUB_SOURCE)
                    elif link.startswith("https://"):
                        continue
                    else:
                        self.assertNotEqual(path, ROOT / "README.md", "PyPI needs absolute links")
                        base = path.parent
                    target = (base / unquote(urlsplit(link).path)).resolve()
                    boundary = base if base == ROOT / "examples" else ROOT
                    self.assertTrue(target.is_relative_to(boundary), link)
                    self.assertTrue(target.exists(), link)

    def test_citation_and_usage_match_the_producer(self):
        usage = (ROOT / "docs/USAGE.md").read_text(encoding="utf-8")
        for label, version in (
            ("Metrolith", PROGRAM_VERSION),
            ("Inventory Schema", INVENTORY_SCHEMA_VERSION),
            ("Artifact Schema", ARTIFACT_SCHEMA_VERSION),
        ):
            self.assertIn(f"| {label} | {version} |", usage)
        citation = (ROOT / "CITATION.cff").read_text(encoding="utf-8")
        self.assertRegex(citation, rf'(?m)^version: "{re.escape(PROGRAM_VERSION)}"$')
        changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        if f"## {PROGRAM_VERSION} - unreleased" in changelog:
            self.assertNotIn("date-released:", citation)

    def test_published_releases_retain_their_dates_commits_and_workflow_runs(self):
        changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        publishing = (ROOT / "docs/PYPI_PUBLISHING.md").read_text(encoding="utf-8")
        checklist = (ROOT / "docs/PUBLIC_RELEASE_CHECKLIST.md").read_text(encoding="utf-8")
        for version, date, run, commit in (
            ("4.0.0", "2026-09-13", "34788631105", "0fba1c9d0b57fa16524ca8bb9ac4315430442f95"),
            ("4.0.1", "2026-09-15", "34944902313", "bb04e053ad35d6940779eaf1fd37a23b436c4ed5"),
        ):
            with self.subTest(version=version):
                headings = re.findall(rf"^## {re.escape(version)} - (.+)$", changelog, re.M)
                self.assertEqual(headings, [date])
                for document in (changelog, publishing, checklist):
                    self.assertIn(date, document)
                    self.assertIn(run, document)
                    self.assertIn(commit, document)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
