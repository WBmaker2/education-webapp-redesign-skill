from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path
import shutil
import sys
import tarfile
import tempfile
import unittest

from scripts.stage0_archive import Stage0SecurityError, extract_archive
from scripts.stage0_bootstrap import EXIT_NEEDS_ACTION, EXIT_OK, EXIT_SECURITY, run_stage0
from scripts.stage0_manifest import ManifestError, load_manifest, member_relative_path


class Stage0TestCase(unittest.TestCase):
    ref = "a" * 40

    def setUp(self) -> None:
        self.temp_directory = tempfile.TemporaryDirectory(prefix="education-stage0-test-")
        self.root = Path(self.temp_directory.name)
        self.project = self.root / "project"
        self.codex_home = self.root / "codex-home"
        self.agents_home = self.root / "agents-home"
        self.cache = self.root / "cache"
        self.project.mkdir()
        self.fixture_archive = self._create_archive("fixture-skill")
        self.manifest = self._write_manifest("fixture-skill", self.fixture_archive)

    def tearDown(self) -> None:
        self.temp_directory.cleanup()

    def _create_archive(self, skill_name: str, skill_frontmatter_name: str | None = None) -> Path:
        source = self.root / f"source-{skill_name}"
        skill = source / ".agent" / "skills" / skill_name
        (skill / "reference").mkdir(parents=True)
        actual_name = skill_frontmatter_name or skill_name
        (skill / "SKILL.md").write_text(
            f"---\nname: {actual_name}\ndescription: Fixture support skill\n---\n\n# Fixture\n",
            encoding="utf-8",
        )
        (skill / "reference" / "note.md").write_text("fixture reference\n", encoding="utf-8")
        (source / "LICENSE").write_text("Fixture license\n", encoding="utf-8")
        archive = self.root / f"{skill_name}.tar.gz"
        with tarfile.open(archive, "w:gz") as output:
            output.add(source, arcname=f"{skill_name}-root")
        return archive

    def _write_manifest(
        self,
        skill_name: str,
        archive: Path,
        archive_sha256: str | None = None,
        host: str = "codeload.github.com",
    ) -> Path:
        digest = archive_sha256 or hashlib.sha256(archive.read_bytes()).hexdigest()
        document = {
            "schemaVersion": 1,
            "allowedHosts": [host],
            "resources": [
                {
                    "id": skill_name,
                    "skillName": skill_name,
                    "repository": "example/fixture",
                    "ref": self.ref,
                    "archiveUrl": f"https://{host}/example/fixture/tar.gz/{self.ref}",
                    "archiveSha256": digest,
                    "sourcePrefix": f".agent/skills/{skill_name}/",
                    "include": ["SKILL.md", "reference/"],
                    "requiredFiles": ["SKILL.md"],
                    "license": {
                        "spdx": "MIT",
                        "url": "https://github.com/example/fixture/blob/main/LICENSE",
                        "file": "LICENSE",
                    },
                }
            ],
        }
        manifest = self.root / f"{skill_name}-manifest.json"
        manifest.write_text(json.dumps(document), encoding="utf-8")
        return manifest

    def _copy_downloader(self, url: str, destination: Path, expected: str, hosts: set[str]) -> None:
        del url, expected, hosts
        shutil.copy2(self.fixture_archive, destination)

    def _run(self, **overrides):
        options = {
            "manifest_path": self.manifest,
            "mode": "install",
            "scope": "project",
            "project_root": self.project,
            "codex_home": self.codex_home,
            "agents_home": self.agents_home,
            "cache_root": self.cache,
            "offline": False,
            "yes": True,
            "downloader": self._copy_downloader,
        }
        options.update(overrides)
        return run_stage0(**options)

    def test_manifest_loads_and_rejects_untrusted_host(self) -> None:
        manifest = load_manifest(self.manifest)
        self.assertEqual(manifest.resources[0].skill_name, "fixture-skill")
        invalid = self._write_manifest("fixture-skill", self.fixture_archive)
        invalid_document = json.loads(invalid.read_text(encoding="utf-8"))
        invalid_document["resources"][0]["archiveUrl"] = (
            f"https://evil.example/example/fixture/tar.gz/{self.ref}"
        )
        invalid.write_text(json.dumps(invalid_document), encoding="utf-8")
        with self.assertRaises(ManifestError):
            load_manifest(invalid)

    def test_member_path_rejects_traversal_and_absolute_paths(self) -> None:
        with self.assertRaises(ManifestError):
            member_relative_path("root/.agent/skills/fixture/../secret", ".agent/skills/fixture/")
        with self.assertRaises(ManifestError):
            member_relative_path("/tmp/secret", ".agent/skills/fixture/")

    def test_install_uses_pinned_archive_and_writes_provenance(self) -> None:
        exit_code, report = self._run()
        self.assertEqual(exit_code, EXIT_NEEDS_ACTION)
        destination = self.project / ".agents" / "skills" / "fixture-skill"
        self.assertTrue((destination / "SKILL.md").is_file())
        self.assertTrue((destination / "reference" / "note.md").is_file())
        self.assertTrue((self.cache / "fixture-skill" / self.ref / "LICENSE.txt").is_file())
        self.assertEqual(report["resources"][0]["status"], "installed")
        self.assertTrue(report["resources"][0]["runtimeRefreshRequired"])
        self.assertEqual(report["resources"][0]["runtimeStatus"], "refresh-required")
        report_text = (self.project / "work" / "education-webapp-redesign-stage0-report.md").read_text(
            encoding="utf-8"
        )
        self.assertIn("아카이브 SHA-256", report_text)
        self.assertIn(report["resources"][0]["archiveSha256"], report_text)

    def test_user_scope_installs_both_supported_global_roots(self) -> None:
        exit_code, _ = self._run(scope="user")
        self.assertEqual(exit_code, EXIT_NEEDS_ACTION)
        for root in (self.codex_home, self.agents_home):
            self.assertTrue((root / "skills" / "fixture-skill" / "SKILL.md").is_file())

    def test_valid_cache_is_reused_without_network(self) -> None:
        first_code, _ = self._run()
        self.assertEqual(first_code, EXIT_NEEDS_ACTION)
        shutil.rmtree(self.project / ".agents")

        def fail_download(*args):
            raise AssertionError("network should not be used for a valid cache")

        second_code, report = self._run(downloader=fail_download)
        self.assertEqual(second_code, EXIT_NEEDS_ACTION)
        self.assertEqual(report["resources"][0]["status"], "installed")

    def test_check_distinguishes_filesystem_presence_from_runtime_presence(self) -> None:
        destination = self.project / ".agents" / "skills" / "fixture-skill"
        destination.mkdir(parents=True)
        (destination / "SKILL.md").write_text(
            "---\nname: fixture-skill\ndescription: Fixture support skill\n---\n",
            encoding="utf-8",
        )

        unverified_code, unverified_report = self._run(mode="check")
        self.assertEqual(unverified_code, EXIT_NEEDS_ACTION)
        unverified = unverified_report["resources"][0]
        self.assertEqual(unverified["filesystemStatus"], "available")
        self.assertEqual(unverified["runtimeStatus"], "unverified")
        self.assertEqual(unverified["status"], "runtime-unverified")

        available_code, available_report = self._run(
            mode="check",
            runtime_skill_names=["fixture-skill", "imagegen"],
        )
        self.assertEqual(available_code, EXIT_OK)
        available = available_report["resources"][0]
        self.assertEqual(available["runtimeStatus"], "available")
        self.assertEqual(available["status"], "available")

        missing_code, missing_report = self._run(
            mode="check",
            runtime_skill_names=["imagegen"],
        )
        self.assertEqual(missing_code, EXIT_NEEDS_ACTION)
        self.assertEqual(missing_report["resources"][0]["status"], "runtime-missing")

    def test_metadata_overlay_is_added_only_after_install_and_requires_refresh(self) -> None:
        manifest_document = json.loads(self.manifest.read_text(encoding="utf-8"))
        manifest_document["resources"][0]["metadataOverlayFile"] = "ui-metadata.yaml"
        overlay_manifest = self.root / "fixture-overlay-manifest.json"
        overlay_manifest.write_text(json.dumps(manifest_document), encoding="utf-8")
        overlay = (
            "interface:\n"
            "  display_name: \"Fixture\"\n"
            "  short_description: \"Fixture support skill\"\n"
            "  default_prompt: \"Use $fixture-skill for fixture work.\"\n\n"
            "policy:\n"
            "  allow_implicit_invocation: true\n"
        )
        (self.root / "ui-metadata.yaml").write_text(overlay, encoding="utf-8")

        destination = self.project / ".agents" / "skills" / "fixture-skill"
        destination.mkdir(parents=True)
        (destination / "SKILL.md").write_text(
            "---\nname: fixture-skill\ndescription: Fixture support skill\n---\n",
            encoding="utf-8",
        )
        check_code, check_report = self._run(
            manifest_path=overlay_manifest,
            mode="check",
            runtime_skill_names=["fixture-skill", "imagegen"],
        )
        self.assertEqual(check_code, EXIT_NEEDS_ACTION)
        self.assertEqual(check_report["resources"][0]["metadataStatus"], "missing")
        self.assertEqual(check_report["resources"][0]["status"], "metadata-missing")

        install_code, install_report = self._run(
            manifest_path=overlay_manifest,
            runtime_skill_names=["fixture-skill", "imagegen"],
        )
        self.assertEqual(install_code, EXIT_NEEDS_ACTION)
        self.assertEqual(install_report["resources"][0]["status"], "metadata-installed")
        metadata_path = destination / "agents" / "openai.yaml"
        self.assertEqual(metadata_path.read_text(encoding="utf-8"), overlay)

        ready_code, ready_report = self._run(
            manifest_path=overlay_manifest,
            mode="check",
            runtime_skill_names=["fixture-skill", "imagegen"],
        )
        self.assertEqual(ready_code, EXIT_OK)
        self.assertEqual(ready_report["resources"][0]["metadataStatus"], "available")

    def test_offline_missing_resource_does_not_install(self) -> None:
        exit_code, report = self._run(offline=True)
        self.assertEqual(exit_code, EXIT_NEEDS_ACTION)
        self.assertEqual(report["resources"][0]["status"], "needs-action")
        self.assertFalse((self.project / ".agents").exists())

    def test_archive_hash_mismatch_never_reaches_destination(self) -> None:
        wrong_manifest = self._write_manifest("fixture-skill", self.fixture_archive, archive_sha256="0" * 64)
        exit_code, report = self._run(manifest_path=wrong_manifest)
        self.assertEqual(exit_code, EXIT_SECURITY)
        self.assertEqual(report["resources"][0]["status"], "security-error")
        self.assertFalse((self.project / ".agents").exists())

    def test_skill_name_mismatch_is_rejected(self) -> None:
        wrong_archive = self._create_archive("fixture-skill-mismatch", "other-skill")
        wrong_manifest = self._write_manifest("fixture-skill-mismatch", wrong_archive)

        def wrong_downloader(url: str, destination: Path, expected: str, hosts: set[str]) -> None:
            del url, expected, hosts
            shutil.copy2(wrong_archive, destination)

        exit_code, report = self._run(manifest_path=wrong_manifest, downloader=wrong_downloader)
        self.assertEqual(exit_code, EXIT_SECURITY)
        self.assertEqual(report["resources"][0]["status"], "security-error")
        self.assertFalse((self.project / ".agents").exists())

    def test_existing_directory_is_never_overwritten(self) -> None:
        destination = self.project / ".agents" / "skills" / "fixture-skill"
        destination.mkdir(parents=True)
        original = destination / "SKILL.md"
        original.write_text("---\nname: other-skill\ndescription: keep me\n---\n", encoding="utf-8")
        exit_code, report = self._run()
        self.assertEqual(exit_code, EXIT_SECURITY)
        self.assertEqual(report["resources"][0]["status"], "security-error")
        self.assertEqual(original.read_text(encoding="utf-8"), "---\nname: other-skill\ndescription: keep me\n---\n")

    def test_check_mode_is_read_only_for_external_resources(self) -> None:
        def fail_download(*args):
            raise AssertionError("check mode must not download")

        exit_code, report = self._run(mode="check", downloader=fail_download)
        self.assertEqual(exit_code, EXIT_NEEDS_ACTION)
        self.assertEqual(report["resources"][0]["status"], "missing")
        self.assertFalse((self.cache / "fixture-skill").exists())
        self.assertFalse((self.project / ".agents").exists())

    def test_install_requires_confirmation_when_yes_is_not_set(self) -> None:
        def fail_download(*args):
            raise AssertionError("download must wait for confirmation")

        exit_code, report = self._run(
            yes=False,
            confirmer=lambda resources: False,
            downloader=fail_download,
        )
        self.assertEqual(exit_code, EXIT_NEEDS_ACTION)
        self.assertIn("사용자 확인", report["warnings"][0])
        self.assertFalse((self.project / ".agents").exists())

    def test_tar_symlink_is_rejected_before_extraction(self) -> None:
        archive = self.root / "symlink.tar.gz"
        with tarfile.open(archive, "w:gz") as output:
            root = tarfile.TarInfo("root")
            root.type = tarfile.DIRTYPE
            output.addfile(root)
            link = tarfile.TarInfo("root/.agent/skills/fixture/link")
            link.type = tarfile.SYMTYPE
            link.linkname = "/tmp/outside"
            output.addfile(link)
        extraction = self.root / "extract"
        with self.assertRaises(Stage0SecurityError):
            extract_archive(archive, extraction, ".agent/skills/fixture/")

    def test_tar_traversal_is_rejected_before_extraction(self) -> None:
        archive = self.root / "traversal.tar.gz"
        with tarfile.open(archive, "w:gz") as output:
            member = tarfile.TarInfo("root/.agent/skills/fixture/../outside")
            member.size = 1
            output.addfile(member, io.BytesIO(b"x"))
        with self.assertRaises(Stage0SecurityError):
            extract_archive(archive, self.root / "extract-traversal", ".agent/skills/fixture/")

    def test_all_writes_stay_under_explicit_roots(self) -> None:
        exit_code, _ = self._run()
        self.assertEqual(exit_code, EXIT_NEEDS_ACTION)
        for path in (self.project, self.cache):
            self.assertTrue(path.exists())
            self.assertTrue(path.resolve().is_relative_to(self.root.resolve()))


if __name__ == "__main__":
    unittest.main()
