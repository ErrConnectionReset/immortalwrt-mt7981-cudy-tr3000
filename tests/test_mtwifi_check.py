import contextlib
import hashlib
import io
import os
import runpy
import shutil
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
CHECK = runpy.run_path(str(ROOT / ".github/mtwifi-check.py"))


def add_file(archive, name, body):
    item = tarfile.TarInfo(name)
    item.size = len(body)
    archive.addfile(item, io.BytesIO(body))


class MtWifiCheckTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(temp.name)
        self.build = Path.cwd() / "build"
        self.driver = self.build / "linux-mediatek_filogic/mt_wifi"
        self.driver.mkdir(parents=True)
        self.start = Path("mtwifi-start")
        self.start.touch()
        self.target = Path("bin/targets/mediatek/filogic")
        self.packages = self.target / "packages"
        self.packages.mkdir(parents=True)
        self.trace = self.driver / ".mtwifi-applied"
        self.baseline = (ROOT / ".github/mtwifi-security.sha256").read_text().splitlines()
        self.trace.write_text("".join(
            f"{digest}  {(CHECK['DRIVER'] / 'patches' / name).resolve()}\n"
            for digest, name in (line.split() for line in self.baseline)))
        self.prepared = self.driver / ".prepared_test"
        self.prepared.touch()

    def report(self, model="256m"):
        Path(".config").write_bytes((ROOT / f"config/{model}.config").read_bytes())
        output = io.StringIO()
        with patch.dict(os.environ, RUNNER_TEMP=str(Path.cwd())), \
                patch("subprocess.check_output", return_value=str(self.build)), \
                contextlib.redirect_stdout(output), contextlib.redirect_stderr(io.StringIO()):
            CHECK["report"](model)
        return output.getvalue()

    @unittest.skipUnless(os.name == "posix" and shutil.which("patch"), "requires POSIX patch")
    def test_record_only_successful_patches(self):
        package = CHECK["DRIVER"]
        package.mkdir(parents=True)
        makefile = package / "Makefile"
        makefile.write_text("include $(INCLUDE_DIR)/package.mk\n")
        runner = Path("scripts/patch-kernel.sh")
        runner.parent.mkdir()
        original = """#!/bin/sh
targetdir=$1
i=$2
uncomp=cat
    ${uncomp} ${i} | ${PATCH:-patch} -f -p1 -d ${targetdir}
    if [ $? != 0 ] ; then
        echo "Patch failed!  Please fix $i!"
	exit 1
    fi
"""
        runner.write_text(original)
        CHECK["instrument"]()
        CHECK["instrument"]()
        self.assertEqual(runner.read_text(), original)
        self.assertEqual(makefile.read_text().count("KPATCH:="), 1)
        self.trace.unlink()
        (self.driver / "test").write_text("old\n")
        diff = package / "test.patch"
        diff.write_text("--- a/test\n+++ b/test\n@@ -1 +1 @@\n-old\n+new\n")
        cmd = ["sh", "scripts/mtwifi-trace.sh", self.driver, diff]
        subprocess.run(cmd, check=True, capture_output=True)
        record = self.trace.read_bytes()
        self.assertIn(hashlib.sha256(diff.read_bytes()).hexdigest().encode(), record)
        diff.write_text("invalid patch\n")
        self.assertNotEqual(subprocess.run(cmd, capture_output=True).returncode, 0)
        self.assertEqual(self.trace.read_bytes(), record)

    def test_applied_reused_missing_and_incomplete_prepare(self):
        self.assertIn("18/18 (new)", self.report())
        os.utime(self.start, (2000000000, 2000000000))
        self.assertIn("18/18 (reused)", self.report("128m"))
        self.trace.write_text(self.trace.read_text().replace(self.baseline[0][:64], "0" * 64))
        self.prepared.touch()
        self.assertIn("17/18", self.report())
        self.prepared.rename(self.driver / ".prepared_test_check")
        self.assertIn("No verified prepare record", self.report())

    def test_current_manifest_package_and_module(self):
        module = self.driver / "mt_wifi_ap/mt_wifi.ko"
        module.parent.mkdir()
        module.write_bytes(b"unstripped")
        (self.driver / ".built").touch()
        path = "lib/modules/6.6.1/mt_wifi.ko"
        root_module = self.build / "root-mediatek" / path
        root_module.parent.mkdir(parents=True)
        root_module.write_bytes(b"stripped")
        data = io.BytesIO()
        with tarfile.open(fileobj=data, mode="w:gz") as archive:
            add_file(archive, "./" + path, root_module.read_bytes())
        ipk = self.packages / "kmod-mt_wifi_6.6.1-r1_aarch64_cortex-a53.ipk"
        with tarfile.open(ipk, "w:gz") as archive:
            add_file(archive, "./data.tar.gz", data.getvalue())
        (self.packages / "Packages").write_text(
            "Package: kmod-mt_wifi\nVersion: 6.6.1-r1\nArchitecture: aarch64_cortex-a53\n"
            f"Filename: {ipk.name}\nSHA256sum: {hashlib.sha256(ipk.read_bytes()).hexdigest()}\n")
        manifest = self.target / "image-cudy_tr3000-v1-256mb.manifest"
        manifest.write_text("kmod-mt_wifi - 6.6.1-r1\n")
        self.assertIn("IPK, rootfs, manifest", self.report())
        self.assertIn("current profile manifest", self.report("128m"))
        self.assertIn("current profile manifest", self.report("128muboot"))
        root_module.write_bytes(b"different")
        self.assertIn("IPK and rootfs mt_wifi.ko differ", self.report())
        ipk.write_bytes(b"invalid")
        self.assertIn("checksum mismatch", self.report())
        os.utime(manifest, (1, 1))
        self.assertIn("current profile manifest", self.report())
