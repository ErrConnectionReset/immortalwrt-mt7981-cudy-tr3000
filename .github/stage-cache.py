"""为 OpenWrt 的 tools 与交叉工具链阶段保存独立安装树。"""

import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import time


ROOT = Path.cwd()
STAGING = ROOT / "staging_dir"
TEMP = Path(os.environ["RUNNER_TEMP"])
CACHE = TEMP / "openwrt-stage-cache"
RULES = ROOT / "include/subdir.mk"
AUDITED_RULES = "3896d8f3b9f95cd8ec3ff8283f475746c48c60137e422d3158d6b62f8ce7a513"
LIMITS = {"tools": 512, "toolchain": 1024}


def run(*args, **kwargs):
    return subprocess.run(args, check=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          timeout=kwargs.pop("timeout", 120), **kwargs).stdout


def backup_path(stage):
    return STAGING / f".cache-{stage}-previous"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def log(message):
    print(message, flush=True)
    with (TEMP / "stage-cache-events").open("a", encoding="utf-8") as out:
        print("- " + message, file=out)


def output(name, value):
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
        print(f"{name}={value}", file=out)


def prepare():
    if digest(RULES.read_bytes()) != AUDITED_RULES:
        log("上游阶段规则与已审核版本不同，沿用源码构建。")
        return
    configs = Path(os.environ["GITHUB_WORKSPACE"]) / "config"
    names = {"256M": "256m", "128M": "128m", "128M-Ubootmod": "128muboot"}
    device = os.environ["DEVICE_INPUT"]
    selected = names.values() if device == "all" else [names[device]]
    profiles = [(configs / (name + ".config")).read_bytes() for name in selected]
    if any(line in config.splitlines() for config in profiles for line in
           (b"CONFIG_EXTERNAL_TOOLCHAIN=y", b"CONFIG_BUILDBOT=y", b"CONFIG_AUTOREMOVE=y", b"CONFIG_SDK=y")):
        log("所选配置包含需要上游管理的工具链模式，沿用源码构建。")
        return
    # 以实际主机环境及源码内容隔离归档。保留现有 ccache 和专项 Host 键。
    common = [
        str(ROOT), os.environ["REPO_URL"], os.getenv("ImageOS"), platform.machine(),
        platform.libc_ver(), [digest(config) for config in profiles],
        run("gcc", "--version").hex(), run("g++", "--version").hex(), run("ld", "--version").hex(),
        # 对主机依赖的完整版本清单取摘要，覆盖传递依赖。仅使用已安装项，不依赖 APT 索引。
        digest(b"\n".join(sorted(line for line in
            run("dpkg-query", "-W", "-f", "${binary:Package}\t${Version}\t${db:Status-Status}\n").splitlines()
            if line.endswith(b"\tinstalled")))),
    ]
    tools_paths = ["Makefile", "rules.mk", "include", "scripts", "config", "tools"]
    for stage, paths in (("tools", tools_paths),
                         ("toolchain", tools_paths + ["toolchain", "target/linux", "target/Makefile"])):
        # 同时跟踪上游已提交内容和 DIY 修改，避免仅用提交号漏掉本地补丁。
        tree = run("git", "ls-tree", "HEAD", "--", *paths)
        changes = run("git", "diff", "--binary", "HEAD", "--", *paths)
        extra = run("git", "ls-files", "-z", "--others", "--exclude-standard", "--", *paths)
        local = [(os.fsdecode(p), digest(Path(os.fsdecode(p)).read_bytes())) for p in extra.split(b"\0") if p]
        key = digest(json.dumps([common, tree.hex(), digest(changes), local]).encode())
        output(stage, f"openwrt-{stage}-v1-{key}")


def instrument():
    original = RULES.read_text()
    if digest(RULES.read_bytes()) != AUDITED_RULES:
        return
    marker = '\t@+$(SCRIPT_DIR)/timestamp.pl -n'
    end = '\t@touch $$($(1)/stamp-$(3))'
    if original.count(marker) != 1 or original.count(end) != 1:
        raise ValueError("无法定位上游阶段标记")
    # 仅接管两条聚合 compile 规则。命中后仍由上游生成当前时间的标记；
    # 未命中时继续执行原始时间戳判断，不拆分 make 或改变 jobserver。
    helper = 'python3 "$(GITHUB_WORKSPACE)/.github/stage-cache.py"'
    gate = '$(and $(filter 1,$(TR_STAGE_ACTIVE)),$(filter compile,$(3)),$(filter tools toolchain,$(1)))'
    # toolchain 聚合标记有 GCC 安装标记作为先决条件。它可以为空，但实际归档必须包含该标记。
    tools_stamp = '$$(tools/stamp-compile)'
    modified = original.replace(
        marker, f'\t@+$(if {gate},{helper} restore $(1) "$$@" "{tools_stamp}" || )$(SCRIPT_DIR)/timestamp.pl -n')
    modified = modified.replace(
        end, end + f'\n\t$(if {gate},@{helper} collect $(1) "$$@" "{tools_stamp}" || true)')
    (TEMP / "stage-subdir.original").write_text(original)
    RULES.write_text(modified)


def context(stage, stamp, tools_stamp):
    stamp = Path(stamp)
    tree = stamp.parent.parent
    valid = (tree.name == "host" and stamp.name.startswith(".tools_compile_")) if stage == "tools" else (
        tree.name.startswith("toolchain-") and stamp.name == ".toolchain_compile")
    if not valid or tree.parent != STAGING or stamp.parent.name != "stamp" or STAGING.is_symlink() or tree.is_symlink():
        raise ValueError("阶段目录不符合上游布局")
    key = os.getenv(f"TR_STAGE_{stage.upper()}_KEY")
    # 归档只用于首个机型。后续机型交回原有时间戳及增量判断。
    if not key or os.getenv("TR_STAGE_ACTIVE") != "1":
        raise ValueError("本轮未启用阶段缓存")
    config = (ROOT / ".config").read_text().splitlines()
    if any(line in config for line in ("CONFIG_EXTERNAL_TOOLCHAIN=y", "CONFIG_BUILDBOT=y",
                                       "CONFIG_AUTOREMOVE=y", "CONFIG_SDK=y")):
        raise ValueError("当前配置沿用上游构建")
    metadata = {"key": key, "tree": tree.name, "stamp": stamp.name,
                "config": digest("\n".join(sorted(line for line in config if line.startswith("CONFIG_"))).encode())}
    if stage == "toolchain":
        # 绑定实际 tools 内容，避免交叉编译器复用到不同的主机工具安装结果。
        dependency = Path(tools_stamp)
        host = STAGING / "host"
        if dependency.parent != host / "stamp" or not dependency.name.startswith(".tools_compile_") or not dependency.is_file():
            raise ValueError("缺少已完成的 tools 阶段")
        # 只有与当前规则和主机输入匹配的 tools 层才能支撑工具链复用。
        metadata["tools_key"] = os.environ["TR_STAGE_TOOLS_KEY"]
        metadata["tools_stamp"] = dependency.name
    return tree, metadata


def inventory(tree, stage, final):
    if tree.is_symlink() or not tree.is_dir():
        raise ValueError("缺少安装树")
    signature = hashlib.sha256()
    size = 0
    for path in sorted(tree.rglob("*")):
        rel = path.relative_to(tree)
        # prereq 每轮生成，时间和标记不参与工具链依赖的内容摘要。
        if rel == Path(".prereq-build"):
            continue
        if path.is_symlink():
            target = os.readlink(path)
            # 允许树内相对链接及指向最终安装路径的绝对链接。
            link = Path(os.path.normpath(final / rel.parent / target))
            if not link.is_relative_to(final) and (
                    stage != "tools" or not (final / rel).is_symlink() or os.readlink(final / rel) != target):
                raise ValueError(f"安装树含未验证的外部链接 {rel}")
            data = target
        elif path.is_file():
            size += path.stat().st_size
            if size > LIMITS[stage] * 2**20:
                raise ValueError(f"安装树超过 {LIMITS[stage]} MiB 上限")
            with path.open("rb") as src:
                file_hash = hashlib.sha256()
                for block in iter(lambda: src.read(1024 * 1024), b""):
                    file_hash.update(block)
            data = file_hash.hexdigest()
        elif path.is_dir():
            data = ""
        else:
            raise ValueError(f"不支持的文件类型 {rel}")
        signature.update(f"{rel}\0{path.lstat().st_mode}\0{data}\0".encode())
    return signature.hexdigest(), size


def smoke(stage, tree):
    env = dict(os.environ, PATH=str(STAGING / "host/bin") + ":" + os.environ["PATH"])
    if stage == "tools":
        for program, args in (("cmake", ("--version",)), ("ninja", ("--version",)),
                              ("flock", ("--version",))):
            run(str(tree / "bin" / program), *args, env=env, timeout=15)
    else:
        compilers = sorted((tree / "bin").glob("*-gcc"))
        if not compilers:
            raise ValueError("缺少目标 GCC")
        compiler = str(compilers[0])
        target = run(compiler, "-dumpmachine", env=env, timeout=15).decode().strip()
        arch = tree.name.split("-", 1)[1].split("_gcc-", 1)[0].split("_", 1)[0]
        if not target.startswith(arch + "-"):
            raise ValueError(f"交叉编译器目标不匹配 {target}")
        with tempfile.TemporaryDirectory(dir=TEMP) as directory:
            run(compiler, "-x", "c", "-", "-o", str(Path(directory) / "probe"),
                input=b"#include <stdio.h>\nint main(void) { return puts(\"probe\") < 0; }\n",
                env=env, timeout=30)


def restore(stage, stamp, tools_stamp=""):
    if os.getenv(f"TR_STAGE_{stage.upper()}_HIT") != "true":
        log(f"{stage}：无精确归档，交由上游增量判断或源码构建。")
        return False
    tree, metadata = context(stage, stamp, tools_stamp)
    start = time.monotonic()
    base = CACHE / stage
    manifest = json.loads((base / "manifest.json").read_text())
    archived = base / "tree"
    if any(manifest.get(name) != value for name, value in metadata.items()):
        raise ValueError("归档与实际 defconfig 或安装位置不匹配")
    checksum, size = inventory(archived, stage, tree)
    archived_stamp = archived / "stamp" / metadata["stamp"]
    if manifest.get("digest") != checksum or archived_stamp.is_symlink() or not archived_stamp.is_file():
        raise ValueError("归档完整性校验失败")
    if stage == "toolchain" and not (archived / "stamp/.gcc_final_installed").is_file():
        raise ValueError("归档缺少最终 GCC 安装标记")
    # 验证失败时回滚到恢复前的 staging。保留本轮刚生成的 prereq 文件。
    with tempfile.TemporaryDirectory(dir=STAGING) as directory:
        candidate = Path(directory) / "new"
        backup = backup_path(stage)
        if backup.exists() or backup.is_symlink():
            raise ValueError("本轮已有阶段恢复记录")
        run("cp", "-a", str(archived), str(candidate))
        had_tree = tree.exists()
        if had_tree:
            if stage == "tools":
                run("cp", "-an", str(tree) + "/.", str(candidate))
            tree.rename(backup)
        try:
            candidate.rename(tree)
            smoke(stage, tree)
        except (OSError, ValueError, subprocess.SubprocessError):
            if tree.exists():
                tree.rename(candidate)
            if had_tree:
                backup.rename(tree)
            raise
    (TEMP / f"stage-{stage}-restored").write_text(tree.name)
    log(f"{stage}：精确命中，已安装并通过试运行，安装树 {size/2**20:.1f} MiB，校验与安装 {time.monotonic()-start:.1f}s。")
    return True


def collect(stage, stamp, tools_stamp=""):
    if os.getenv(f"TR_STAGE_{stage.upper()}_HIT") == "true":
        return
    tree, metadata = context(stage, stamp, tools_stamp)
    base = CACHE / stage
    if base.exists():
        return
    if stage == "toolchain" and not (tree / "stamp/.gcc_final_installed").is_file():
        raise ValueError("缺少最终 GCC 安装标记")
    start = time.monotonic()
    # 只在该阶段成功后收集，目标包、内核、build_dir 和固件不进入归档。
    _, size = inventory(tree, stage, tree)
    smoke(stage, tree)
    CACHE.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=CACHE) as directory:
        candidate = Path(directory) / "archive"
        candidate.mkdir()
        run("cp", "-a", str(tree), str(candidate / "tree"))
        (candidate / "tree/.prereq-build").unlink(missing_ok=True)
        checksum, _ = inventory(candidate / "tree", stage, tree)
        (candidate / "manifest.json").write_text(json.dumps(dict(metadata, digest=checksum)))
        candidate.rename(base)
    log(f"{stage}：源码阶段完成，已收集 {size/2**20:.1f} MiB，校验与收集 {time.monotonic()-start:.1f}s。")
    output(stage + "_ready", "true")


def finish(rollback=False):
    # 只处理本轮确实安装过归档的目录。工具链先回滚，再还原依赖的 tools。
    for stage in ("toolchain", "tools"):
        record = TEMP / f"stage-{stage}-restored"
        if not record.is_file():
            continue
        name = record.read_text()
        if (stage == "tools" and name != "host") or (stage == "toolchain" and
                (not name.startswith("toolchain-") or Path(name).name != name)):
            raise ValueError("无效的阶段恢复记录")
        tree = STAGING / name
        backup = backup_path(stage)
        if rollback:
            # 将缓存安装树整个移出，再恢复原树。下一次 make 使用源码。
            with tempfile.TemporaryDirectory(dir=STAGING) as directory:
                tree.rename(Path(directory) / "cached")
                if backup.exists():
                    backup.rename(tree)
            log(f"{stage}：已撤销本轮缓存安装，重试沿用源码流程。")
        elif backup.exists():
            shutil.rmtree(backup)
        record.unlink()


if __name__ == "__main__":
    action, *args = sys.argv[1:]
    try:
        if action == "prepare":
            prepare()
        elif action == "instrument":
            instrument()
        elif action == "restore":
            sys.exit(0 if restore(*args) else 1)
        elif action == "collect":
            collect(*args)
        elif action == "reset":
            finish(rollback=True)
        elif action == "finish":
            finish()
        elif action == "report":
            events = TEMP / "stage-cache-events"
            with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as out:
                print("### 🧰 tools 与交叉工具链缓存\n", file=out)
                print(events.read_text() if events.exists() else "本轮未生成阶段缓存记录。", file=out)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        details = getattr(error, "output", b"") or b""
        log(f"{' '.join([action, *args[:1]])}：{error} {details.decode(errors='replace')[-500:]}，沿用源码流程。")
        sys.exit(1)
