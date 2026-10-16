import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from test_customizations import BASH, ROOT


MODULE = ROOT / "customizations/packages/luci-app-watchcat"
SPEC = importlib.util.spec_from_file_location("watchcat_menu", MODULE / "prepare-menu.py")
MENU = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MENU)
ORIGINAL_MENU = {"admin/services/watchcat": {
    "title": "Watchcat", "order": 90,
    "action": {"type": "view", "path": "watchcat"},
    "depends": {"acl": ["luci-app-watchcat"]},
}}


@unittest.skipUnless(BASH, "Bash is required")
class WatchcatCustomizationTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="watchcat source ")
        self.addCleanup(self.temporary.cleanup)
        self.source = Path(self.temporary.name)
        self.package = self.source / "feeds/luci/applications/luci-app-watchcat"
        self.menu = self.package / "root/usr/share/luci/menu.d/luci-app-watchcat.json"
        self.menu.parent.mkdir(parents=True)
        self.menu.write_text(json.dumps(ORIGINAL_MENU), encoding="utf-8")
        # Native Windows may only have python.exe; Git Bash needs a python3 shim.
        self.environment = os.environ.copy()
        if os.name == "nt":
            binary = self.source / "host-bin"
            binary.mkdir()
            (binary / "python3").write_text(
                f'#!/bin/bash\nexec "{Path(sys.executable).as_posix()}" "$@"\n',
                encoding="utf-8", newline="\n")
            self.environment["PATH"] = str(binary) + os.pathsep + self.environment["PATH"]

    def apply(self):
        return subprocess.run([BASH, str(MODULE / "apply.sh")], cwd=self.source,
                              capture_output=True, encoding="utf-8", env=self.environment, timeout=30)

    def test_installs_service_without_losing_settings_and_is_repeatable(self):
        po = self.package / "po/zh_Hans/watchcat.po"
        po.parent.mkdir(parents=True)
        po.write_text('msgid "Service Control"\nmsgstr "existing translation"\n', encoding="utf-8")
        result = self.apply()
        self.assertEqual(result.returncode, 0, result.stderr)
        menu = json.loads(self.menu.read_text())
        self.assertEqual(menu["admin/services/watchcat"]["action"], {"type": "firstchild"})
        settings = menu["admin/services/watchcat/config"]
        self.assertEqual(settings["action"], ORIGINAL_MENU["admin/services/watchcat"]["action"])
        self.assertEqual(settings["depends"], ORIGINAL_MENU["admin/services/watchcat"]["depends"])
        helper = self.package / "root/usr/sbin/watchcat-service-control"
        self.assertEqual(helper.read_bytes(), (MODULE / "service-control/helper.sh").read_bytes())
        if os.name != "nt":
            self.assertEqual(helper.stat().st_mode & 0o777, 0o755)
        before = po.read_bytes()
        self.assertIn(b'existing translation', before)
        self.assertEqual(before.count(b'msgid "Service Control"'), 1)
        result = self.apply()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(before, po.read_bytes())
        self.assertEqual(menu, json.loads(self.menu.read_text()))

    def test_legacy_menu_skips(self):
        self.menu.unlink()
        # No supported modern menu: legacy layouts are skipped without new files.
        result = self.apply()
        self.assertEqual(result.returncode, 0)
        self.assertIn("modern Watchcat menu not found", result.stdout)
        self.assertFalse((self.package / "root/usr/sbin/watchcat-service-control").exists())

    def test_absent_source_skips(self):
        self.package.rename(self.source / "unrelated-package")
        result = self.apply()
        self.assertEqual(result.returncode, 0)
        self.assertIn("source not found", result.stdout)

    def test_unknown_menu_skips_without_overwriting(self):
        original = '{"admin/services/watchcat":{"action":{"type":"call","function":"custom"}}}'
        self.menu.write_text(original, encoding="utf-8")
        result = self.apply()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("unknown Watchcat menu layout", result.stdout)
        self.assertEqual(self.menu.read_text(), original)
        self.assertFalse((self.package / "root/usr/sbin/watchcat-service-control").exists())

    def test_malformed_menu_fails(self):
        self.menu.write_text("{broken", encoding="utf-8")
        result = self.apply()
        self.assertNotEqual(result.returncode, 0)

    def test_helper_missing_backend_and_invalid_action(self):
        helper = (MODULE / "service-control/helper.sh").read_text()
        missing = self.source / "missing-helper.sh"
        missing.write_text(helper.replace("/etc/init.d/watchcat", str(self.source / "absent-init")),
                           encoding="utf-8", newline="\n")
        result = subprocess.run([BASH, str(missing), "status"], capture_output=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0)
        self.assertIn("Available: no", result.stdout)
        for action, code in [("start", 1), ("disable", 1), ("unsupported", 2)]:
            result = subprocess.run([BASH, str(missing), action], capture_output=True, encoding="utf-8")
            self.assertEqual(result.returncode, code)

    def test_helper_boot_and_runtime_are_independent(self):
        init = self.source / "init.sh"
        init.write_text('''#!/bin/sh
cd "$(dirname "$0")" || exit 1
case "$1" in
    enabled) [ -f boot ] ;;
    running) [ -f runtime ] ;;
    enable) touch boot ;;
    disable) rm -f boot ;;
    start|restart) touch runtime ;;
    stop) rm -f runtime ;;
    *) exit 2 ;;
esac
''', encoding="utf-8", newline="\n")
        init.chmod(0o755)
        helper = self.source / "helper.sh"
        helper.write_text((MODULE / "service-control/helper.sh").read_text().replace(
            "/etc/init.d/watchcat", init.as_posix()), encoding="utf-8", newline="\n")
        def action(name):
            result = subprocess.run([BASH, str(helper), name], capture_output=True, encoding="utf-8")
            self.assertEqual(result.returncode, 0, result.stderr)
            return result.stdout
        self.assertIn("Boot: disabled", action("status"))
        self.assertIn("Runtime: stopped", action("enable"))
        self.assertIn("Boot: enabled", action("start"))
        self.assertIn("Runtime: running", action("disable"))
        self.assertIn("Boot: disabled", action("restart"))
        self.assertIn("Runtime: stopped", action("stop"))


if __name__ == "__main__":
    unittest.main()
