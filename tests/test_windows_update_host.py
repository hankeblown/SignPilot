"""Offline Windows build checks. Never create a certificate or change the trust store in CI."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


@unittest.skipUnless(os.name == "nt", "Windows native update helper")
class TestInstaller(unittest.TestCase):
    def test_unsigned_and_malformed_commands_never_replace_files(self):
        from scripts.build_exe import build_update_host
        with tempfile.TemporaryDirectory() as folder:
            host = build_update_host(folder)
            target = Path(folder) / "SignPilot.exe"
            target.write_bytes(b"not a signed binary")
            for command in (["mode", str(target)], ["verify", str(target), folder, "1.0.0", "0" * 64],
                            ["apply", str(target), folder, "2.0.0", "0" * 64, "0", "exit", folder],
                            ["verify", "invalid"], []):
                p = subprocess.run([host, *command], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=10,
                                   creationflags=subprocess.CREATE_NO_WINDOW)
                self.assertNotEqual(p.returncode, 0)
                self.assertNotIn(b"ok", p.stdout)
                self.assertEqual(target.read_bytes(), b"not a signed binary")
                self.assertNotIn(folder.encode("utf-8"), p.stdout)
