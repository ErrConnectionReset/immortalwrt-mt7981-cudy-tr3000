import os
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / ".github/rust-cache.py"


@unittest.skipUnless(os.name == "posix" and shutil.which("make"), "requires GNU make")
class RustCacheTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.env = dict(os.environ, GITHUB_WORKSPACE=str(ROOT), RUNNER_TEMP=temp.name,
                        GITHUB_OUTPUT="outputs", GITHUB_STEP_SUMMARY="summary",
                        RUST_DIST_CACHE=str(self.root / "cache"), REPO_URL="test",
                        DEVICE_INPUT="all", TR_RUST_DEVICE="256M")
        self.run_cmd("git", "init", "-q")
        self.run_cmd("git", "-c", "user.name=Test", "-c", "user.email=test@example.com",
                     "commit", "-q", "--allow-empty", "-m", "test")
        feed = self.root / "feeds/packages/lang/rust"
        feed.mkdir(parents=True)
        link = self.root / "package/feeds/packages/rust"
        link.parent.mkdir(parents=True)
        link.symlink_to(feed)
        self.recipe = feed / "Makefile"
        self.recipe.write_text("""HOST_BUILD_DIR:=build
RUSTC_HOST_ARCH:=x86_64-unknown-linux-gnu
RUSTC_TARGET_ARCH:=aarch64-unknown-linux-musl
define Host/Compile
	python3 $(HOST_BUILD_DIR)/x.py dist build-manifest rustc rust-std cargo
endef
define Host/Install
	cd $(HOST_BUILD_DIR)/build/dist ; for targz in *.tar.gz; do echo "$$$$targz"; done
endef
define HostBuild
all:
	$(call Host/Compile)
	$(call Host/Install)
endef
$(eval $(call HostBuild))
""")
        self.dist = self.root / "build/build/dist"
        self.dist.parent.mkdir(parents=True)
        (self.root / "build/x.py").write_text("""from pathlib import Path
Path('compiled').touch()
d=Path('build/build/dist')
d.mkdir(exist_ok=True)
for name in ['rustc-1-x86_64-unknown-linux-gnu', 'cargo-1-x86_64-unknown-linux-gnu',
             'rust-std-1-x86_64-unknown-linux-gnu', 'rust-std-1-aarch64-unknown-linux-musl']:
    (d / (name+'.tar.gz')).write_bytes(b'test')
""")
        shutil.copy(ROOT / "config/256m.config", self.root / ".config")

    def run_cmd(self, *args, ok=True):
        result = subprocess.run(args, env=self.env, cwd=self.root, capture_output=True, text=True)
        self.assertEqual(result.returncode == 0, ok, result.stdout + result.stderr)
        return result.stdout

    def prepare(self):
        self.run_cmd(sys.executable, SCRIPT, "prepare")
        self.env["TR_RUST_KEY"] = (self.root / "outputs").read_text().strip().split("=")[1]
        self.run_cmd(sys.executable, SCRIPT, "check")
        self.env["TR_RUST_ACTIVE"] = "1"

    def test_restore_and_corruption(self):
        self.prepare()
        self.run_cmd("make", "-f", self.recipe)
        self.run_cmd(sys.executable, SCRIPT, "report")
        self.assertIn("ready=true", (self.root / "outputs").read_text())
        self.env["TR_RUST_HIT"] = "true"
        (self.root / "compiled").unlink()
        shutil.rmtree(self.dist)
        self.assertIn("cargo-1-", self.run_cmd("make", "-f", self.recipe))
        self.assertFalse((self.root / "compiled").exists())
        shutil.rmtree(self.dist)
        next((self.root / "cache").glob("cargo-*.tar.gz")).write_bytes(b"bad")
        self.run_cmd("make", "-f", self.recipe)
        self.assertTrue((self.root / "compiled").exists())

    def test_profile_and_build_failure(self):
        self.prepare()
        shutil.copy(ROOT / "config/128m.config", self.root / ".config")
        self.run_cmd(sys.executable, SCRIPT, "check", ok=False)
        (self.root / "build/x.py").write_text("raise SystemExit(1)")
        self.run_cmd("make", "-f", self.recipe, ok=False)
        self.assertFalse((self.root / "rust-ready").exists())

    def test_migrate_verified_legacy(self):
        self.prepare()
        self.env["TR_RUST_KEY"] = "rust-host-v1-test"
        self.run_cmd("make", "-f", self.recipe)
        (self.root / "rust-ready").unlink()
        (self.root / "compiled").unlink()
        shutil.rmtree(self.dist)
        self.env.update(TR_RUST_HIT="true", TR_RUST_LEGACY="rust-host-v1-test",
                        TR_RUST_KEY="rust-host-v2-test")
        self.run_cmd("make", "-f", self.recipe)
        self.assertFalse((self.root / "compiled").exists())
        self.assertTrue((self.root / "rust-ready").exists())
        data = json.loads((self.root / "cache/manifest.json").read_text())
        self.assertEqual(data["key"], self.env["TR_RUST_KEY"])

    def test_rules_fingerprint(self):
        original = self.recipe.read_text()
        self.prepare()
        key = self.env["TR_RUST_KEY"]
        for name, same in [("README", True), ("toolchain/gcc/Makefile", False)]:
            file = self.root / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text("change")
            self.run_cmd("git", "add", name)
            self.run_cmd("git", "-c", "user.name=Test", "-c", "user.email=test@example.com",
                         "commit", "-qm", "change")
            self.recipe.write_text(original)
            (self.root / "outputs").unlink()
            self.prepare()
            self.assertEqual(key == self.env["TR_RUST_KEY"], same)

    def test_skip_128m(self):
        self.env["DEVICE_INPUT"] = "128M-Ubootmod"
        self.run_cmd(sys.executable, SCRIPT, "prepare")
        self.assertFalse((self.root / "outputs").exists())
