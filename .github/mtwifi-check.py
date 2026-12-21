"""核对 OpenWrt 实际打补丁记录及当前机型的 MTK 无线驱动产物。"""
import os
import subprocess
import sys
import tarfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "package-export"))
from collect import indexed_ipks

DRIVER = Path("package/mtk/drivers/mt_wifi")
PACKAGE = "kmod-mt_wifi"
TRACE = ".mtwifi-applied"


def instrument():
    # 使用上游脚本的专用副本，只在 patch 成功分支记录实际文件的摘要。
    # OpenWrt 每次重新准备源码都会清空 PKG_BUILD_DIR，旧记录也随之失效。
    makefile = DRIVER / "Makefile"
    runner = Path("scripts/patch-kernel.sh")
    if not makefile.is_file() or not runner.is_file():
        print("::warning::MTK WiFi patch runner unavailable")
        return
    script = runner.read_text()
    rules = makefile.read_text()
    # package-defaults.mk 在 include 时就展开 Build/Patch，必须在它之前指定 KPATCH。
    marker = "include $(INCLUDE_DIR)/package.mk"
    check = """    ${uncomp} ${i} | ${PATCH:-patch} -f -p1 -d ${targetdir}
    if [ $? != 0 ] ; then
        echo "Patch failed!  Please fix $i!"
	exit 1
    fi"""
    override = "KPATCH:=$(SCRIPT_DIR)/mtwifi-trace.sh"
    if script.count(check) != 1 or rules.count(marker) != 1:
        print("::warning::Unknown mt_wifi patch layout, leaving upstream unchanged")
        return
    trace = runner.with_name("mtwifi-trace.sh")
    record = f'    sha256sum "$i" >> "$targetdir/{TRACE}" || echo "MTK WiFi trace unavailable" >&2'
    trace.write_text(script.replace(check, check + "\n" + record))
    trace.chmod(0o755)
    if override not in rules:
        makefile.write_text(rules.replace(marker, override + "\n" + marker))


def applied(driver, start):
    baseline = (HERE / "mtwifi-security.sha256").read_text().splitlines()
    trace = driver / TRACE
    stamps = [p for p in driver.glob(".prepared*") if not p.name.endswith("_check")]
    if not trace.is_file() or len(stamps) != 1 or trace.stat().st_mtime_ns > stamps[0].stat().st_mtime_ns:
        return "⚠️ No verified prepare record"
    records = set()
    for line in trace.read_text().splitlines():
        digest, path = line.split(maxsplit=1)
        if Path(path).parent.resolve() == (DRIVER / "patches").resolve():
            records.add(f"{digest}  {Path(path).name}")
    # 明细只进入构建日志，避免三个机型的重复条目淹没 Release 中的配置对比。
    missed = []
    for line in baseline:
        name = line.split()[1]
        if line not in records:
            missed.append(name)
        print(f"{'OK' if line in records else 'Unconfirmed'}: {name}", file=sys.stderr)
    source = "reused" if trace.stat().st_mtime_ns < start else "new"
    count = f"{len(baseline) - len(missed)}/{len(baseline)} ({source})"
    if missed:
        return f"⚠️ {count}, unconfirmed: " + ", ".join(missed)
    return "✅ " + count


def check_outputs(config, target, root, start, stamp):
    # 按当前 profile 匹配，避免将 256M、128M 和 Ubootmod 互相误认。
    profile = config["CONFIG_TARGET_PROFILE"].removeprefix("DEVICE_").lower()
    manifests = [p for p in target.glob(f"*-{profile}.manifest") if p.stat().st_mtime_ns >= start]
    if len(manifests) != 1:
        raise ValueError("missing or ambiguous current profile manifest")
    versions = [line.split(" - ", 1)[1] for line in manifests[0].read_text().splitlines()
                if line.startswith(PACKAGE + " - ")]
    if len(versions) != 1:
        raise ValueError(f"{PACKAGE} not uniquely listed in {manifests[0].name}")
    arch = config["CONFIG_TARGET_ARCH_PACKAGES"]
    roots = [target / "packages", Path("bin/packages") / arch / "base"]
    ipk, version, _ = indexed_ipks(roots, PACKAGE, versions[0], arch)
    if stamp.is_file() and ipk.stat().st_mtime_ns < stamp.stat().st_mtime_ns:
        raise ValueError("indexed IPK predates driver build")
    # IPK 打包时可能剥离调试信息，比较打包后的模块与 rootfs，避免直接比较未剥离的 .ko。
    with tarfile.open(ipk) as archive:
        data = next((m for m in archive if m.isfile() and m.name.removeprefix("./") == "data.tar.gz"), None)
        if data is None:
            raise ValueError("missing IPK payload")
        with tarfile.open(fileobj=archive.extractfile(data), mode="r|gz") as files:
            for item in files:
                path = Path(item.name)
                if (item.isfile() and item.size and path.parts[:2] == ("lib", "modules")
                        and len(path.parts) == 4 and path.parts[2] != ".." and path.name == "mt_wifi.ko"):
                    if (root / path).read_bytes() != files.extractfile(item).read():
                        raise ValueError("IPK and rootfs mt_wifi.ko differ")
                    return f"✅ {version} (IPK, rootfs, manifest)"
    raise ValueError("mt_wifi.ko missing from IPK")


def report(device):
    config = {}
    for line in Path(".config").read_text().splitlines():
        if line.startswith("CONFIG_") and "=" in line:
            key, value = line.split("=", 1)
            config[key] = value.strip('"')
    state = config.get("CONFIG_PACKAGE_" + PACKAGE, "disabled")
    print(f"### MTK WiFi verification: {device}\n")
    print(f"- Config: `{PACKAGE}={state}`")
    if state not in ("y", "m"):
        print("- ⚠️ Driver disabled, application and inclusion not checked\n")
        return
    start = (Path(os.environ["RUNNER_TEMP"]) / "mtwifi-start").stat().st_mtime_ns
    board, sub = config["CONFIG_TARGET_BOARD"], config["CONFIG_TARGET_SUBTARGET"]
    # 从本轮 Make 配置取路径，不扫描其他架构或旧工具链遗留的构建目录。
    paths = subprocess.check_output(["make", "-s", "--no-print-directory", "val.BUILD_DIR"],
                                    text=True).splitlines()
    build = Path(paths[-1]) if paths else Path()
    if not build.is_absolute() or not build.is_dir():
        raise ValueError("cannot determine current OpenWrt build directory")
    driver = build / f"linux-{board}_{sub}" / "mt_wifi"
    print("- Security patch application: " + applied(driver, start))
    module = driver / "mt_wifi_ap/mt_wifi.ko"
    stamp = driver / ".built"
    built = (stamp.is_file() and module.is_file() and module.stat().st_size > 0
             and all(p.stat().st_mtime_ns <= stamp.stat().st_mtime_ns
                     for p in driver.glob(".prepared*")))
    if built:
        origin = "reused" if stamp.stat().st_mtime_ns < start else "new"
        print(f"- Driver compilation: ✅ mt_wifi.ko ({origin})")
    else:
        print("- Driver compilation: ⚠️ Missing module or stale/missing build stamp")
    if state == "m":
        print("- Firmware inclusion: skipped (module only)\n")
        return
    root = Path(config.get("CONFIG_TARGET_ROOTFS_DIR") or build) / f"root-{board}"
    try:
        result = check_outputs(config, Path("bin/targets") / board / sub, root, start, stamp)
    except (OSError, ValueError, KeyError, tarfile.TarError) as exc:
        result = f"⚠️ Unconfirmed: {exc}"
    print(f"- Firmware inclusion: {result}\n")


if __name__ == "__main__":
    if sys.argv[1] == "instrument":
        instrument()
    else:
        try:
            report(sys.argv[1])
        except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as exc:
            print(f"- ⚠️ Verification incomplete: {exc}\n")
