"""Public contracts for release-tag classification and draft creation."""

import importlib.util
import io
import json
import re
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


release_channel = load_module("release_channel", ROOT / "tools" / "release_channel.py")


class ReleaseChannelClassificationTests(unittest.TestCase):
    def test_stable_tag_is_latest_and_not_prerelease(self):
        self.assertEqual(
            release_channel.classify_tag("v0.7.4", 'version = "0.7.4"'),
            {
                "tag": "v0.7.4",
                "base_version": "0.7.4",
                "prerelease": False,
                "latest": True,
            },
        )

    def test_suffixed_tag_is_prerelease_and_not_latest(self):
        self.assertEqual(
            release_channel.classify_tag("v0.7.4-beta.1", 'version = "0.7.4"')["prerelease"],
            True,
        )
        self.assertEqual(
            release_channel.classify_tag("v0.7.4-beta.1", 'version = "0.7.4"')["latest"],
            False,
        )

    def test_empty_suffix_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "nonempty suffix"):
            release_channel.classify_tag("v0.7.4-", 'version = "0.7.4"')

    def test_build_metadata_is_not_accepted_as_a_release_tag(self):
        with self.assertRaisesRegex(ValueError, "release tag"):
            release_channel.classify_tag("v0.7.4+build", 'version = "0.7.4"')

    def test_tag_base_must_match_metadata_version(self):
        with self.assertRaisesRegex(ValueError, "0.7.4"):
            release_channel.classify_tag("v0.7.5", 'version = "0.7.4"')

    def test_metadata_must_declare_a_numeric_version(self):
        with self.assertRaisesRegex(ValueError, "_meta.lua"):
            release_channel.classify_tag("v0.7.4", "fullname = \"LexiRead\"")


class ReleaseChannelCommandTests(unittest.TestCase):
    def setUp(self):
        self.metadata_path = release_channel.METADATA
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.addCleanup(setattr, release_channel, "METADATA", self.metadata_path)
        metadata = Path(self.temporary.name) / "_meta.lua"
        metadata.write_text('version = "0.7.4"', encoding="utf-8")
        release_channel.METADATA = metadata
        self.gh = Mock(return_value=Mock(returncode=0))

    def run_command(self, tag, draft):
        argv = ["--tag", tag]
        if draft:
            argv.append("--draft")
        output = io.StringIO()
        with redirect_stdout(output):
            release_channel.main(argv, run=self.gh)
        return output.getvalue()

    def test_classification_only_prints_channel_without_contacting_github(self):
        parsed = json.loads(self.run_command("v0.7.4", draft=False))
        self.assertEqual(parsed["base_version"], "0.7.4")
        self.gh.assert_not_called()

    def test_stable_draft_is_latest_without_being_prerelease(self):
        self.run_command("v0.7.4", draft=True)
        self.gh.assert_called_once_with(
            [
                "gh", "release", "create", "v0.7.4",
                "--verify-tag", "--draft", "--generate-notes",
                "--latest=true",
                "dist/lexiread.koplugin.zip",
                "dist/lexiread.koplugin.zip.sha256",
            ],
            check=True,
        )

    def test_prerelease_draft_has_prerelease_and_not_latest_flags(self):
        self.run_command("v0.7.4-beta.1", draft=True)
        command = self.gh.call_args.args[0]
        self.assertIn("--draft", command)
        self.assertIn("--prerelease", command)
        self.assertIn("--latest=false", command)
        self.assertNotIn("--draft=false", command)
        self.assertNotIn("edit", command)

    def test_invalid_tag_never_contacts_github(self):
        self.gh.side_effect = AssertionError("a draft must not be attempted")
        with self.assertRaisesRegex(ValueError, "does not match"):
            self.run_command("v9.9.9", draft=True)
        self.gh.assert_not_called()

    def test_github_failure_is_not_swallowed_or_retried(self):
        self.gh.side_effect = subprocess.CalledProcessError(1, ["gh"])
        with self.assertRaises(subprocess.CalledProcessError):
            self.run_command("v0.7.4", draft=True)
        self.gh.assert_called_once()


class PackageTagIntegrationTests(unittest.TestCase):
    def test_packager_accepts_matching_prerelease_suffix(self):
        metadata = (ROOT / "lexiread.koplugin" / "_meta.lua").read_text(encoding="utf-8")
        version = re.search(r'version\s*=\s*"([0-9]+\.[0-9]+\.[0-9]+)"', metadata).group(1)
        with tempfile.TemporaryDirectory() as directory:
            completed = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "tools" / "package.py"),
                    "--directory", directory,
                    "--tag", f"v{version}-beta.1",
                ],
                cwd=ROOT,
                capture_output=True,
                text=True,
                check=False,
                timeout=30,
            )
            self.assertEqual(completed.returncode, 0, completed.stderr)
            self.assertTrue((Path(directory) / "lexiread.koplugin.zip").is_file())


if __name__ == "__main__":
    unittest.main()
