import importlib.util
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch


SPEC = importlib.util.spec_from_file_location("optimis_demo_runner", Path(__file__).resolve().parents[1] / "scripts/run_demo.py")
demo = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(demo)


class DemoRunnerTests(unittest.TestCase):
    def test_output_is_new_ignored_local_directory_and_never_replaces_files(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(demo, "ROOT", Path(directory)):
            target = demo.prepare_output_dir(".local-validation/demo-test")
            sentinel = target / "keep.txt"
            sentinel.write_text("keep")
            with self.assertRaises(demo.DemoError):
                demo.prepare_output_dir(".local-validation/demo-test")
            for value in ("README.md", ".local-validation", ".local-validation/../outside"):
                with self.subTest(value=value), self.assertRaises(demo.DemoError):
                    demo.prepare_output_dir(value)
            self.assertEqual(sentinel.read_text(), "keep")

    def test_output_rejects_symlink_parent(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(demo, "ROOT", Path(directory)):
            root = Path(directory)
            (root / "elsewhere").mkdir()
            (root / ".local-validation").symlink_to(root / "elsewhere", target_is_directory=True)
            with self.assertRaises(demo.DemoError):
                demo.prepare_output_dir(".local-validation/demo-test")
            self.assertEqual(list((root / "elsewhere").iterdir()), [])

    def test_temporary_environment_restores_original_values_after_failure(self):
        with patch.dict(os.environ, {"PGUSER": "demo_original"}, clear=True):
            with self.assertRaisesRegex(RuntimeError, "interrupted"):
                with demo.temporary_environment({"PGUSER": "demo_disposable", "PGPORT": "15435"}):
                    self.assertEqual(os.environ["PGUSER"], "demo_disposable")
                    raise RuntimeError("interrupted")
            self.assertEqual(dict(os.environ), {"PGUSER": "demo_original"})

    def test_owned_compose_cleans_only_its_project_on_body_failure_without_secret_arguments(self):
        success = subprocess.CompletedProcess([], 0)
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {
            "PATH": "/usr/bin", "COMPOSE_FILE": "unrelated.yaml", "POSTGRES_PASSWORD": "demo_ambient_unused",
            "PGUSER": "demo_original",
        }, clear=True), patch.object(demo.shutil, "which", return_value="/usr/bin/docker"), \
                patch.object(demo.subprocess, "run", return_value=success) as run:
            metadata = None
            with self.assertRaisesRegex(RuntimeError, "interrupted"):
                with demo.database_environment(Path(directory), existing=False) as metadata:
                    self.assertEqual(os.environ["PGUSER"], "optimis_demo")
                    raise RuntimeError("interrupted")
            self.assertTrue(metadata["cleanup"])
            self.assertEqual(os.environ["PGUSER"], "demo_original")
            self.assertEqual(run.call_count, 2)
            start, stop = run.call_args_list
            first, second = start.args[0], stop.args[0]
            self.assertEqual(first[:first.index("up")], second[:second.index("down")])
            self.assertEqual(first[first.index("--project-name") + 1], metadata["projectName"])
            self.assertTrue(metadata["projectName"].startswith("optimis-demo-"))
            self.assertIn("--volumes", second)
            self.assertNotIn("prune", " ".join(second))
            env = start.kwargs["env"]
            self.assertNotIn("COMPOSE_FILE", env)
            self.assertNotEqual(env["POSTGRES_PASSWORD"], "demo_ambient_unused")
            self.assertNotIn(env["POSTGRES_PASSWORD"], " ".join(first + second))
            self.assertNotIn(env["OPTIMIS_API_TOKEN"], " ".join(first + second))
            self.assertEqual(first[first.index("--env-file") + 1], "/dev/null")

    def test_start_failure_still_attempts_owned_cleanup(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(demo.shutil, "which", return_value="docker"), \
                patch.object(demo.subprocess, "run", side_effect=[subprocess.CompletedProcess([], 1), subprocess.CompletedProcess([], 0)]) as run:
            with self.assertRaisesRegex(demo.DemoError, "iniciar PostgreSQL"):
                with demo.database_environment(Path(directory), existing=False):
                    self.fail("An unsuccessful database startup must not start the API")
            self.assertEqual(run.call_count, 2)
            self.assertIn("down", run.call_args.args[0])

    def test_cleanup_failure_cannot_report_success(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(demo.shutil, "which", return_value="docker"), \
                patch.object(demo.subprocess, "run", side_effect=[subprocess.CompletedProcess([], 0), subprocess.CompletedProcess([], 1)]):
            with self.assertRaisesRegex(demo.DemoError, "limpieza"):
                with demo.database_environment(Path(directory), existing=False) as metadata:
                    pass
            self.assertFalse(metadata["cleanup"])

    def test_cleanup_timeout_retains_project_identity_for_recovery(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(demo.shutil, "which", return_value="docker"), \
                patch.object(demo.subprocess, "run", side_effect=[subprocess.CompletedProcess([], 0), subprocess.TimeoutExpired("docker", 45)]):
            with self.assertRaises(demo.DemoError) as caught:
                with demo.database_environment(Path(directory), existing=False):
                    pass
            metadata = json.loads((Path(directory) / "environment.json").read_text())
            self.assertFalse(metadata["cleanup"])
            self.assertEqual(metadata["cleanupErrorType"], "TimeoutExpired")
            self.assertIn(metadata["projectName"], str(caught.exception))
            self.assertNotIn("PASSWORD", json.dumps(metadata))

    def test_existing_database_requires_local_explicit_credentials(self):
        for settings in ({"PGHOST": "database.example.test"}, {"PGPORT": "0"}, {}):
            with self.subTest(settings=settings), tempfile.TemporaryDirectory() as directory, \
                    patch.dict(os.environ, settings, clear=True), patch.object(demo.subprocess, "run") as run:
                with self.assertRaises(demo.DemoError):
                    with demo.database_environment(Path(directory), existing=True):
                        self.fail("Invalid existing database configuration")
                run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
