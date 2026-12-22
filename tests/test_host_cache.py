import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
GO = ROOT / ".github/go-cache.py"


@unittest.skipUnless(os.name == "posix" and shutil.which("make"), "Linux build tests")
class HostCacheTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.env = dict(os.environ, GITHUB_WORKSPACE=str(ROOT), GO_HOST_CACHE=tmp.name + "/cache",
                        GITHUB_OUTPUT="outputs", GITHUB_STEP_SUMMARY="report", TR_GO_KEY="test")

    def cmd(self, *args):
        return subprocess.run(args, env=self.env, cwd=self.root, capture_output=True,
                              check=True, text=True).stdout

    def test_go_cache(self):
        feed = self.root / "feeds/packages/lang/golang"
        recipe = feed / "golang/Makefile"
        recipe.parent.mkdir(parents=True)
        (feed / "golang-values.mk").write_text("dir:=$(TMP_DIR)/go-build")
        original = """HOST_BUILD_DIR:=$(BUILD_DIR_HOST)/go-$(PKG_VERSION)
HOST_BUILD_DIR:=build
GoCompiler/Host/Make=(touch compiled && mkdir -p build/bin build/src build/pkg/include build/pkg/tool/linux_amd64 && cd build && touch bin/go bin/gofmt pkg/tool/linux_amd64/compile pkg/tool/linux_amd64/link && chmod +x bin/* pkg/tool/linux_amd64/*)
define Host/Compile
	$(call GoCompiler/Host/Make)
endef
define Host/Install
	$(call GoCompiler/Host/Install/Src)
endef
define HostBuild
all:
	$(call Host/Compile)
	test -x build/bin/go
endef
$(eval $(call HostBuild))
"""
        for mode in ("cold", "warm", "corrupt"):
            recipe.write_text(original)
            self.env["TR_GO_HIT"] = "false" if mode == "cold" else "true"
            if mode == "corrupt":
                (self.root / "cache/host/bin/go").write_text("changed")
            self.cmd(sys.executable, GO, "enable")
            # 上游 Host/Prepare 在 Host/Compile 之前解包源码。
            (self.root / "build/src").mkdir(parents=True)
            self.cmd("make", "-sf", recipe)
            flag = self.root / "compiled"
            self.assertEqual(flag.exists(), mode != "warm")
            flag.unlink(missing_ok=True)
            shutil.rmtree(self.root / "build")

    def test_luajit_dependency(self):
        script = self.root / "scripts/package-metadata.pl"
        script.parent.mkdir()
        script.write_text('''# PACKAGE_${vdeps[0]}<PACKAGE_$pkgname
my ($pkgname,$only_dep,$depend) = @ARGV;
my $parent_condition = "PACKAGE_luajit2<PACKAGE_$pkgname";
my $condition = $parent_condition;
print $condition;
''')
        for _ in range(2):
            self.cmd("bash", ROOT / "customizations/packages/luajit/apply.sh")
        for name in ("dnsdist", "dnsdist-full", "snort3", "openappid", "knot-resolver"):
            self.assertEqual(self.cmd("perl", script, name, "1", "!riscv64"), "!PACKAGE_luajit2")
            self.assertEqual(self.cmd("perl", script, name, "0", "!riscv64"),
                             "PACKAGE_luajit2<PACKAGE_" + name)
