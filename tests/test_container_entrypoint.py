"""Configuración de imagen con credenciales sintéticas y sin Docker ni red."""

from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
import sys
import unittest

from sqlalchemy.engine import URL, make_url

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.container_entrypoint import container_environment


class ContainerEnvironmentTests(unittest.TestCase):
    def test_reserved_characters_round_trip_without_output_or_mutating_input(self):
        password = "unit-test_password_@:/?%#$+ espacios_漢字"
        source = {"POSTGRES_HOST": "db", "POSTGRES_PORT": "5432", "POSTGRES_DB": "demo",
                  "POSTGRES_USER": "DEMO_á@operator", "POSTGRES_PASSWORD": password}
        before = dict(source)
        output = StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            actual = container_environment(source)
        parsed = make_url(actual["DATABASE_URL"])
        self.assertEqual((parsed.username, parsed.password, parsed.host, parsed.database),
                         (source["POSTGRES_USER"], password, "db", "demo"))
        self.assertEqual(actual["PYTHON_DOTENV_DISABLED"], "1")
        self.assertEqual(source, before)
        self.assertEqual(output.getvalue(), "")

    def test_explicit_database_url_is_preserved(self):
        url = URL.create("postgresql+psycopg2", username="DEMO", password="fixture_database_password",
                         host="127.0.0.1", database="demo").render_as_string(hide_password=False)
        self.assertEqual(container_environment({"DATABASE_URL": url})["DATABASE_URL"], url)

    def test_missing_secret_and_invalid_ports_fail_without_echoing_input(self):
        with self.assertRaises(ValueError):
            container_environment({})
        for port in ("invalid-private-value", "-1", "0", "65536"):
            with self.subTest(port=port), self.assertRaises(ValueError) as raised:
                container_environment({"POSTGRES_PASSWORD": "fixture_database_password", "POSTGRES_PORT": port})
            self.assertNotIn(port, str(raised.exception))


if __name__ == "__main__":
    unittest.main()
