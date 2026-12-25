import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
GO = ROOT / ".github/go-cache.py"
HOST = ROOT / ".github/host-cache.py"


@unittest.skipUnless(os.name == "posix" and shutil.which("make"), "Linux build tests")
class HostCacheTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.env = dict(os.environ, GITHUB_WORKSPACE=str(ROOT), GO_HOST_CACHE=tmp.name + "/cache",
                        RUNNER_TEMP=tmp.name, TR_GO_BUILD_CACHE=tmp.name + "/go-build",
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

    def test_perl_collection_retry_and_reuse(self):
        build = self.root / "build"
        build.mkdir()
        prefix = self.root / "staging_dir/hostpkg"
        cache = self.root / "host-cache"
        self.env.update(RUNNER_TEMP=str(self.root), TR_HOST_CACHE=str(cache),
                        TR_PERL_KEY="test", TR_HOST_DEVICE="256M")
        installer = build / "miniperl"
        installer.write_text("""#!/bin/sh
test "$1" = installperl || exit 1
case "$2" in
    --destdir=*) ;;
    *) echo "Unknown option: $2"; exit 2 ;;
esac
echo "模拟隔离安装失败" >&2
exit 3
""")
        installer.chmod(0o755)
        args = (sys.executable, HOST, "perl-collect", build, prefix)
        self.cmd(*args)
        self.assertFalse((cache / "perl").exists())
        self.assertFalse((self.root / "outputs").exists())
        report = (self.root / "host-events").read_text()
        self.assertIn("隔离安装退出码 3", report)
        self.assertIn("模拟隔离安装失败", report)

        # 第二机型允许重试同一份归档，成功后再次调用不会覆盖已有结果。
        installer.write_text(f"""#!/bin/sh
case "$2" in
    --destdir=*) dest=${{2#--destdir=}} ;;
    *) exit 2 ;;
esac
mkdir -p "$dest{prefix}/usr/bin"
cp /bin/true "$dest{prefix}/usr/bin/perl"
""")
        shutil.copy2("/bin/true", build / "generate_uudmap")
        (prefix / "usr/bin").mkdir(parents=True)
        shutil.copy2("/bin/true", prefix / "usr/bin/perl")
        shutil.copy2("/bin/true", prefix / "usr/bin/generate_uudmap")
        self.env["TR_HOST_DEVICE"] = "128M"
        self.cmd(*args)
        manifest = cache / "perl/manifest.json"
        self.assertTrue(manifest.is_file())
        self.assertEqual((self.root / "outputs").read_text(), "perl_ready=true\n")
        original = manifest.read_bytes()
        installer.unlink()
        self.cmd(*args)
        self.assertEqual(manifest.read_bytes(), original)
        self.assertEqual((self.root / "outputs").read_text(), "perl_ready=true\n")

    def test_perl_restore_relinks_outside_source_tree(self):
        source = self.root / "build/perl-5.40.5"
        (source / "relink").mkdir(parents=True)
        (source / "relink/Makefile.PL").write_text("relink recipe\n")
        (source / "config_h.SH").touch()
        (source / "perl.h").touch()
        recipe = self.root / "feeds/packages/lang/perl/Makefile"
        recipe.parent.mkdir(parents=True)
        recipe.write_text("""define Host/Install
	$(MAKE) -C $(HOST_BUILD_DIR)/relink clean || true
	(cd $(HOST_BUILD_DIR)/relink && $(HOST_PERL_PREFIX)/bin/perl Makefile.PL)
	$(call perlmod/host/relink,$(HOST_BUILD_DIR)/relink)
endef
define perlmod/host/relink
	test "$(1)" = "$(HOST_BUILD_DIR)-cache-relink"
	test -f "$(1)/Makefile.PL"
endef
define HostBuild
all:
	$(call Host/Install)
endef
$(eval $(call HostBuild))
""")
        cache = self.root / "host-cache"
        bin_dir = cache / "perl/tree/usr/bin"
        bin_dir.mkdir(parents=True)
        for name in ("perl", "generate_uudmap"):
            shutil.copy2("/bin/true", bin_dir / name)
        lib = bin_dir.parent / "lib"
        lib.mkdir()
        (lib / "readonly.pm").write_text("cached")
        (lib / "readonly.pm").chmod(0o444)
        self.env.update(RUNNER_TEMP=str(self.root), TR_HOST_CACHE=str(cache),
                        TR_PERL_KEY="test", TR_PERL_HIT="true", TR_HOST_ACTIVE="1",
                        TR_HOST_DEVICE="256M")
        code = """import hashlib, json, runpy, sys
from pathlib import Path
ns = runpy.run_path(sys.argv[1])
recipe = Path(ns['TOOLS']['perl'][0]) / 'Makefile'
ns['TOOLS']['perl'] = (*ns['TOOLS']['perl'][:3], hashlib.sha256(recipe.read_bytes()).hexdigest())
manifest = Path(ns['CACHE']) / 'perl/manifest.json'
manifest.write_text(json.dumps(ns['verify']('perl')))
ns['enable']('perl')
"""
        self.cmd(sys.executable, "-c", code, HOST)
        prefix = self.root / "staging_dir/hostpkg"
        for model in ("256M", "128M", "128M-Ubootmod"):
            self.env["TR_HOST_DEVICE"] = model
            self.cmd("make", "-sf", recipe, f"HOST_BUILD_DIR={source}",
                     f"HOST_PERL_PREFIX={prefix}/usr")
            self.assertFalse(Path(str(source) + "-cache-relink").exists())
            self.assertEqual((prefix / "usr/lib/readonly.pm").read_text(), "cached")
            self.assertEqual((prefix / "usr/lib/readonly.pm").stat().st_mode & 0o777, 0o444)
