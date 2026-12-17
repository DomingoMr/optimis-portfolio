"""Scanner regression cases use fabricated values and never disclose matched text."""

import io
import json
from contextlib import redirect_stdout
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

import check_repository_security as scanner


class RepositorySecurityTests(unittest.TestCase):
    def test_provider_keys_and_private_material_are_detected_without_values(self):
        fixtures = [
            ("GITHUB_TOKEN", "gh" + "p_" + "A" * 36),
            ("AWS_ACCESS_KEY_ID", "AK" + "IA" + "A" * 16),
            ("OPENAI_API_KEY", "sk" + "-proj-" + "A" * 30),
            ("GOOGLE_API_KEY", "AI" + "za" + "A" * 35),
            ("SLACK_TOKEN", "xo" + "xb-" + "A" * 24),
            ("PRIVATE_KEY_MATERIAL", "-----BEGIN " + "PRIVATE KEY-----"),
        ]
        for rule, value in fixtures:
            with self.subTest(rule=rule):
                findings = scanner.scan_source("app/example.py", value.encode())
                self.assertIn(rule, {item.rule for item in findings})
                self.assertNotIn(value, json.dumps([scanner.asdict(item) for item in findings]))

    def test_literals_and_embedded_credentials_are_detected(self):
        value = "fabricated-" + "credential-value"
        for key in ("API_KEY", "PASSWORD", "CLIENT_SECRET", "PRIVATE_KEY", "AUTH_TOKEN"):
            content = (key + " = " + repr(value)).encode()
            self.assertEqual(scanner.scan_source("app/config.py", content)[0].rule, "SECRET_LITERAL_ASSIGNMENT")
        url = "postgresql+psycopg2://demo:" + value + "@127.0.0.1/example"
        findings = scanner.scan_source("app/config.py", url.encode())
        self.assertIn("EMBEDDED_CREDENTIAL_URI", {item.rule for item in findings})
        self.assertNotIn(value, repr(findings))

    def test_placeholder_exemptions_are_contextual(self):
        documentation = b"DATABASE_URL=postgre" + b"sql+psycopg2://user:CAMBIAR_PASSWORD@localhost/example\nAPI_KEY=${API_KEY}\n"
        self.assertEqual(scanner.scan_source(".env.example", documentation), [])
        self.assertTrue(scanner.scan_source("app/config.py", documentation))
        synthetic = b'API_KEY = "synthetic-test-value"\n'
        self.assertEqual(scanner.scan_source("tests/test_example.py", synthetic), [])
        self.assertTrue(scanner.scan_source("app/config.py", synthetic))

    def test_empty_assignment_does_not_consume_the_following_line(self):
        documentation = b"API_KEY=\n```\n"
        self.assertEqual(scanner.scan_source("README.md", documentation), [])

    def test_provider_shaped_keys_are_not_exempted_by_test_path(self):
        value = "gh" + "p_" + "A" * 36
        self.assertTrue(scanner.scan_source("tests/example.py", value.encode()))

    def test_private_artifacts_are_identified_without_reading_contents(self):
        for path, rule in (
            (".env", "ENVIRONMENT_FILE"), (".env.production", "ENVIRONMENT_FILE"),
            ("app/data/usuarios.csv", "HISTORICAL_DATA_ARTIFACT"),
            ("app/report.pdf", "HISTORICAL_DATA_ARTIFACT"),
            ("app/data/asignaciones.json", "RUNTIME_ASSIGNMENT_DATA"),
            ("private.pem", "PRIVATE_KEY_FILE"), ("app/__pycache__/x.pyc", "COMPILED_ARTIFACT"),
            ("backup.zip", "ARCHIVE_REQUIRES_REVIEW"),
        ):
            reader = Mock(side_effect=AssertionError("private contents must not be read"))
            with self.subTest(path=path):
                self.assertEqual(scanner.scan_entry(path, reader, "WORKTREE"),
                                 [scanner.Finding(path, rule, "WORKTREE", 0)])
                reader.assert_not_called()

    def test_large_source_is_flagged_before_loading_its_contents(self):
        reader = Mock(side_effect=AssertionError("large source must not be loaded"))
        findings = scanner.scan_entry("large.log", reader, "WORKTREE",
                                      source_size=lambda: scanner.MAX_SOURCE_BYTES + 1)
        self.assertEqual(findings[0].rule, "SOURCE_SIZE_LIMIT")
        reader.assert_not_called()

    def test_synthetic_csv_acceptance_requires_exact_approved_hash(self):
        for path in scanner.SYNTHETIC_CSV_HASHES:
            self.assertEqual(scanner.scan_entry(path, (ROOT / path).read_bytes, "WORKTREE"), [])
            altered = lambda: b"synthetic-but-unreviewed-change\n"
            self.assertEqual(scanner.scan_entry(path, altered, "WORKTREE")[0].rule,
                             "HISTORICAL_DATA_ARTIFACT")

    def test_symlink_is_not_followed(self):
        reader = Mock(side_effect=AssertionError("must not follow symlink"))
        self.assertEqual(scanner.scan_entry("linked.py", reader, "WORKTREE", symlink=True)[0].rule,
                         "SYMLINK_REQUIRES_REVIEW")
        reader.assert_not_called()

    def test_history_deduplicates_blobs_and_does_not_read_data_artifacts(self):
        commits = ["1" * 40, "2" * 40]
        object_id = "a" * 40
        data_id = "b" * 40
        value = "fabricated-" + "credential-value"
        tree = f"100644 blob {object_id}\tapp/config.py\x00100644 blob {data_id}\tapp/data/usuarios.csv\x00".encode()

        def fake_git(root, *args):
            if args == ("rev-list", "--all"):
                return ("\n".join(commits) + "\n").encode()
            if args[:2] == ("show", "-s"):
                return b"Synthetic commit\n"
            if args[:2] == ("ls-tree", "-rz"):
                return tree
            if args == ("cat-file", "blob", object_id):
                return ("PASSWORD = " + repr(value)).encode()
            if args == ("cat-file", "-s", object_id):
                return str(len("PASSWORD = " + repr(value))).encode()
            raise AssertionError("Unexpected read; historical CSV content must stay unread")

        with patch.object(scanner, "git", side_effect=fake_git):
            findings = scanner.scan_history(ROOT)
        self.assertEqual(len(findings), 2)
        self.assertEqual({item.commit for item in findings}, {commits[0]})
        self.assertEqual({item.rule for item in findings}, {"SECRET_LITERAL_ASSIGNMENT", "HISTORICAL_DATA_ARTIFACT"})

    def test_worktree_skips_removed_paths_and_does_not_follow_links(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / ".env").write_bytes(b"not inspected")
            (root / "linked.py").symlink_to(root / "missing.py")
            paths = b".env\x00removed.py\x00linked.py\x00"
            with patch.object(scanner, "git", return_value=paths):
                findings = scanner.scan_worktree(root)
            self.assertEqual({item.rule for item in findings}, {"ENVIRONMENT_FILE", "SYMLINK_REQUIRES_REVIEW"})

    def test_cli_output_contains_only_location_metadata(self):
        item = scanner.Finding("app/config.py", "SECRET_LITERAL_ASSIGNMENT", "WORKTREE", 3)
        output = io.StringIO()
        with patch.object(scanner, "scan_worktree", return_value=[item]), redirect_stdout(output):
            code = scanner.main(["--scope", "worktree"])
        self.assertEqual(code, 1)
        payload = json.loads(output.getvalue())
        self.assertEqual(set(payload[0]), {"path", "rule", "commit", "line"})

    def test_scan_failure_never_prints_exception_payload(self):
        value = "fabricated-" + "credential-value"
        output = io.StringIO()
        with patch.object(scanner, "scan_worktree", side_effect=OSError(value)), redirect_stdout(output):
            code = scanner.main(["--scope", "worktree"])
        self.assertEqual(code, 2)
        self.assertNotIn(value, output.getvalue())
        self.assertEqual(json.loads(output.getvalue())[0]["rule"], "SCAN_FAILED")


if __name__ == "__main__":
    unittest.main()
