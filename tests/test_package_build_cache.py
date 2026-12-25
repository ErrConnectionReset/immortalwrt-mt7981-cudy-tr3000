import os
from pathlib import Path
import runpy
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch


SCRIPT = Path(__file__).resolve().parents[1] / ".github/package-build-cache.py"


class RubyHostCacheTests(unittest.TestCase):
    def test_destdir_probe_checks_relocated_prefix(self):
        with tempfile.TemporaryDirectory() as directory:
            tree = Path(directory) / "dest/workdir/openwrt/staging_dir/hostpkg"
            arch = tree / "lib/ruby/3.3.0/x86_64-linux"
            arch.mkdir(parents=True)
            (arch / "rbconfig.rb").touch()
            with patch.dict(os.environ, RUNNER_TEMP=directory, RUBYLIB="/unrelated"):
                smoke = runpy.run_path(str(SCRIPT))["ruby_smoke"]
                with patch.dict(smoke.__globals__, ruby_command=Mock()) as globals_:
                    smoke(tree)
                    args, kwargs = globals_["ruby_command"].call_args
                self.assertEqual(args[1][-1], str(tree.resolve()))
                self.assertIn(str(arch), kwargs["env"]["RUBYLIB"].split(os.pathsep))
                self.assertNotIn("/unrelated", kwargs["env"]["RUBYLIB"])
                self.assertIn("Psych YAML round trip", args[1][-2])

    def test_command_failure_records_diagnostic_and_status(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, RUNNER_TEMP=directory):
                command = runpy.run_path(str(SCRIPT))["ruby_command"]
                with self.assertRaisesRegex(ValueError, "隔离安装退出码 23.*test diagnostic"):
                    command("隔离安装", [sys.executable, "-c",
                                     "import sys; print('test diagnostic', file=sys.stderr); sys.exit(23)"])
