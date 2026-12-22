"""只在 Rust 的 Host/Compile 复用分发包，保留上游准备、安装和时间戳规则。"""

import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(os.environ["GITHUB_WORKSPACE"])
TEMP = Path(os.environ["RUNNER_TEMP"])
CACHE = Path(os.environ["RUST_DIST_CACHE"])
FEED = Path("feeds/packages/lang/rust")
CONFIGS = {"256M": "256m", "128M": "128m", "128M-Ubootmod": "128muboot"}


def fingerprint(inputs):
    digest = hashlib.sha256(json.dumps(inputs).encode())
    for path in sorted(FEED.rglob("*")):
        if path.is_file():
            digest.update(str(path).encode() + b"\0" + hashlib.sha256(path.read_bytes()).digest())
    return digest


def legacy_key(inputs):
    # v1 将脚本全文纳入哈希。仅用固定版本原文重算旧键，不执行下载的文件。
    url = ("https://raw.githubusercontent.com/ErrConnectionReset/immortalwrt-mt7981-cudy-tr3000/"
           "586c8ad405ecc10e868e6a47266436d943702f57/.github/rust-cache.py")
    old = subprocess.run(["curl", "-fsSL", "--max-time", "10", url], capture_output=True)
    if hashlib.sha256(old.stdout).hexdigest() != "87d886fb8ac87b0824f49d9caa7db97bdde1526a726f20214158c8c509e5806b":
        return ""
    digest = fingerprint(inputs)
    digest.update(old.stdout)
    return "rust-host-v1-" + digest.hexdigest()


def log(message):
    print(message)
    with (TEMP / "rust-events").open("a") as out:
        print(f"- {os.getenv('TR_RUST_DEVICE', 'Rust')}：{message}", file=out)


def output(line):
    with open(os.environ["GITHUB_OUTPUT"], "a") as out:
        print(line, file=out)


def profile(path):
    lines = path.read_text().splitlines()
    if not {"CONFIG_PACKAGE_dufs=y", "CONFIG_PACKAGE_dufs=m"}.intersection(lines):
        return None
    if 'CONFIG_ARCH="aarch64"' not in lines or "CONFIG_USE_MUSL=y" not in lines:
        return None
    return sorted(line for line in lines if re.match(
        r"CONFIG_(ARCH=|CPU_TYPE=|TARGET_(ARCH_PACKAGES|OPTIMIZATION|SUFFIX|BOARD|SUBTARGET)=|"
        r"GCC_|BINUTILS_|LIBC=|MUSL_|USE_MUSL=|RUST_|PKG_CC_STACKPROTECTOR)", line))


def prepare():
    device = os.environ["DEVICE_INPUT"]
    devices = CONFIGS if device == "all" else [device]
    profiles = [profile(ROOT / "config" / (CONFIGS[d] + ".config")) for d in devices]
    active = [p for p in profiles if p]
    if not active or any(p != active[0] for p in active):
        print("未选择 dufs 或机型工具链配置不兼容，沿用原始构建。")
        return
    makefile = FEED / "Makefile"
    text = makefile.read_text()
    start, end = "define Host/Compile\n", "\nendef"
    if (text.count(start) != 1 or "dist build-manifest rustc rust-std cargo" not in text
            or "cd $(HOST_BUILD_DIR)/build/dist" not in text or "for targz in *.tar.gz" not in text
            or not Path("package/feeds/packages/rust").samefile(FEED)):
        print("Rust feed 构建格式不匹配，沿用原始构建。")
        return
    head, body = text.split(start)
    compile_cmd, tail = body.split(end, 1)
    if "\n" in compile_cmd.replace("\\\n", "") or "/x.py" not in compile_cmd:
        return

    # v2 只跟踪工具链和构建规则，不因上游文档、无线驱动或报告脚本更新而失效。
    inputs = [os.environ["REPO_URL"], subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
              os.environ.get("ImageOS"), platform.machine(), platform.libc_ver(), active[0],
              subprocess.check_output(["gcc", "-dumpfullversion"], text=True).strip()]
    tree = ["git", "ls-tree"]
    paths = ["--", "rules.mk", "include", "toolchain", "tools", "scripts", "config",
             "target/linux/mediatek/Makefile", "target/linux/mediatek/filogic/target.mk"]
    rules = subprocess.check_output(tree + ["HEAD"] + paths)
    key = "rust-host-v2-" + fingerprint([inputs[0], rules.hex(), *inputs[2:]]).hexdigest()
    if os.getenv("TR_RUST_MIGRATE") == "1":
        # #40 与 #42 共用同一份 v1。即使 HEAD 已前进，也必须证明原版本构建规则一致。
        baseline = "c377f2a9263b499a6656a290481e19a9824629ea"
        if inputs[1] != baseline:
            old = subprocess.run(tree + [baseline] + paths, capture_output=True)
            if old.returncode == 0 and old.stdout == rules:
                inputs[1] = baseline
        output("legacy=" + legacy_key(inputs))
    (TEMP / "rust-profile").write_text(json.dumps(active[0]))

    # 整个配方仍是一条 shell 命令。源码编译失败必须向 make 传递失败，缓存写入失败只告警。
    helper = 'python3 "$(GITHUB_WORKSPACE)/.github/rust-cache.py"'
    args = '"$(HOST_BUILD_DIR)/build/dist" "$(RUSTC_HOST_ARCH)" "$(RUSTC_TARGET_ARCH)"'
    wrapper = (
        f'\tif [ "$(TR_RUST_ACTIVE)" = 1 ] && {helper} restore {args}; then :; else \\\n'
        f'{compile_cmd} || exit 1; \\\n'
        f'\tif [ "$(TR_RUST_ACTIVE)" = 1 ]; then {helper} collect {args} || echo "Rust cache skipped"; fi; \\\n'
        '\tfi'
    )
    # 在目标目录内原子替换，写入失败时保持原配方可用。
    local = makefile.with_suffix(".cache-tmp")
    local.write_text(head + start + wrapper + end + tail)
    shutil.copymode(makefile, local)
    local.replace(makefile)
    output("key=" + key)
    log("分发包缓存键 " + key)


def check():
    if profile(Path(".config")) != json.loads((TEMP / "rust-profile").read_text()):
        log("未选择 dufs 或实际配置不匹配，交由上游处理")
        return False
    log("归档精确命中，等待构建校验" if os.getenv("TR_RUST_HIT") == "true" else "未命中，按需源码构建")
    return True


def manifest(directory, host, target):
    files = sorted(directory.glob("*.tar.gz"))
    for component, arch in [("rustc", host), ("cargo", host), ("rust-std", host), ("rust-std", target)]:
        if not any(f.name.startswith(component + "-") and f.name.endswith("-" + arch + ".tar.gz")
                   for f in files):
            raise ValueError(f"缺少 {component} ({arch})")
    hashes = {}
    for f in files:
        if f.is_symlink() or not f.is_file() or not f.stat().st_size:
            raise ValueError("无效分发包 " + f.name)
        digest = hashlib.sha256()
        with f.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        hashes[f.name] = digest.hexdigest()
    return {"key": os.environ["TR_RUST_KEY"], "files": hashes}


def restore(dist, host, target):
    if os.getenv("TR_RUST_HIT") != "true" or dist.exists():
        return False
    try:
        expected = json.loads((CACHE / "manifest.json").read_text())
        actual = manifest(CACHE, host, target)
        legacy = os.getenv("TR_RUST_LEGACY")
        if expected != dict(actual, key=legacy or actual["key"]):
            raise ValueError("缓存指纹或 SHA-256 不匹配")
        # 只向空缺位置复制，不覆盖其他机型或增量编译产生的文件。
        dist.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=dist.parent) as tmp:
            stage = Path(tmp) / "dist"
            stage.mkdir()
            for name in expected["files"]:
                shutil.copy2(CACHE / name, stage / name)
            stage.rename(dist)
    except (OSError, ValueError) as exc:
        log(f"校验或恢复失败，回退源码编译（{exc}）")
        return False
    if legacy:
        try:
            (CACHE / "manifest.json").write_text(json.dumps(actual))
            (TEMP / "rust-ready").touch()
            log("旧版分发包校验通过，构建成功后迁移到 v2")
        except OSError as exc:
            log(f"已恢复分发包，跳过转存（{exc}）")
    log(f"已复用 {len(expected['files'])} 个校验通过的 Rust 分发包，继续上游安装")
    return True


def collect(dist, host, target):
    if os.getenv("TR_RUST_HIT") == "true":
        log("本轮重新编译，已存在的缓存键不可覆盖")
        return
    data = manifest(dist, host, target)
    CACHE.mkdir(parents=True, exist_ok=True)
    for name in data["files"]:
        shutil.copy2(dist / name, CACHE / name)
    (CACHE / "manifest.json").write_text(json.dumps(data))
    log(f"源码构建完成，已收集 {len(data['files'])} 个分发包")
    (TEMP / "rust-ready").touch()


def report():
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as out:
        print("### 🦀 Rust 主机工具缓存\n", file=out)
        print((TEMP / "rust-events").read_text(), file=out)
    if (TEMP / "rust-ready").exists():
        output("ready=true")


if __name__ == "__main__":
    action = sys.argv[1]
    if action in ("restore", "collect"):
        result = {"restore": restore, "collect": collect}[action](Path(sys.argv[2]), *sys.argv[3:])
    else:
        result = {"prepare": prepare, "check": check, "report": report}[action]()
    sys.exit(1 if result is False else 0)
