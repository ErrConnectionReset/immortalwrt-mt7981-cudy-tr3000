"""为 dufs 的 Cargo 中间产物及 Ruby Host 安装树提供独立缓存。"""

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time


TEMP = Path(os.environ["RUNNER_TEMP"])
BASE = TEMP / "openwrt-package-build-cache"
RECIPES = {"cargo": Path("package/feeds/packages/dufs/Makefile"),
           "ruby": Path("package/feeds/packages/ruby/Makefile")}
RUBY_INSTALL = "\t$(call Host/Install/Default)"
LIMITS = {"cargo": 768, "ruby": 256}


def digest(path):
    with path.open("rb") as file:
        result = hashlib.sha256()
        for block in iter(lambda: file.read(1024 * 1024), b""):
            result.update(block)
        return result.hexdigest()


def signature(inputs):
    return hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()


def log(message):
    print(message, flush=True)
    with (TEMP / "package-build-cache-events").open("a", encoding="utf-8") as file:
        print("- " + message, file=file)


def output(name, value):
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as file:
        print(f"{name}={value}", file=file)


def capture(*args):
    return subprocess.check_output(args, text=True, timeout=60).strip()


def tool_config(path):
    return sorted(line for line in path.read_text().splitlines()
                  if line.startswith("CONFIG_") and not line.startswith("CONFIG_PACKAGE_"))


def eligible(kind):
    recipe = RECIPES[kind]
    upstream = Path("feeds/packages") / ("net/dufs" if kind == "cargo" else "lang/ruby")
    if not recipe.is_file() or not recipe.parent.samefile(upstream):
        return False
    original = recipe.read_text()
    if kind == "ruby":
        host_build = Path("include/host-build.mk")
        return (host_build.is_file() and digest(host_build) ==
                "b895fbf8f789a0cc48b87057e732b2e5af96ce72c7c2f1bec83be92461aadb19"
                and original.count("$(eval $(call HostBuild))") == 1
                and original.count(RUBY_INSTALL + "\nendef") == 1
                and "HOST_BUILD_DEPENDS:=yaml/host" in original
                and not re.search(r"^(define Host/Compile|Host/Compile\s*[:?+]?=)", original, re.M))
    rust = Path("feeds/packages/lang/rust/rust-package.mk")
    return (rust.is_file() and "include ../../lang/rust/rust-package.mk" in original
            and original.count("$(eval $(call BuildPackage,dufs))") == 1
            and original.count("PKG_HASH:=") == 1 and not re.search(r"^RUST_PKG_LOCKED\s*[:?+]?=\s*0", original, re.M)
            and "cargo install -v" in rust.read_text()
            and not re.search(r"^(define Build/Compile|Build/Compile\s*[:?+]?=)", original, re.M))


def prepare():
    kinds = [kind for kind in RECIPES if eligible(kind)]
    if not kinds:
        return
    # 两个新命名空间独立于已有 Rust 分发包、dl、ccache 和专项 Host 键。
    common = [str(Path.cwd()), os.environ["REPO_URL"], os.getenv("ImageOS"), os.uname().machine,
              capture("git", "rev-parse", "HEAD"), capture("gcc", "--version"),
              sorted(line for line in capture("dpkg-query", "-W", "-f",
                     "${binary:Package}\t${Version}\t${db:Status-Status}\n").splitlines()
                     if line.endswith("\tinstalled"))]
    configs = Path(os.environ["GITHUB_WORKSPACE"]) / "config"
    names = {"256M": "256m", "128M": "128m", "128M-Ubootmod": "128muboot"}
    device = os.environ["DEVICE_INPUT"]
    selected = names.values() if device == "all" else [names[device]]
    profiles = sorted({signature(tool_config(configs / (name + ".config"))) for name in selected})
    for kind in kinds:
        recipe = RECIPES[kind]
        # 跟踪 DIY 后的配方和依赖内容，并用 feed 提交隔离未显式枚举的依赖。
        paths = [recipe.parent.resolve(), Path("include"), Path("tools"), Path("scripts"), Path("rules.mk")]
        if kind == "cargo":
            paths += [Path("feeds/packages/lang/rust"), Path("toolchain")]
        else:
            paths += [Path("feeds/packages/libs/libyaml"), Path("feeds/packages/libs/yaml")]
        files = [path for root in paths for path in ([root] if root.is_file() else sorted(root.rglob("*")))
                 if path.is_file() and not path.is_symlink()]
        inputs = [common, capture("git", "-C", "feeds/packages", "rev-parse", "HEAD"),
                  profiles if kind == "cargo" else [], [(str(path), digest(path)) for path in files]]
        output(kind, f"openwrt-{kind}-build-v1-{signature(inputs)}")


def edit_recipe(kind, text):
    helper = 'python3 "$(GITHUB_WORKSPACE)/.github/package-build-cache.py"'
    if kind == "cargo":
        marker = "$(eval $(call BuildPackage,dufs))"
        # 仅改 dufs。由 Cargo 检查 crate 新鲜度，并始终执行上游 cargo install。
        hook = f"""define Build/Compile
$(subst cargo install -v,{helper} cargo cargo install -v,$(call Build/Compile/Cargo))
endef
"""
        return text.replace(marker, hook + marker, 1)
    marker = "$(eval $(call HostBuild))"
    # 保留上游配方的 prepare/configure 和 stamp。安装成功后才跳过 Ruby Host 源码编译。
    ruby_inputs = '"$(HOST_BUILD_PREFIX)" "$(GNU_HOST_NAME)" "$(HOST_CFLAGS)" "$(HOST_CPPFLAGS)" "$(HOST_LDFLAGS)" "$(YEAR_2038)"'
    hook = f"""define Host/Compile
	+if {helper} ruby-restore "$(HOST_BUILD_DIR)" {ruby_inputs}; then :; else \\
		$(patsubst +%,%,$(strip $(call Host/Compile/Default))); \\
	fi
endef
"""
    # 只收集带 DESTDIR 的 Ruby 安装结果，避免把共享 staging 中的其他 Host 工具带入缓存。
    install = f"""	+if ! test -f "$(HOST_BUILD_DIR)/.tr-ruby-restored"; then \\
		$(patsubst +%,%,$(strip $(call Host/Install/Default))); \\
	fi
	+if ! test -f "$(HOST_BUILD_DIR)/.tr-ruby-restored" && {helper} ruby-can-save; then \\
		{helper} ruby-collect {ruby_inputs} -- $(MAKE) -C "$(HOST_BUILD_DIR)" install || true; \\
	fi"""
    text = text.replace("define Host/Install\n", "define Host/Install\n"
                        '\tif test ! -f "$(HOST_BUILD_DIR)/.tr-ruby-restored"; then rm -f $(STAGING_DIR_HOSTPKG)/bin/rake; fi\n', 1)
    text = text.replace("\trm -f $(STAGING_DIR_HOSTPKG)/bin/rake\n", "", 1)
    return text.replace(RUBY_INSTALL, install, 1).replace(marker, hook + marker, 1)


def instrument():
    for kind, link in RECIPES.items():
        if not key(kind):
            continue
        if not eligible(kind):
            log(f"{kind}：当前配方与准备阶段不匹配，未接入缓存。")
            continue
        path = link.resolve()
        backup = TEMP / ("original-" + kind + "-recipe")
        candidate = path.with_name("Makefile.tr-package-cache")
        shutil.copy2(path, backup)
        try:
            candidate.write_text(edit_recipe(kind, path.read_text()))
            shutil.copymode(path, candidate)
            candidate.replace(path)
            if kind == "ruby":
                log("Ruby Host：已接入配方，等待 OpenWrt 调度。")
        finally:
            candidate.unlink(missing_ok=True)


def reset():
    for kind, link in RECIPES.items():
        backup = TEMP / ("original-" + kind + "-recipe")
        if backup.is_file():
            shutil.copy2(backup, link.resolve())
            backup.unlink()


def key(kind):
    return os.getenv(f"TR_{kind.upper()}_BUILD_KEY")


def tree_manifest(root, kind):
    if root.is_symlink() or not root.is_dir():
        raise ValueError("缓存安装树路径无效")
    total = 0
    entries = []
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root)
        if path.is_symlink():
            target = os.readlink(path)
            if os.path.isabs(target) or not (path.parent / target).resolve().is_relative_to(root.resolve()):
                raise ValueError(f"安装树链接越界：{relative}")
            entries.append((str(relative), target))
        elif path.is_file():
            total += path.stat().st_size
            if total > LIMITS[kind] * 2**20:
                raise ValueError(f"{kind} 缓存超过 {LIMITS[kind]} MiB")
            entries.append((str(relative), path.stat().st_mode, digest(path)))
        elif not path.is_dir():
            raise ValueError(f"不支持的缓存文件：{relative}")
    if not entries:
        raise ValueError("缓存为空")
    return signature(entries)


def ruby_command(stage, command, **kwargs):
    # OpenWrt 会隐藏成功 Host 任务的输出，将失败阶段、退出码和末尾诊断保留到汇总。
    try:
        result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, errors="replace", close_fds=False, **kwargs)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise ValueError(f"{stage}：{error}") from error
    if result.returncode:
        detail = " | ".join(result.stdout.strip().splitlines()[-12:])[-2400:]
        raise ValueError(f"{stage}退出码 {result.returncode}：{detail or '无子进程输出'}")


def ruby_smoke(tree):
    env = {name: value for name, value in os.environ.items() if name not in ("RUBYLIB", "RUBYOPT", "GEM_HOME", "GEM_PATH")}
    libs = sorted(p for p in (tree / "lib/ruby").glob("[0-9]*") if p.is_dir())
    for directory in libs:
        paths = [directory, *sorted(p for p in directory.iterdir() if p.is_dir() and (p / "rbconfig.rb").is_file())]
        env["RUBYLIB"] = os.pathsep.join(map(str, paths))
        # Ruby 依据 rbconfig.rb 的实际位置计算 prefix。DESTDIR 树和恢复前的归档都应指向试运行目录。
        ruby_command(f"Ruby 校验（{tree}）", [
            tree / "bin/ruby", "--disable-gems", "-rpsych", "-rrbconfig", "-e",
            "root=ARGV.fetch(0); prefix=RbConfig::CONFIG.fetch('prefix'); "
            "abort \"RbConfig prefix=#{prefix}, expected #{root}\" unless File.realpath(prefix) == root; "
            "%w[psych rbconfig].each { |m| "
            "f=$LOADED_FEATURES.find { |p| p.end_with?('/'+m+'.rb') }; "
            "abort \"#{m} loaded from #{f.inspect}, expected #{root}\" "
            "unless f && File.realpath(f).start_with?(root + '/') }; "
            "abort 'Psych YAML round trip failed' unless Psych.safe_load(Psych.dump([1])) == [1]",
            str(tree.resolve())], env=env, timeout=20)
        return
    raise ValueError("缺少 Ruby 标准库")


def ruby_restore(build, prefix, inputs):
    started = time.monotonic()
    marker = build / ".tr-ruby-restored"
    marker.unlink(missing_ok=True)
    archive = BASE / "ruby"
    if not key("ruby") or not (archive / "manifest.json").is_file():
        log("Ruby Host：无可用归档，执行上游源码编译。")
        return False
    manifest = json.loads((archive / "manifest.json").read_text())
    tree = archive / "tree"
    if manifest != [key("ruby"), inputs, tree_manifest(tree, "ruby")]:
        raise ValueError("Ruby 安装树指纹或完整性不匹配")
    # 上游 Host stamp 串行化本机型的安装。安装前先在隔离目录验证解释器和 Psych。
    ruby_smoke(tree)
    (prefix / "bin/rake").unlink(missing_ok=True)
    subprocess.run(["cp", "-a", str(tree) + "/.", str(prefix)], check=True)
    ruby_smoke(prefix)
    marker.touch()
    (TEMP / "ruby-cache-active").write_text(json.dumps([str(build), str(prefix)]))
    log(f"Ruby Host：已安装经校验的归档，跳过源码编译，耗时 {time.monotonic()-started:.1f}s。")
    return True


def ruby_collect(prefix, inputs, command):
    started = time.monotonic()
    log("Ruby Host：上游安装成功，开始 DESTDIR 隔离收集。")
    archive = BASE / "ruby"
    archive.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=archive.parent) as directory:
        candidate = Path(directory) / "archive"
        candidate.mkdir()
        dest = Path(directory) / "dest"
        ruby_command("Ruby Host 隔离安装", [*command, f"DESTDIR={dest}"])
        tree = dest / str(prefix).lstrip("/")
        ruby_smoke(tree)
        checksum = tree_manifest(tree, "ruby")
        tree.rename(candidate / "tree")
        (candidate / "manifest.json").write_text(json.dumps([key("ruby"), inputs, checksum]))
        candidate.rename(archive)
    log(f"Ruby Host：已收集并验证独立安装树，耗时 {time.monotonic()-started:.1f}s。")
    output("ruby_build_ready", "true")


def cargo(command):
    if "--path" not in command:
        return subprocess.call(command, close_fds=False)
    source = Path(command[command.index("--path") + 1])
    if (not key("cargo") or "--locked" not in command or not (source / "Cargo.lock").is_file()
            or os.getenv("RUSTC_WRAPPER") or os.getenv("CARGO_TARGET_DIR") or os.getenv("CARGO_BUILD_BUILD_DIR")):
        return subprocess.call(command, close_fds=False)
    # 每份实际工具链配置、锁文件和 Cargo 环境使用独立 target。Rust 锁文件及原始安装配方仍生效。
    env_inputs = {name: value for name, value in os.environ.items()
                  if name != "CARGO_MAKEFLAGS"
                  and name.startswith(("CARGO_", "RUST", "TARGET_", "CC_", "CXX_", "CFLAGS", "LDFLAGS"))}
    env_inputs.update({name: os.environ.get(name) for name in ("CC", "CXX", "AR")})
    config = Path(os.environ["GITHUB_WORKSPACE"]) / "openwrt/.config"
    # 包的选择由上游依赖图处理。以实际 Cargo 参数和工具链相关配置隔离产物。
    compiler = shutil.which(os.environ.get("TARGET_CC") or "gcc")
    if not compiler:
        return subprocess.call(command, close_fds=False)
    token = signature([key("cargo"), str(source.resolve()), tool_config(config), digest(source / "Cargo.lock"),
                       command, env_inputs, capture("rustc", "-vV"), capture("cargo", "-V"),
                       capture(compiler, "--version")])
    archive = BASE / "cargo"
    target = archive / token
    existed = target.is_dir()
    if archive.is_symlink() or target.is_symlink():
        log("Cargo：缓存路径异常，使用上游默认目录。")
        return subprocess.call(command, close_fds=False)
    env = dict(os.environ, CARGO_TARGET_DIR=str(target))
    start = time.monotonic()
    result = subprocess.call(command, env=env, close_fds=False)
    if result:
        if not existed:
            # 冷启动时沿用 Cargo 首次失败的结果，交给工作流的常规重试。
            return result
        log(f"Cargo：复用目录编译失败（退出码 {result}），重试上游默认目录。")
        shutil.rmtree(target, ignore_errors=True)
        return subprocess.call(command, close_fds=False)
    log(f"Cargo：{'载入已有 target，由 Cargo 判定哪些 crate 需要重编' if existed else '已生成新 target'}，耗时 {time.monotonic()-start:.1f}s。")
    if os.getenv("TR_CARGO_BUILD_HIT") != "true":
        # Cargo target 含指纹和中间文件，不缓存 pkg 安装结果。限制整份归档大小。
        try:
            total = sum(path.stat().st_size for path in archive.rglob("*") if path.is_file())
            if total <= LIMITS["cargo"] * 2**20:
                output("cargo_build_ready", "true")
            else:
                shutil.rmtree(target)
                log("Cargo：超过归档大小上限，跳过本次保存。")
        except OSError as error:
            log(f"Cargo：无法统计归档大小（{error}）。")
    return 0


def main(action, args):
    if action == "prepare":
        prepare()
    elif action == "instrument":
        instrument()
    elif action == "reset":
        reset()
    elif action == "fallback":
        reset()
        record = TEMP / "ruby-cache-active"
        if record.is_file():
            build, prefix = map(Path, json.loads(record.read_text()))
            # 回退只失效 Ruby 的标记，不清空共用 staging 和其他语言缓存。
            (build / ".tr-ruby-restored").unlink(missing_ok=True)
            (build / ".built").unlink(missing_ok=True)
            (prefix / "stamp/.ruby_installed").unlink(missing_ok=True)
            record.unlink()
    elif action == "ruby-restore":
        return 0 if ruby_restore(Path(args[0]), Path(args[1]), args[1:]) else 1
    elif action == "ruby-can-save":
        return 0 if key("ruby") and os.getenv("TR_RUBY_BUILD_HIT") != "true" and not (BASE / "ruby").exists() else 1
    elif action == "ruby-collect":
        separator = args.index("--")
        ruby_collect(Path(args[0]), args[:separator], args[separator + 1:])
    elif action == "cargo":
        return cargo(args)
    elif action == "report":
        events = TEMP / "package-build-cache-events"
        report = events.read_text(encoding="utf-8") if events.exists() else "本轮没有调用增强缓存的配方。"
        print(report)
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as file:
            print("### Rust/Cargo 与 Ruby Host 缓存\n", file=file)
            print(report, file=file)
    return 0


if __name__ == "__main__":
    action, *args = sys.argv[1:]
    try:
        sys.exit(main(action, args))
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        log(f"{action}：{error}，回退到上游配方。")
        sys.exit(subprocess.call(args, close_fds=False) if action == "cargo" else 1)
