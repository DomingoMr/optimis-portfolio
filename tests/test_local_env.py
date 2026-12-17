"""Arranque local: secretos nuevos y protección de configuración ya existente."""

from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
import stat
import sys
from tempfile import TemporaryDirectory
import unittest

from dotenv import dotenv_values
from sqlalchemy.engine import make_url

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from config import Settings
from scripts.prepare_local_env import prepare_local_env


class LocalEnvironmentTests(unittest.TestCase):
    def test_private_configuration_is_valid_unique_and_silent(self):
        with TemporaryDirectory() as temporary:
            first, second = Path(temporary)/"first.env", Path(temporary)/"second.env"
            output = StringIO()
            with redirect_stdout(output), redirect_stderr(output):
                prepare_local_env(first)
                prepare_local_env(second)
            values, other = dotenv_values(first), dotenv_values(second)
            Settings(api_token=values["OPTIMIS_API_TOKEN"])
            self.assertNotEqual(values["OPTIMIS_API_TOKEN"], other["OPTIMIS_API_TOKEN"])
            self.assertNotEqual(values["POSTGRES_PASSWORD"], other["POSTGRES_PASSWORD"])
            self.assertNotEqual(values["OPTIMIS_API_TOKEN"], values["POSTGRES_PASSWORD"])
            self.assertEqual(make_url(values["DATABASE_URL"]).password, values["POSTGRES_PASSWORD"])
            self.assertEqual(make_url(values["DATABASE_URL"]).port, int(values["COMPOSE_DB_PORT"]))
            self.assertEqual(stat.S_IMODE(first.stat().st_mode), 0o600)
            self.assertEqual(output.getvalue(), "")

    def test_existing_configuration_is_never_overwritten(self):
        with TemporaryDirectory() as temporary:
            target = Path(temporary)/".env"
            target.write_bytes(b"existing private configuration")
            with self.assertRaises(FileExistsError):
                prepare_local_env(target)
            self.assertEqual(target.read_bytes(), b"existing private configuration")

    def test_symlink_is_not_followed(self):
        with TemporaryDirectory() as temporary:
            target = Path(temporary)/"private"
            target.write_bytes(b"untouched private content")
            link = Path(temporary)/".env"
            link.symlink_to(target)
            with self.assertRaises(OSError):
                prepare_local_env(link)
            self.assertEqual(target.read_bytes(), b"untouched private content")


if __name__ == "__main__":
    unittest.main()
