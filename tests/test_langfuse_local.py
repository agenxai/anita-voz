"""Bootstrap local: conservar secretos y rechazar reemplazos accidentales."""

import tempfile
import unittest
from pathlib import Path

from dotenv import dotenv_values

from scripts.langfuse_local import connect_agent, initialize


class LocalBootstrapTests(unittest.TestCase):
    def test_accepts_example_defaults_without_touching_other_configuration(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'source'
            initialize(source)
            destination = Path(directory) / 'destination'
            destination.write_text('OPENAI_REALTIME_MODEL=gpt-realtime-2.1\nANITA_OBSERVABILITY_ENABLED=false\n'
                'LANGFUSE_BASE_URL=http://127.0.0.1:3000\nLANGFUSE_PUBLIC_KEY=\nLANGFUSE_SECRET_KEY=\nLANGFUSE_PROJECT_ID=\n')
            connect_agent(source,destination)
            values=dotenv_values(destination)
            self.assertEqual(values['ANITA_OBSERVABILITY_ENABLED'],'true')
            self.assertEqual(values['LANGFUSE_PUBLIC_KEY'],dotenv_values(source)['LANGFUSE_PUBLIC_KEY'])
            self.assertEqual(values['OPENAI_REALTIME_MODEL'],'gpt-realtime-2.1')

    def test_idempotent_and_private(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / ".env.langfuse.local"
            self.assertTrue(initialize(source))
            original = source.read_bytes()
            self.assertFalse(initialize(source))
            self.assertEqual(source.read_bytes(), original)
            self.assertEqual(source.stat().st_mode & 0o777, 0o600)
            destination = Path(directory) / ".env.local"
            destination.write_text("OPENAI_API_KEY=local-fixture\n")
            connect_agent(source, destination)
            first = destination.read_bytes()
            connect_agent(source, destination)
            self.assertEqual(destination.read_bytes(), first)
            self.assertEqual(dotenv_values(destination)["OPENAI_API_KEY"], "local-fixture")
            self.assertEqual(destination.stat().st_mode & 0o777, 0o600)

    def test_conflict_and_symlinks_leave_destination_untouched(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source"
            initialize(source)
            destination = Path(directory) / "destination"
            destination.write_text("LANGFUSE_BASE_URL=https://other.invalid\n")
            original = destination.read_bytes()
            with self.assertRaises(ValueError):
                connect_agent(source, destination)
            self.assertEqual(destination.read_bytes(), original)
            link = Path(directory) / "link"
            link.symlink_to(destination)
            with self.assertRaises(ValueError):
                connect_agent(source, link)
            with self.assertRaises(ValueError):
                initialize(link)


if __name__ == "__main__":
    unittest.main()
