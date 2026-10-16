import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
GIT = shutil.which("git")
GIT_BASH = Path(GIT).resolve().parent.parent / "bin/bash.exe" if GIT else None
BASH = str(GIT_BASH) if os.name == "nt" and GIT_BASH and GIT_BASH.is_file() else shutil.which("bash")


def prepare_source(root, packages=True, upstream_translation=False):
    files = {
        "feeds/packages/lang/rust/Makefile": "ci-llvm=true\n",
        "include/image.mk": "IMG_PREFIX:=$(SUBTARGET)\n",
    }
    (root / "package").mkdir(parents=True)
    if packages:
        files.update({
            "feeds/packages/libs/libxcrypt/Makefile": "include $(INCLUDE_DIR)/package.mk\n",
            "package/luci-app-openclash/root/usr/share/openclash/openclash_get_network.lua":
                "if rv.wan[o].dns[i] ~= rv.wan[o].gwaddr and rv.wan[o].dns[i] ~= rv.wan[o].ipaddr then\n",
            "package/luci-app-openclash/root/etc/init.d/openclash":
                'echo "# Interface LAN6" > "$resolv_file"\n',
        })
        (root / "feeds/luci/applications/luci-app-mwan3").mkdir(parents=True)
    if upstream_translation:
        files["feeds/luci/applications/luci-app-mwan3/po/zh_Hans/mwan3.po"] = (
            'msgid ""\nmsgstr ""\n"Content-Type: text/plain; charset=UTF-8\\n"\n'
            '\nmsgid "Mode Switch"\nmsgstr "existing upstream translation"\n')
    for name, content in files.items():
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8", newline="\n")


def run_entry(root, entry=None):
    return subprocess.run([BASH, str(entry or ROOT / "diy-part2.sh")], cwd=root,
                          capture_output=True, encoding="utf-8", timeout=60)


@unittest.skipUnless(BASH, "Bash is required to exercise source customizations")
class CustomizationTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="tr3000 customizations ")
        self.addCleanup(self.temporary.cleanup)
        self.source = Path(self.temporary.name)

    def test_source_fixes_and_package_owned_resources(self):
        prepare_source(self.source)
        result = run_entry(self.source)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertIn("ci-llvm=false", (self.source / "feeds/packages/lang/rust/Makefile").read_text())
        self.assertIn("--disable-werror", (self.source / "feeds/packages/libs/libxcrypt/Makefile").read_text())
        helper = self.source / "package/luci-app-openclash/root/usr/share/openclash/openclash_get_network.lua"
        self.assertNotIn(".gwaddr", helper.read_text())
        init = self.source / "package/luci-app-openclash/root/etc/init.d/openclash"
        self.assertIn('>> "$resolv_file"', init.read_text())
        package = self.source / "feeds/luci/applications/luci-app-mwan3"
        for feature, target in [("mode-switch", "mwan3-mode"), ("service-control", "mwan3-service-control")]:
            asset = ROOT / "customizations/packages/luci-app-mwan3" / feature / "helper.sh"
            self.assertEqual((package / "root/usr/sbin" / target).read_bytes(), asset.read_bytes())
        self.assertTrue((self.source / "files/etc/usbwan6-nat66.nft").is_file())
        self.assertTrue((self.source / "files/etc/uci-defaults/98-usb-tether-failover").is_file())
        self.assertFalse((self.source / "files/usr/sbin/mwan3-mode").exists())

    def test_existing_translation_and_repeat_application(self):
        prepare_source(self.source, upstream_translation=True)
        result = run_entry(self.source)
        self.assertEqual(result.returncode, 0, result.stderr)
        po = self.source / "feeds/luci/applications/luci-app-mwan3/po/zh_Hans/mwan3.po"
        before = po.read_bytes()
        self.assertIn(b'existing upstream translation', before)
        self.assertEqual(before.count(b'msgid "Mode Switch"'), 1)
        self.assertIn(b'msgid "Service Control"', before)
        result = run_entry(self.source)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(before, po.read_bytes())
        database = (self.source / "files/etc/smart_drivedb.h").read_text()
        self.assertEqual(database.count('"0x30de:0x1000"'), 1)

    def test_absent_optional_packages_are_skipped(self):
        prepare_source(self.source, packages=False)
        result = run_entry(self.source)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("luci-app-mwan3 source not found", result.stdout)
        self.assertIn("libxcrypt Makefile not found", result.stdout)
        self.assertTrue((self.source / "files/etc/uci-defaults/98-usb-tether-failover").is_file())

    def test_unknown_openclash_layout_is_preserved(self):
        prepare_source(self.source)
        target = self.source / "package/luci-app-openclash/root/etc/init.d/openclash"
        target.write_text("unknown upstream layout\n", encoding="utf-8")
        result = run_entry(self.source)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("unknown; leaving untouched", result.stdout)
        self.assertEqual(target.read_text(), "unknown upstream layout\n")

    def test_missing_local_resource_fails_the_entry(self):
        repository = self.source / "repository"
        repository.mkdir()
        shutil.copyfile(ROOT / "diy-part2.sh", repository / "diy-part2.sh")
        shutil.copytree(ROOT / "customizations", repository / "customizations")
        (repository / "customizations/packages/luci-app-mwan3/translations/additions.zh_Hans.po").unlink()
        source = self.source / "source"
        prepare_source(source)
        result = run_entry(source, repository / "diy-part2.sh")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("additions.zh_Hans.po", result.stderr)
        self.assertFalse((source / "files/etc/uci-defaults/98-usb-tether-failover").exists())

    def test_shell_and_json_syntax(self):
        for path in [ROOT / "diy-part2.sh", *sorted((ROOT / "customizations").rglob("*.sh"))]:
            result = subprocess.run([BASH, "-n", str(path)], capture_output=True,
                                    encoding="utf-8", timeout=30)
            self.assertEqual(result.returncode, 0, f"{path}: {result.stderr}")
        for path in (ROOT / "customizations").rglob("*.json"):
            json.loads(path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
