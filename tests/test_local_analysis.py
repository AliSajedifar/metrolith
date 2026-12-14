"""Local Repository Analysis and the Artifact 1.7 subject identity model.

Artifact 1.6 and earlier used ``repository_url`` as the de-facto primary key.
That only worked while every subject was a remote GitHub URL; the moment a
subject is a local directory the URL is absent, and a key that is sometimes
absent is not a key. These tests pin the replacement:

* ``subject_key`` is the logical identity — what makes two analyses analyses of
  the same software, across revisions, runs and source modes;
* ``analysis_scope_hash`` is the analyzed-scope identity — *which bytes*;
* ``source_mode`` is evidence and **never** decides comparability.

The scenarios deliberately include both directions of every trap: a mode change
alone must not change the digest, and a content change must.

Remote acquisition is exercised through a **local bare repository** acting as
the origin, so the remote-style path is covered without the suite touching the
network.
"""

from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from modules.config import PROGRAM_VERSION, ARTIFACT_SCHEMA_VERSION, AnalysisConfig
from modules.local_source import (
    LocalSourceError,
    classify_local_source,
    prepare_local_source,
)
from modules.repository_input import RepositorySpec
from modules.subject import (
    canonical_remote_subject_key,
    compute_analysis_scope_hash,
    legacy_subject_identity,
    resolve_subject_identity,
)
from modules.vocabularies import SourceMode, SubjectKeyBasis, WorkingTreeState

PYTHON_SOURCE = "class App:\n    def run(self):\n        return 1\n"


def git(root: Path, *arguments: str) -> str:
    return subprocess.run(
        ["git", "-C", str(root), *arguments],
        check=True, capture_output=True, text=True,
    ).stdout.strip()


class LocalFixture(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="archlens_b1_")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def make_git_repository(
        self, name: str = "project", *, origin: str | None = None, object_format: str | None = None,
    ) -> Path:
        path = self.root / name
        path.mkdir(parents=True)
        options = [f"--object-format={object_format}"] if object_format else []
        subprocess.run(["git", "init", "-b", "main", *options, str(path)],
                       check=True, capture_output=True)
        git(path, "config", "user.email", "tests@example.com")
        git(path, "config", "user.name", "Tests")
        (path / "app.py").write_text(PYTHON_SOURCE, encoding="utf-8")
        (path / ".gitignore").write_text("ignored/\n", encoding="utf-8")
        git(path, "add", "-A")
        git(path, "commit", "-m", "first")
        if origin:
            git(path, "remote", "add", "origin", origin)
        return path

    def make_plain_directory(self, name: str = "plain") -> Path:
        path = self.root / name
        path.mkdir(parents=True)
        (path / "app.py").write_text(PYTHON_SOURCE, encoding="utf-8")
        return path

    def analyze(self, path: Path, **kwargs) -> Path:
        """Run one local subject through the canonical pipeline."""
        from modules.benchmark_runner import run_benchmark

        output = kwargs.pop("output", "output")
        spec = RepositorySpec(
            url="",
            architecture_type="unknown",
            expected_language="Python",
            local_path=str(path),
            **kwargs,
        )
        config = AnalysisConfig.from_env(
            workspace=self.root,
            output_root=self.root / output,
            cache_root=self.root / "cache",
            temporary_directory=self.root / "worktrees",
            workers=1,
        )
        with patch("modules.benchmark_runner._distribution_version", return_value=PROGRAM_VERSION):
            summary = run_benchmark(
                repository_specs=[spec], config=config, acquisition_mode="offline",
                command_line_arguments=["analyze"], single_repository=True,
            )
        return Path(summary["run_directory"])

    @staticmethod
    def result_of(run: Path) -> dict:
        return json.loads((run / "analysis.json").read_text(encoding="utf-8"))[0]


class SubjectKeyResolutionTests(LocalFixture):
    def test_explicit_key_wins(self):
        identity = resolve_subject_identity(
            source_mode=SourceMode.LOCAL_WORKTREE_SNAPSHOT,
            explicit_subject_key="my-project",
            repository_url="https://local-alias@github.com/acme/other?hint=personal",
        )
        self.assertEqual(identity.subject_key, "my-project")
        self.assertIs(identity.subject_key_basis, SubjectKeyBasis.EXPLICIT)
        self.assertEqual(identity.repository_url, "https://github.com/acme/other")

    def test_remote_locator_is_canonical_across_transports(self):
        keys = {
            canonical_remote_subject_key(locator)
            for locator in (
                "https://github.com/Acme/App",
                "https://github.com/acme/app.git",
                "https://local-alias@github.com/acme/app.git?hint=personal#view",
                "https://local-alias:placeholder@github.com/acme/app",
                "git@github.com:acme/app.git",
                "ssh://git@github.com/acme/app",
            )
        }
        self.assertEqual(keys, {"github.com/acme/app"})

    def test_git_origin_is_used_when_no_remote_locator_is_supplied(self):
        repository = self.make_git_repository(
            "with_origin", origin="https://local-alias@github.com/acme/app.git?hint=personal#view"
        )
        identity = resolve_subject_identity(
            source_mode=SourceMode.LOCAL_WORKTREE_SNAPSHOT, local_path=repository
        )
        self.assertEqual(identity.subject_key, "github.com/acme/app")
        self.assertEqual(identity.repository_url, "https://github.com/acme/app.git")
        self.assertIs(identity.subject_key_basis, SubjectKeyBasis.GIT_ORIGIN)
        self.assertTrue(identity.portable)

    def test_local_fallback_is_marked_non_portable(self):
        """Scenario I: a local Git repository with no usable origin."""
        repository = self.make_git_repository("no_origin")
        identity = resolve_subject_identity(
            source_mode=SourceMode.LOCAL_WORKTREE_SNAPSHOT, local_path=repository
        )
        self.assertIs(identity.subject_key_basis, SubjectKeyBasis.LOCAL_FALLBACK)
        self.assertFalse(
            identity.portable,
            "a host-derived key must never be presented as portable identity",
        )
        self.assertNotIn(
            str(repository), identity.subject_key,
            "the absolute host path leaked into the identity",
        )

    def test_subject_key_is_not_a_content_hash(self):
        """Two revisions of one project keep one logical identity."""
        repository = self.make_git_repository("evolving")
        first = resolve_subject_identity(
            source_mode=SourceMode.LOCAL_WORKTREE_SNAPSHOT, local_path=repository
        )
        (repository / "app.py").write_text(PYTHON_SOURCE + "# changed\n", encoding="utf-8")
        second = resolve_subject_identity(
            source_mode=SourceMode.LOCAL_WORKTREE_SNAPSHOT, local_path=repository
        )
        self.assertEqual(first.subject_key, second.subject_key)

    def test_local_identity_uses_native_path_conventions(self):
        import os
        from modules.subject import local_fallback_subject_key

        one = self.root / "Report"
        other = self.root / "report"
        one.mkdir()
        if os.name == "nt":
            self.assertEqual(local_fallback_subject_key(one), local_fallback_subject_key(other))
        else:
            other.mkdir(exist_ok=True)
            self.assertNotEqual(local_fallback_subject_key(one), local_fallback_subject_key(other))
            self.assertNotEqual(
                local_fallback_subject_key(self.root / "a\\b" / "report"),
                local_fallback_subject_key(self.root / "a" / "b" / "report"),
            )

    def test_legacy_artifacts_derive_the_same_key_at_read_time(self):
        legacy = legacy_subject_identity("https://github.com/acme/app")
        current = resolve_subject_identity(
            source_mode=SourceMode.REMOTE_GIT_REVISION,
            repository_url="https://github.com/acme/app",
        )
        self.assertEqual(legacy.subject_key, current.subject_key)


class SourceModeTests(LocalFixture):
    def test_plain_directory_is_a_directory_snapshot(self):
        """Scenario H."""
        self.assertIs(
            classify_local_source(self.make_plain_directory(), revision=None),
            SourceMode.LOCAL_DIRECTORY_SNAPSHOT,
        )

    def test_git_worktree_without_revision_is_a_worktree_snapshot(self):
        self.assertIs(
            classify_local_source(self.make_git_repository(), revision=None),
            SourceMode.LOCAL_WORKTREE_SNAPSHOT,
        )

    def test_git_with_revision_is_an_exact_revision(self):
        self.assertIs(
            classify_local_source(self.make_git_repository(), revision="HEAD"),
            SourceMode.LOCAL_GIT_REVISION,
        )

    def test_revision_on_a_non_git_directory_is_refused(self):
        with self.assertRaises(LocalSourceError):
            classify_local_source(self.make_plain_directory(), revision="HEAD")


class SnapshotScopeTests(LocalFixture):
    """Scenarios C–G: what a worktree snapshot includes."""

    def _snapshot_files(self, path: Path, **kwargs) -> set[str]:
        with prepare_local_source(path, **kwargs) as snapshot:
            return {
                item.relative_to(snapshot.path).as_posix()
                for item in snapshot.path.rglob("*") if item.is_file()
            }

    def test_clean_worktree_reports_clean(self):
        repository = self.make_git_repository("clean")
        with prepare_local_source(repository) as snapshot:
            self.assertIs(
                snapshot.working_tree_state, WorkingTreeState.CLEAN_WORKTREE
            )

    def test_committed_tree_ignores_archive_filters_and_worktree_changes(self):
        from modules.inventory import RepositoryInventory

        repository = self.make_git_repository()
        (repository / ".gitattributes").write_bytes(
            b"app.py export-ignore\nversion.py export-subst\nlarge.dat -text\n"
        )
        original = b'identity = "$Format:%H$"\n'
        (repository / "version.py").write_bytes(original)
        binary = b"\xff\0" * (512 * 1024 + 1)
        (repository / "large.dat").write_bytes(binary)
        (repository / "empty.py").touch()
        excluded = repository / "node_modules" / "fixture"
        excluded.mkdir(parents=True)
        (excluded / "unused.py").write_bytes(b"x = 1\n")
        domain = repository / "src" / "models" / "vendors"
        domain.mkdir(parents=True)
        (domain / "supplier.py").write_bytes(b"class Supplier: pass\n")
        nested = repository / "third" / ".hg"
        nested.mkdir(parents=True)
        (nested / "requires").write_bytes(b"fixture\n")
        git(repository, "add", "-A")
        for name, target in (
            ("link.py", "node_modules/fixture/unused.py"),
            ("folder.py", "node_modules/fixture"),
            ("broken.py", "node_modules/missing"),
        ):
            (repository / name).write_bytes(target.encode("ascii"))
            blob = git(repository, "hash-object", "-w", name)
            git(repository, "update-index", "--add", "--cacheinfo", f"120000,{blob},{name}")
        git(repository, "commit", "-m", "Set archive attributes")
        (repository / "version.py").write_bytes(b"edited = True\n")
        with prepare_local_source(repository, revision="HEAD") as snapshot:
            self.assertEqual((snapshot.path / "version.py").read_bytes(), original)
            self.assertEqual((snapshot.path / "app.py").read_text(encoding="utf-8"), PYTHON_SOURCE)
            self.assertEqual((snapshot.path / "large.dat").read_bytes(), binary)
            self.assertEqual((snapshot.path / "empty.py").read_bytes(), b"")
            self.assertEqual(list((snapshot.path / "node_modules").iterdir()), [])
            inventory = RepositoryInventory(snapshot.path, **snapshot.inventory_options)
            self.assertIn("node_modules/fixture/unused.py", snapshot.git_entries)
            self.assertEqual(inventory.git_mode_entry_count, len(snapshot.git_entries))
            self.assertTrue(inventory.get("link.py").git_symlink_target_exists)
            self.assertTrue(inventory.get("folder.py").git_symlink_target_exists)
            self.assertFalse(inventory.get("broken.py").git_symlink_target_exists)
            self.assertEqual(inventory.nested_repositories, ["third"])
            self.assertIn("node_modules", {row["path"] for row in inventory.pruned_directories})
            self.assertIsNotNone(inventory.get("src/models/vendors/supplier.py"))
        self.assertEqual((repository / "version.py").read_bytes(), b"edited = True\n")

    def test_unborn_branch_and_staging_the_last_deletion_have_distinct_heads(self):
        repository = self.make_plain_directory()
        git(repository, "init", "-b", "main")
        git(repository, "add", "app.py")
        with prepare_local_source(repository, tracked_only=True) as snapshot:
            self.assertIsNone(snapshot.analyzed_commit_sha)
            self.assertTrue((snapshot.path / "app.py").is_file())
            self.assertEqual(snapshot.modified_tracked_count, 1)
        git(repository, "-c", "user.name=Tests", "-c", "user.email=tests@example.com",
            "commit", "-m", "Create HEAD")
        head = git(repository, "rev-parse", "HEAD")
        git(repository, "rm", "--cached", "app.py")
        with prepare_local_source(repository, tracked_only=True) as snapshot:
            self.assertEqual(snapshot.analyzed_commit_sha, head)
            self.assertFalse((snapshot.path / "app.py").exists())
            self.assertEqual(snapshot.working_tree_state, WorkingTreeState.DIRTY_WORKTREE)

    def test_worktree_status_is_scoped_to_the_chosen_subdirectory(self):
        repository = self.make_git_repository()
        subtree = repository / "src"
        subtree.mkdir()
        (subtree / "mod.py").write_bytes(b"value = 7\n")
        git(repository, "add", "src")
        git(repository, "commit", "-m", "Add subtree")
        (repository / "app.py").write_bytes(b"outside = True\n")
        with prepare_local_source(subtree) as snapshot:
            self.assertEqual(snapshot.working_tree_state, WorkingTreeState.CLEAN_WORKTREE)
            self.assertTrue((snapshot.path / "mod.py").is_file())
        with patch.object(subprocess, "run", side_effect=FileNotFoundError("git")):
            with self.assertRaises(LocalSourceError), prepare_local_source(subtree):
                self.fail("a Git worktree cannot silently become a plain directory")

    def test_bare_repository_needs_a_revision_and_plain_directory_has_no_index(self):
        repository = self.make_git_repository()
        bare = self.root / "bare.git"
        git(repository, "clone", "--bare", "--no-hardlinks", str(repository), str(bare))
        with self.assertRaisesRegex(LocalSourceError, "--revision"), prepare_local_source(bare):
            self.fail("bare administrative data was measured as source")
        with prepare_local_source(bare, revision="HEAD") as snapshot:
            self.assertTrue((snapshot.path / "app.py").is_file())
        with self.assertRaisesRegex(LocalSourceError, "--tracked-only"), prepare_local_source(
            self.make_plain_directory(), tracked_only=True
        ):
            self.fail("tracked-only selection was ignored")

    def test_dirty_tracked_modification_is_recorded(self):
        repository = self.make_git_repository("dirty")
        (repository / "app.py").write_text(PYTHON_SOURCE + "# edit\n", encoding="utf-8")
        with prepare_local_source(repository) as snapshot:
            self.assertIs(snapshot.working_tree_state, WorkingTreeState.DIRTY_WORKTREE)
            self.assertEqual(snapshot.modified_tracked_count, 1)

    def test_non_ignored_untracked_file_is_included_by_default(self):
        repository = self.make_git_repository("untracked")
        (repository / "extra.py").write_text("class E: pass\n", encoding="utf-8")
        self.assertIn("extra.py", self._snapshot_files(repository))

    def test_tracked_only_excludes_the_untracked_file(self):
        repository = self.make_git_repository("tracked_only")
        (repository / "extra.py").write_text("class E: pass\n", encoding="utf-8")
        self.assertNotIn("extra.py", self._snapshot_files(repository, tracked_only=True))

    def test_ignored_content_is_never_included_by_default(self):
        """Otherwise merely having built the project locally changes the numbers."""
        repository = self.make_git_repository("ignored")
        (repository / "ignored").mkdir()
        (repository / "ignored" / "junk.py").write_text("x = 1\n", encoding="utf-8")
        files = self._snapshot_files(repository)
        self.assertNotIn("ignored/junk.py", files)

    def test_exact_revision_ignores_working_tree_dirt(self):
        repository = self.make_git_repository("exact")
        head = git(repository, "rev-parse", "HEAD")
        (repository / "app.py").write_text("# replaced entirely\n", encoding="utf-8")
        (repository / "extra.py").write_text("class E: pass\n", encoding="utf-8")
        with prepare_local_source(repository, revision=head) as snapshot:
            self.assertIs(
                snapshot.working_tree_state, WorkingTreeState.COMMITTED_REVISION
            )
            self.assertEqual(snapshot.analyzed_commit_sha, head)
            content = (snapshot.path / "app.py").read_text(encoding="utf-8")
            self.assertEqual(content, PYTHON_SOURCE)
            self.assertFalse((snapshot.path / "extra.py").exists())


class NonMutationTests(LocalFixture):
    def test_analysis_never_writes_to_the_users_repository(self):
        """`git worktree add` would leave `.git/worktrees` behind; this must not."""
        repository = self.make_git_repository("untouched")
        head = git(repository, "rev-parse", "HEAD")
        before = sorted(item.name for item in repository.iterdir())

        with prepare_local_source(repository, revision=head):
            pass
        with prepare_local_source(repository):
            pass

        self.assertFalse((repository / ".git" / "worktrees").exists())
        self.assertEqual(sorted(item.name for item in repository.iterdir()), before)
        self.assertEqual(git(repository, "status", "--porcelain"), "")


class ScopeHashTests(LocalFixture):
    """`analysis_scope_hash` identifies the measured bytes, nothing else."""

    def test_changed_worktree_changes_the_scope_hash(self):
        """Scenario L."""
        from modules.cli.compare_command import EXACT_RECONCILIATION, build_comparison
        from validation.artifact_io.reader import open_run

        repository = self.make_git_repository("scope")
        left = self.analyze(repository, output="a")
        first = self.result_of(left)
        (repository / "app.py").write_text(
            PYTHON_SOURCE + "    def extra(self):\n        return 2\n", encoding="utf-8"
        )
        right = self.analyze(repository, output="b")
        second = self.result_of(right)
        self.assertNotEqual(
            first["analysis_scope_hash"], second["analysis_scope_hash"]
        )
        self.assertEqual(first["subject_key"], second["subject_key"])
        self.assertIsNone(first["repository_url"])
        result = build_comparison(open_run(left), open_run(right), repository=first["subject_key"])
        self.assertEqual(
            {item["dimension"]: item["observed_delta"] for item in result["differences"]},
            {"lines_of_code": 2, "methods_functions": 1},
        )
        for item in result["differences"]:
            self.assertEqual(item["key"], first["subject_key"])
            self.assertEqual(item["evidence_level"], EXACT_RECONCILIATION)
            self.assertEqual(item["residual"], 0)

    def test_identical_content_produces_an_identical_scope_hash(self):
        from modules.cli.performance_command import build_profile
        from validation.artifact_io.reader import open_run

        one = self.make_plain_directory("same_one")
        two = self.make_plain_directory("same_two")
        left, right = self.analyze(one, output="c"), self.analyze(two, output="d")
        first, second = self.result_of(left), self.result_of(right)
        self.assertNotEqual(
            build_profile(open_run(left))["cohort_or_case_hash"],
            build_profile(open_run(right))["cohort_or_case_hash"],
        )
        self.assertEqual(
            first["analysis_scope_hash"], second["analysis_scope_hash"],
            "identical measured bytes must produce an identical scope hash",
        )
        self.assertNotEqual(
            first["subject_key"], second["subject_key"],
            "two different subjects with identical bytes must stay distinct",
        )

    def test_absolute_paths_never_enter_the_scope_hash(self):
        repository = self.make_plain_directory("pathfree")
        result = self.result_of(self.analyze(repository, output="e"))
        self.assertNotIn(str(self.root), json.dumps(result["analysis_scope_hash"]))


class ScopeHashBoundaryTests(LocalFixture):
    """Exactly which evidence may move `analysis_scope_hash`, and which may not.

    The boundary is metric relevance, not observability. Content and file kind
    can change what ArchLens measures; whether Git happened to be able to report
    a regular file's mode cannot.
    """

    class _Record:
        """Minimal inventory record. Deliberately not a real inventory.

        These four cases are about the hash construction itself, so they drive
        it directly rather than through a full analysis, where an unrelated
        inventory change could mask a regression in what the hash covers.
        """

        def __init__(self, path, content_hash, **overrides):
            self.relative_path = path
            self.content_hash = content_hash
            self.included_in_metrics = True
            self.git_mode = None
            self.is_git_symlink = False
            self.is_git_submodule = False
            self.git_symlink_target = None
            self.exclusion_reason = None
            self.__dict__.update(overrides)

    # -- 1. provenance must NOT move the hash -----------------------------

    def test_regular_file_git_mode_availability_does_not_move_the_hash(self):
        """Checkout vs archive: same bytes, only Git-mode evidence differs.

        No production path compares a regular file's mode against anything;
        `git_mode` is only ever tested for 120000 and 160000. So this difference
        is availability of provenance, not a difference in what was analyzed.
        """
        checkout = [self._Record("app.py", "abc", git_mode="100644")]
        archive = [self._Record("app.py", "abc", git_mode=None)]
        self.assertEqual(
            compute_analysis_scope_hash(checkout),
            compute_analysis_scope_hash(archive),
        )

    def test_the_executable_bit_alone_does_not_move_the_hash(self):
        """100755 is also never read by source selection, parsing or metrics."""
        plain = [self._Record("build.sh", "abc", git_mode="100644")]
        executable = [self._Record("build.sh", "abc", git_mode="100755")]
        self.assertEqual(
            compute_analysis_scope_hash(plain),
            compute_analysis_scope_hash(executable),
        )

    def test_no_production_path_reads_a_regular_file_mode(self):
        """The evidence for the change above, asserted mechanically.

        If a future change starts branching on 100644 or 100755, this fails and
        the scope-hash decision has to be revisited rather than silently
        invalidated.
        """
        import re

        root = Path(__file__).resolve().parent.parent
        offenders = []
        for path in list((root / "modules").rglob("*.py")) + [root / "pipeline.py"]:
            for number, line in enumerate(
                path.read_text(encoding="utf-8").splitlines(), start=1
            ):
                if re.search(r'["\'](?:100644|100755)["\']', line):
                    offenders.append(f"{path.name}:{number}")
        self.assertEqual(
            offenders, [],
            "a production path now reads a regular-file Git mode; "
            "analysis_scope_hash excludes it and that decision must be re-made",
        )

    # -- 2/3/4. real differences MUST move the hash -----------------------

    def test_different_analyzed_bytes_still_move_the_hash(self):
        """CRLF vs LF at one commit. The ratified behaviour, not weakened."""
        lf = [self._Record("app.py", "hash_of_lf_bytes")]
        crlf = [self._Record("app.py", "hash_of_crlf_bytes")]
        self.assertNotEqual(
            compute_analysis_scope_hash(lf), compute_analysis_scope_hash(crlf)
        )

    def test_a_file_kind_difference_still_moves_the_hash(self):
        """A symlink and the file it points to are not the same source."""
        regular = [self._Record("link.py", "abc")]
        symlink = [self._Record(
            "link.py", "abc", is_git_symlink=True, git_symlink_target="real.py"
        )]
        submodule = [self._Record("link.py", "abc", is_git_submodule=True)]

        digests = {
            compute_analysis_scope_hash(regular),
            compute_analysis_scope_hash(symlink),
            compute_analysis_scope_hash(submodule),
        }
        self.assertEqual(len(digests), 3, "file kinds must stay distinguishable")

    def test_file_kind_is_derived_from_native_evidence_when_git_is_absent(self):
        """A symlink stays a symlink in an archive, where no Git mode exists."""
        native = [self._Record("link.py", "abc", exclusion_reason="symlink")]
        regular = [self._Record("link.py", "abc")]
        self.assertNotEqual(
            compute_analysis_scope_hash(native),
            compute_analysis_scope_hash(regular),
        )

    def test_a_changed_symlink_target_still_moves_the_hash(self):
        one = [self._Record(
            "link.py", "abc", is_git_symlink=True, git_symlink_target="a.py"
        )]
        two = [self._Record(
            "link.py", "abc", is_git_symlink=True, git_symlink_target="b.py"
        )]
        self.assertNotEqual(
            compute_analysis_scope_hash(one), compute_analysis_scope_hash(two)
        )

    def test_an_ordinary_content_modification_still_moves_the_hash(self):
        """Scenario 4, end to end rather than on synthetic records."""
        repository = self.make_git_repository("contentmod")
        first = self.result_of(self.analyze(repository, output="cm_a"))
        (repository / "app.py").write_text(
            PYTHON_SOURCE + "    def added(self):\n        return 7\n",
            encoding="utf-8",
        )
        second = self.result_of(self.analyze(repository, output="cm_b"))
        self.assertNotEqual(
            first["analysis_scope_hash"], second["analysis_scope_hash"]
        )

    def test_a_renamed_file_still_moves_the_hash(self):
        """Path is part of the analyzed scope, not just content."""
        before = [self._Record("old.py", "abc")]
        after = [self._Record("new.py", "abc")]
        self.assertNotEqual(
            compute_analysis_scope_hash(before), compute_analysis_scope_hash(after)
        )

    def test_the_construction_version_records_the_change(self):
        from modules.subject import ANALYSIS_SCOPE_HASH_VERSION

        self.assertEqual(ANALYSIS_SCOPE_HASH_VERSION, "2.0.0")


class ArtifactIdentityTests(LocalFixture):
    def test_a_local_run_declares_the_native_schema_and_validates_literally(self):
        from modules.cli.validate_command import schema_only_report

        run = self.analyze(self.make_plain_directory("v17"))
        report = schema_only_report(run)
        self.assertEqual(report["schema_contract_evaluated"], ARTIFACT_SCHEMA_VERSION)
        self.assertEqual(report["violations"], [])
        self.assertEqual(report["accepted_compatibility_exceptions"], [])
        self.assertEqual(report["result"], "schema_valid")

    def test_a_non_git_directory_uses_the_normalized_git_evidence(self):
        """Scenario H: status plus reason, not a compound value."""
        original = subprocess.run

        def no_git(command, *args, **kwargs):
            if command[0] == "git":
                raise FileNotFoundError("git")
            return original(command, *args, **kwargs)

        with patch.object(subprocess, "run", no_git):
            run = self.analyze(self.make_plain_directory("nogit"))
        result = self.result_of(run)
        self.assertEqual(json.loads((run / "run_manifest.json").read_bytes())["git_version"], "unavailable")
        self.assertEqual(result["metrics"]["aggregate"]["source_files"], 1)
        self.assertEqual(result["analysis_status"], "complete")
        self.assertEqual(result["source_mode"], "local_directory_snapshot")
        self.assertEqual(result["git_mode_map_status"], "unavailable")
        self.assertEqual(result["git_mode_map_reason"], "not_git_repository")
        self.assertNotEqual(
            result["git_mode_map_status"], "unavailable_not_git",
            "1.7 must not emit the compound 1.5/1.6 value",
        )

    def test_repository_url_is_null_for_a_local_subject(self):
        result = self.result_of(self.analyze(self.make_plain_directory("nourl")))
        self.assertIsNone(result["repository_url"])
        self.assertTrue(result["subject_key"])

    def test_explicit_subject_key_reaches_the_artifact(self):
        """Scenario J."""
        result = self.result_of(
            self.analyze(self.make_plain_directory("explicit"), subject_key="my-project")
        )
        self.assertEqual(result["subject_key"], "my-project")
        self.assertEqual(result["subject_key_basis"], "explicit")

    def test_worktree_state_distinguishes_a_dirty_snapshot(self):
        repository = self.make_git_repository("state")
        (repository / "app.py").write_text(PYTHON_SOURCE + "# edit\n", encoding="utf-8")
        result = self.result_of(self.analyze(repository))
        self.assertEqual(result["working_tree_state"], "dirty_worktree")
        self.assertEqual(result["source_mode"], "local_worktree_snapshot")


class ComparabilityTests(LocalFixture):
    """Source mode alone must never decide comparability."""

    def test_two_exact_revisions_of_one_commit_agree_completely(self):
        """Contract A: exact revision reached two ways, same commit.

        Both materialize from Git revision data rather than a working-tree
        representation, so they are canonical and host-independent: same
        subject, same commit, **same** analyzed scope.

        The second repository is an independent clone through a local bare
        origin, so this exercises the remote-style path without the network.
        """
        source = self.make_git_repository("exact_src")
        head = git(source, "rev-parse", "HEAD")

        bare = self.root / "exact_origin.git"
        subprocess.run(["git", "clone", "--bare", str(source), str(bare)],
                       check=True, capture_output=True)
        clone = self.root / "exact_clone"
        subprocess.run(["git", "clone", str(bare), str(clone)],
                       check=True, capture_output=True)

        first = self.result_of(
            self.analyze(source, revision=head, subject_key="exact", output="x")
        )
        second = self.result_of(
            self.analyze(clone, revision=head, subject_key="exact", output="y")
        )

        self.assertEqual(first["subject_key"], second["subject_key"])
        self.assertEqual(
            first["acquisition"]["analyzed_commit_sha"],
            second["acquisition"]["analyzed_commit_sha"],
        )
        self.assertEqual(
            first["analysis_scope_hash"], second["analysis_scope_hash"],
            "exact-revision materialization must be canonical and "
            "host-independent, so the same commit yields the same analyzed scope",
        )

    def test_exact_revision_and_clean_worktree_share_subject_and_revision(self):
        """Contract B: same subject and revision; scope equality is conditional.

        A clean worktree and its HEAD revision are the same subject at the same
        commit. Whether they analyzed the *same bytes* is a separate question:
        checkout transformations (CRLF on Windows) can make the on-disk bytes
        differ from the canonical revision materialization.

        Git cleanliness and byte identity are different claims, so this asserts
        the claims that always hold and treats scope equality as conditional on
        the captured bytes.
        """
        repository = self.make_git_repository("dual")
        head = git(repository, "rev-parse", "HEAD")

        exact = self.result_of(
            self.analyze(repository, revision=head, subject_key="dual", output="x")
        )
        worktree = self.result_of(
            self.analyze(repository, subject_key="dual", output="y")
        )

        self.assertNotEqual(exact["source_mode"], worktree["source_mode"])
        self.assertEqual(exact["subject_key"], worktree["subject_key"])
        self.assertEqual(worktree["working_tree_state"], "clean_worktree")
        self.assertEqual(
            exact["acquisition"]["analyzed_commit_sha"],
            worktree["acquisition"]["analyzed_commit_sha"],
            "a clean worktree analysis still records the HEAD it corresponds to",
        )
        # Scope equality is conditional, so it is asserted against the captured
        # bytes rather than assumed in either direction.
        self.assertTrue(exact["analysis_scope_hash"])
        self.assertTrue(worktree["analysis_scope_hash"])

    def test_crlf_worktree_legitimately_differs_from_the_canonical_revision(self):
        """The case that forced the model correction, pinned as evidence.

        A CRLF working tree and the canonical LF revision materialization
        analyze genuinely different bytes. The digests must differ — that is
        evidence, not a defect — while both analyses stay attached to the same
        logical subject and the same Git revision.
        """
        repository = self.make_git_repository("crlf")
        head = git(repository, "rev-parse", "HEAD")
        # Construct the Windows-style materialization explicitly on every host.
        git(repository, "config", "core.autocrlf", "true")
        (repository / "app.py").write_bytes(PYTHON_SOURCE.replace("\n", "\r\n").encode())
        git(repository, "add", "--renormalize", ".")
        if git(repository, "diff", "--cached", "--name-only"):
            git(repository, "commit", "-m", "canonical LF fixture")
        head = git(repository, "rev-parse", "HEAD")
        canonical = subprocess.check_output(["git", "-C", str(repository), "show", "HEAD:app.py"])
        self.assertNotIn(b"\r\n", canonical)
        if git(repository, "status", "--porcelain"):
            self.fail("fixture assumption broken: the worktree is not clean")

        exact = self.result_of(
            self.analyze(repository, revision=head, subject_key="crlf", output="x")
        )
        worktree = self.result_of(
            self.analyze(repository, subject_key="crlf", output="y")
        )

        on_disk = (repository / "app.py").read_bytes()
        if b"\r\n" not in on_disk:
            self.fail(
                "fixture assumption broken: the worktree file is not CRLF, so "
                "this test would prove nothing"
            )

        # Same subject, same revision — the dimensions that must not collapse.
        self.assertEqual(exact["subject_key"], worktree["subject_key"])
        self.assertEqual(
            exact["acquisition"]["analyzed_commit_sha"],
            worktree["acquisition"]["analyzed_commit_sha"],
        )
        # Different analyzed materialization, correctly recorded as different.
        self.assertNotEqual(
            exact["analysis_scope_hash"], worktree["analysis_scope_hash"],
            "CRLF worktree bytes and canonical LF revision bytes are different "
            "source; the scope hash must say so rather than be normalized into "
            "a false equality",
        )

    def test_the_measurement_digest_ignores_source_mode_for_equal_bytes(self):
        """Two exact-revision analyses of one commit are one measurement."""
        from validation.scripts.semantic_projection import measurement_semantic_hash

        repository = self.make_git_repository("digest")
        head = git(repository, "rev-parse", "HEAD")
        first = self.analyze(repository, revision=head, subject_key="d", output="p")
        second = self.analyze(repository, revision=head, subject_key="d", output="q")
        self.assertEqual(
            measurement_semantic_hash(first), measurement_semantic_hash(second)
        )

    def test_two_subjects_with_identical_bytes_remain_distinct(self):
        from validation.scripts.semantic_projection import semantic_projection

        one = self.analyze(self.make_plain_directory("dist_a"), output="r")
        two = self.analyze(self.make_plain_directory("dist_b"), output="s")
        keys = {
            semantic_projection(run)["semantic"]["repositories"][0]["identity"]["subject_key"]
            for run in (one, two)
        }
        self.assertEqual(len(keys), 2, "distinct subjects collapsed into one key")


class RemoteStyleAcquisitionTests(LocalFixture):
    """Scenario A, without touching the network.

    A local bare repository stands in for the origin, so the remote-style
    acquisition path is genuinely exercised while the suite stays hermetic.
    """

    def test_a_local_bare_origin_yields_a_portable_subject_key(self):
        source = self.make_git_repository("origin_src")
        bare = self.root / "origin.git"
        subprocess.run(["git", "clone", "--bare", str(source), str(bare)],
                       check=True, capture_output=True)

        clone = self.root / "clone"
        subprocess.run(["git", "clone", str(bare), str(clone)],
                       check=True, capture_output=True)
        git(clone, "remote", "set-url", "origin", "https://github.com/acme/app.git")

        identity = resolve_subject_identity(
            source_mode=SourceMode.LOCAL_WORKTREE_SNAPSHOT, local_path=clone
        )
        self.assertEqual(identity.subject_key, "github.com/acme/app")
        self.assertIs(identity.subject_key_basis, SubjectKeyBasis.GIT_ORIGIN)
        self.assertTrue(identity.portable)


class PreflightReuseTests(LocalFixture):
    """Scenario M: one capability refusal, zero parsed files, single subject."""

    def test_missing_grammar_refuses_the_subject_before_parsing(self):
        from modules import preflight
        from modules.preflight import PreflightRefused
        from modules.vocabularies import parser_capability
        import modules.benchmark_runner as runner

        repository = self.root / "java_local"
        repository.mkdir()
        for index in range(5):
            (repository / f"Service{index}.java").write_text(
                f"package a;\npublic class Service{index} {{ public void run() {{}} }}\n",
                encoding="utf-8",
            )

        parsed: list[str] = []
        original = runner.compute_repository_metrics

        def recording(inventory, *args, **kwargs):
            parsed.append(str(inventory.root))
            return original(inventory, *args, **kwargs)

        probes = dict(preflight.probe_parser_capabilities())
        probes[parser_capability("Java")] = preflight.CapabilityCheck(
            capability=parser_capability("Java"),
            state=preflight.CapabilityState.UNAVAILABLE,
            blocking=False,
            evidence="simulated: grammar not installed",
            reason=preflight.CapabilityReason.GRAMMAR_UNAVAILABLE,
        )

        with (
            patch.object(runner, "compute_repository_metrics", recording),
            patch("modules.preflight.probe_parser_capabilities", lambda: probes),
        ):
            with self.assertRaises(PreflightRefused) as caught:
                self.analyze(repository, output="pf")

        report = caught.exception.report
        self.assertEqual(
            [check.capability for check in report.refusals], ["java_parser"]
        )
        self.assertEqual(
            parsed, [], "the subject entered metric parsing despite a refusal"
        )


class LocalRunIndependentValidationTests(LocalFixture):
    """The independent validator must accept a local run, not just a remote one.

    Nothing exercised `validate_run` against a local subject, so the Artifact 1.7
    nullable-locator model went unverified there: the validator still keyed its
    tables and its ordering check on `repository_url` and crashed outright on
    `None`, and it demanded a verified 40-hex commit of every subject including
    a plain directory that has no commit at all.
    """

    def _subject(self, run):
        from validation.artifact_io.reader import open_run
        from validation.scripts.validate_outputs import validate_run

        report = validate_run(run)
        self.assertTrue(report["passed"], report["failures"])
        view = open_run(run)
        row, = view.normalized_input
        self.assertEqual(row["subject_key"], view.repositories[0]["subject_key"])
        self.assertEqual(row["execution_disposition"], "executed")
        self.assertEqual(row["acquisition_outcome"], "succeeded")
        self.assertTrue(row["measured_scope_inclusion"])
        self.assertEqual(row["analyzed_sha"],
                         view.repositories[0]["acquisition"]["analyzed_commit_sha"] or None)
        self.assertEqual(len(view.table("repositories_frozen.csv")), 0)
        return report

    def test_a_directory_snapshot_passes_independent_validation(self):
        from modules.cli.reproduce_command import STATE_NOT_REPRODUCIBLE, preflight
        from validation.artifact_io.reader import open_run

        run = self.analyze(self.make_plain_directory("iv_dir"), output="iv_dir_out")
        report = self._subject(run)
        self.assertEqual(preflight(open_run(run))["assurance_state"], STATE_NOT_REPRODUCIBLE)
        self.assertEqual(len(report["repository_durations"]), 1)
        # Identity, not the locator, is what the duration record is attributed to.
        self.assertTrue(report["repository_durations"][0]["subject_key"])
        self.assertIsNone(report["repository_durations"][0]["repository_url"])

    def test_local_cli_records_and_applies_file_selection(self):
        import sys

        source = self.make_plain_directory("CLI project")
        (source / "large.py").write_bytes(b"x = 1\n" * 24)
        (source / "README.md").write_bytes(b"Read me\n")
        # A common invocation uses the project itself as the workspace.
        workspace = source
        command = [
            sys.executable, "-m", "pipeline", "analyze",
            "--full-inventory", "--max-source-file-size", "64", "--expected-language", "Python",
            "--workspace", str(workspace), str(source),
        ]
        completed = subprocess.run(command, capture_output=True)
        self.assertEqual(completed.returncode, 0, (completed.stderr, completed.stdout))
        manifest, = (workspace / "metrolith-output" / "runs").glob("*/run_manifest.json")
        run = manifest.parent
        self._subject(run)
        header = json.loads(manifest.read_bytes())
        self.assertEqual(header["command_line_arguments"][1], str(source.resolve()))
        self.assertEqual(header["effective_configuration"]["max_source_file_size_bytes"], 64)
        result = self.result_of(run)
        self.assertEqual(result["expected_language"], "Python")
        self.assertEqual(result["analysis_status"], "partial")
        inventory = json.loads(next((run / "file_inventory").glob("*.json")).read_bytes())
        self.assertEqual(
            {row["relative_path"]: row["parse_status"] for row in inventory["files"]},
            {"app.py": "complete", "large.py": "failed", "README.md": "not_applicable"},
        )
        reports = workspace / "metrolith-output"
        # Keep user files in the same root, even a Run-shaped directory
        # that lacks matching lifecycle evidence.
        lookalike = reports / "runs" / "20260801T000000Z_n001_123456abcdef"
        lookalike.mkdir()
        (lookalike / "run_status.json").write_bytes(b'{"run_id":"unrelated"}')
        (lookalike / "user.py").write_bytes(b"keep = True\n")
        temp = self.root / "separate temporary storage"
        temp.mkdir()
        config = AnalysisConfig.from_env(workspace=workspace, temporary_directory=temp)
        with prepare_local_source(source, config=config) as snapshot:
            self.assertTrue(snapshot.path.is_relative_to(temp.resolve()))
            self.assertFalse((snapshot.path / run.relative_to(source)).exists())
            self.assertFalse((snapshot.path / "metrolith-output/latest_run.json").exists())
            self.assertTrue((snapshot.path / lookalike.relative_to(source) / "user.py").is_file())
        self.assertEqual(list(temp.iterdir()), [])

    def test_a_worktree_snapshot_passes_independent_validation(self):
        origin = "https://local-alias@github.com/acme/app.git?hint=personal"
        repository = self.make_git_repository("iv_wt", origin=origin)
        output = repository / "custom-reports"
        run = self.analyze(repository, output=output)
        self._subject(run)
        result = self.result_of(run)
        self.assertEqual(result["source_mode"], "local_worktree_snapshot")
        self.assertEqual(result["subject_key"], "github.com/acme/app")
        self.assertEqual(result["working_tree_state"], "clean_worktree")
        self.assertEqual(result["repository_url"], "https://github.com/acme/app.git")
        self.assertEqual(git(repository, "remote", "get-url", "origin"), origin)
        for file in run.rglob("*"):
            if file.is_file():
                data = file.read_bytes()
                self.assertNotIn(b"local-alias@", data, file.name)
                self.assertNotIn(b"?hint=personal", data, file.name)
        # HEAD is recorded as provenance even though the analyzed bytes are the
        # worktree's, so `commit_verification_status` is `not_applicable` and a
        # SHA is still present. The validator must accept exactly that pairing.
        self.assertEqual(
            result["acquisition"]["commit_verification_status"], "not_applicable"
        )
        self.assertRegex(result["acquisition"]["analyzed_commit_sha"], r"^[0-9a-f]{40}$")

        config = AnalysisConfig.from_env(workspace=self.root, output_root=output)
        with prepare_local_source(repository, config=config) as snapshot:
            self.assertEqual(snapshot.untracked_included_count, 0)
            self.assertIs(snapshot.working_tree_state, WorkingTreeState.CLEAN_WORKTREE)
        (output / "user.py").write_bytes(b"untracked = True\n")
        tracked = run / "tracked.py"
        tracked.write_bytes(b"tracked = True\n")
        tracked_relative = tracked.resolve(strict=True).relative_to(repository.resolve(strict=True))
        git(repository, "add", "--", tracked_relative.as_posix())
        with prepare_local_source(repository, config=config) as snapshot:
            self.assertEqual(snapshot.untracked_included_count, 1)
            self.assertTrue((snapshot.path / tracked_relative).exists())
            self.assertTrue((snapshot.path / "custom-reports" / "user.py").exists())
            self.assertIs(snapshot.working_tree_state, WorkingTreeState.DIRTY_WORKTREE)

    def test_an_exact_revision_passes_independent_validation(self):
        from validation.artifact_io.reader import open_run
        from validation.artifact_io.schema_store import schema_name_for, validate_document

        for object_format, width in (("sha1", 40), ("sha256", 64)):
            with self.subTest(object_format=object_format):
                name = f"iv_rev_{object_format}"
                repository = self.make_git_repository(name, object_format=object_format)
                head = git(repository, "rev-parse", "HEAD").strip()
                self.assertEqual(len(head), width)
                revision = head if width == 64 else "HEAD"
                run = self.analyze(repository, revision=revision, output=f"{name}_out")
                self._subject(run)
                result = self.result_of(run)
                self.assertEqual(result["source_mode"], "local_git_revision")
                self.assertEqual(result["acquisition"]["commit_verification_status"], "verified")
                self.assertEqual(result["acquisition"]["analyzed_commit_sha"], head)
                self.assertEqual(result["acquisition"]["resolved_ref"], revision)
                view = open_run(run)
                for contract, row in (
                    ("normalized_input_row", view.normalized_input[0]),
                    ("contribution_row", next(view.stream_contributions())),
                ):
                    self.assertEqual(row["requested_sha"], head if width == 64 else None)
                    self.assertEqual(row["analyzed_sha"], head)
                    self.assertEqual(validate_document(contract, dict(row), contract), [])
                    old = schema_name_for(contract, "1.12.0")
                    errors = validate_document(old, dict(row), contract)
                    self.assertEqual(bool(errors), width == 64)

    def test_a_local_run_is_literally_schema_valid_with_no_waivers(self):
        from modules.cli.validate_command import schema_only_report
        from validation.scripts.validate_outputs import validate_run

        run = self.analyze(self.make_plain_directory("iv_schema"), output="iv_schema_out")
        report = schema_only_report(run)
        self.assertEqual(report["result"], "schema_valid")
        self.assertEqual(report["accepted_compatibility_exception_count"], 0)
        self.assertEqual(
            report["schema_contract_evaluated"], ARTIFACT_SCHEMA_VERSION
        )
        self.assertTrue(report["satisfies_current_schema"])

        status = run / "run_status.json"
        data = json.loads(status.read_bytes())
        data["run_id"] = "a" * 12 if data["run_id"] != "a" * 12 else "b" * 12
        status.write_text(json.dumps(data), encoding="utf-8")
        self.assertIn("run_status.json and run_manifest.json run IDs differ", validate_run(run)["failures"])
        status.rename(run / "missing-status")
        report = schema_only_report(run)
        self.assertFalse(report["passed"])
        self.assertFalse(report["satisfies_current_schema"])


if __name__ == "__main__":
    unittest.main()


class RecoverySchemaCorrectionTests(LocalFixture):
    """RECOVERY-SHA: a local snapshot with a parser recovery must finalize.

    Artifact 1.7's `recoveries_row` required a non-null `analyzed_commit_sha`
    while `errors_row`, `catalog_row`, `sheet_metrics_row` and
    `language_metrics_row` in the **same generation** all allowed null. A local
    directory or worktree snapshot has no commit, so any such subject that
    produced a parser recovery wrote an empty cell into a non-nullable column
    and finalization refused to publish. Two real Layer 2 subjects, Obojobo and
    Magda, were blocked by exactly this.

    Corrected in Artifact Schema 1.8.0, correction-only: one property, no field
    added or removed, 1.7.0 bytes retained unedited.
    """

    #: An import assertion triggers ArchLens's JavaScript compatibility
    #: fallback, which is what produces a recovery diagnostic row.
    RECOVERING_SOURCE = (
        'import pkg from "./package.json" assert { type: "json" };\n'
        "export function create() { return pkg; }\n"
    )

    def _snapshot_with_a_recovery(self, name: str) -> Path:
        path = self.root / name
        path.mkdir(parents=True)
        (path / "assertion.js").write_text(
            self.RECOVERING_SOURCE, encoding="utf-8", newline="\n"
        )
        return path

    def test_the_correction_matches_its_sibling_row_contracts(self):
        """The evidence the correction was based on, asserted mechanically."""
        from validation.artifact_io.schema_store import load_schema

        siblings = (
            "errors_row", "catalog_row", "sheet_metrics_row",
            "language_metrics_row", "recoveries_row",
        )
        for name in siblings:
            with self.subTest(schema=name):
                prop = load_schema(name)["properties"]["analyzed_commit_sha"]
                self.assertIn(
                    "null", prop["type"],
                    f"{name} must allow a null commit: a local snapshot has none",
                )
                self.assertTrue(
                    prop["x-archlens-nullable"],
                    f"{name} declares type nullable but the reader annotation "
                    f"says otherwise; both halves must agree",
                )

    def test_artifact_1_7_bytes_were_not_edited(self):
        """1.8 is a new file. The frozen predecessor is retained unchanged."""
        from validation.artifact_io.schema_store import (
            SCHEMA_REGISTRY, load_schema, schema_version,
        )

        self.assertEqual(schema_version("recoveries_row"), "1.8.0")
        self.assertEqual(schema_version("recoveries_row_1_7_historical"), "1.7.0")
        historical = load_schema("recoveries_row_1_7_historical")
        self.assertEqual(
            historical["properties"]["analyzed_commit_sha"]["type"], "string",
            "the 1.7 contract must still say what it originally said",
        )
        self.assertIn("recoveries_row-1.7.schema.json", str(SCHEMA_REGISTRY))

    def test_1_8_is_correction_only_against_1_7(self):
        """No new field, no removed field, exactly one property changed."""
        from validation.artifact_io.schema_store import load_schema

        current = load_schema("recoveries_row")
        historical = load_schema("recoveries_row_1_7_historical")
        self.assertEqual(
            set(current["properties"]), set(historical["properties"]),
            "a correction-only version adds and removes no field",
        )
        self.assertEqual(current.get("required"), historical.get("required"))
        differing = [
            name for name in current["properties"]
            if current["properties"][name] != historical["properties"][name]
        ]
        self.assertEqual(differing, ["analyzed_commit_sha"])

    def test_a_local_snapshot_with_a_recovery_finalizes(self):
        """The end-to-end property. This is what was broken."""
        run = self.analyze(
            self._snapshot_with_a_recovery("recovery_local"), output="rec"
        )
        status = json.loads(
            (run / "run_status.json").read_text(encoding="utf-8")
        )["status"]
        self.assertIn(status, {"completed", "completed_with_errors"})

        import csv

        with (run / "recoveries.csv").open(encoding="utf-8", newline="") as handle:
            rows = list(csv.DictReader(handle))
        self.assertTrue(rows, "the fixture must actually produce a recovery")
        self.assertEqual(
            rows[0]["analyzed_commit_sha"], "",
            "a local directory snapshot has no commit, and that is legitimate",
        )

    def test_such_a_run_is_literally_valid_with_no_waivers(self):
        from modules.cli.validate_command import schema_only_report

        run = self.analyze(
            self._snapshot_with_a_recovery("recovery_valid"), output="recv"
        )
        report = schema_only_report(run)
        self.assertEqual(report["schema_contract_evaluated"], ARTIFACT_SCHEMA_VERSION)
        self.assertEqual(report["result"], "schema_valid")
        self.assertEqual(report["violation_count"], 0)
        self.assertEqual(report["accepted_compatibility_exception_count"], 0)
