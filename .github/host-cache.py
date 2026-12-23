"""仅复用已核对过的 OpenWrt 主机工具安装树，不携带 build_dir 或 staging 标记。"""

import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys

TEMP = Path(os.environ["RUNNER_TEMP"])
ROOT = Path(os.environ["GITHUB_WORKSPACE"])
CACHE = Path(os.environ["TR_HOST_CACHE"])
# 已审核的配方。上游调整安装方式时自动退回源码，避免漏掉新增安装步骤。
TOOLS = {
    "gettext": ("package/libs/gettext-full", "hostpkg", "0.22.5",
                "f37d8dc71ad32e3d995918cd987cf4c4e2a1a0033001c32ba11a44ae15823203"),
    "cmake": ("tools/cmake", "host", "3.30.5",
              "9ca11f2157dd5c2c8a885745f66b5f4929fc34d32b1409e2ba823e49ec6a77ad"),
    "libunistring": ("package/libs/libunistring", "hostpkg", "1.2",
                     "76d9fc5ef92b1169928e9c79394e6485f7a63d86d7450180deb6213001892dd5"),
    "python3": ("feeds/packages/lang/python/python3", "hostpkg", "3.11.18",
                "e3e654e2dc26555131b45080538207b3e0012db38a5eee3f7351dd1d700101b4"),
    "perl": ("feeds/packages/lang/perl", "hostpkg", "5.40.5",
             "d86b20134a40fb7b8f75a6f8b0c68b908440327ebd7be69d44554a1e02073f1b"),
}


def log(name, message):
    print(name, message)
    with (TEMP / "host-events").open("a", encoding="utf-8") as out:
        print(f"- {name}：{message}", file=out)


def output(name, value):
    with open(os.environ["GITHUB_OUTPUT"], "a") as out:
        print(f"{name}={value}", file=out)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def profile(path):
    # 不把无关选包和机型名称放进主机工具键。共用目录时要求相关配置一致。
    return sorted(line for line in path.read_text().splitlines() if line.startswith((
        "CONFIG_HOST_", "CONFIG_TARGET_BOARD=", "CONFIG_TARGET_SUBTARGET=", "CONFIG_TARGET_ARCH_PACKAGES=",
        "CONFIG_BUILD_SUFFIX=", "CONFIG_CCACHE", "CONFIG_GCC_VERSION=", "CONFIG_USE_MUSL",
        "CONFIG_BUILD_NLS=", "CONFIG_PKG_ASLR_", "CONFIG_SDK=", "CONFIG_AUTOREMOVE=")))


def prepare():
    configs = {"256M": "256m", "128M": "128m", "128M-Ubootmod": "128muboot"}
    device = os.environ["DEVICE_INPUT"]
    paths_in = [ROOT / "config" / (configs[d] + ".config")
                for d in (configs if device == "all" else [device])]
    profiles = [profile(p) for p in paths_in]
    if not profiles[0] or any(p != profiles[0] for p in profiles):
        log("Host", "机型主机配置不一致，使用上游流程")
        return
    if sha(Path("include/host-build.mk")) != "b895fbf8f789a0cc48b87057e732b2e5af96ce72c7c2f1bec83be92461aadb19":
        log("Host", "上游 host-build.mk 变化，跳过复用")
        return
    def read(*args):
        return subprocess.check_output(args, text=True).strip()

    common = [str(Path.cwd()), os.environ["REPO_URL"], read("git", "rev-parse", "HEAD"),
              os.getenv("ImageOS"), platform.machine(), platform.libc_ver(), profiles[0],
              read("gcc", "-dumpfullversion"), read("g++", "-dumpfullversion"),
              read("dpkg-query", "-W", "libc6", "libstdc++6", "libssl-dev", "zlib1g-dev")]
    (TEMP / "host-profile").write_text(json.dumps(profiles[0]))
    for name, (directory, _, _, expected) in TOOLS.items():
        recipe = Path(directory) / "Makefile"
        if not recipe.is_file() or sha(recipe) != expected:
            log(name, "上游配方不匹配，保留源码构建")
            continue
        # 包含 DIY 后主机依赖的本地变更；无关 feeds 和普通软件包更新不影响复用。
        paths = ["tools", "include", "rules.mk", directory]
        if name == "gettext":
            paths += ["package/libs/libiconv-full", "package/libs/libunistring",
                      "package/libs/libxml2", "package/devel/gperf"]
        changes = read("git", "diff", "--binary", "HEAD", "--", *paths)
        extra = read("git", "ls-files", "--others", "--exclude-standard", "--", *paths)
        inputs = [common, expected, changes, [(p, sha(Path(p))) for p in extra.splitlines()]]
        # feeds 独立于主仓库更新，只为新增工具追加输入，不改变已有两个 V1 键。
        if name in ("python3", "perl"):
            link = Path("package/feeds/packages") / name
            if not link.exists() or not link.samefile(recipe.parent):
                log(name, "未安装对应 feed 或来源不同，跳过")
                continue
            files = list(recipe.parent.rglob("*"))
            if name == "python3":
                files.extend(recipe.parent.parent.glob("*.mk"))
                for dep in ("libffi", "bzip2", "readline"):
                    files.extend(Path("feeds/packages/libs", dep).rglob("*"))
            else:
                threads = {"CONFIG_PERL_THREADS=y" in p.read_text().splitlines() for p in paths_in}
                if len(threads) != 1:
                    log(name, "机型线程配置不同，跳过")
                    continue
                enabled = threads.pop()
                inputs.append(enabled)
                (TEMP / "perl-threads").write_text(json.dumps(enabled))
            inputs.append([(str(p), sha(p)) for p in sorted(files) if p.is_file()])
        output(name, f"{name}-host-v1-" + hashlib.sha256(json.dumps(inputs).encode()).hexdigest())


def verify(name, *, restored=False):
    tree = CACHE / name / "tree"
    if tree.is_symlink() or not tree.is_dir():
        raise ValueError("缺少独立安装目录")
    digest = hashlib.sha256()
    for path in sorted(tree.rglob("*")):
        rel = path.relative_to(tree)
        if rel.parts[0] == "stamp" or rel.parts[0].startswith("."):
            raise ValueError(f"非法安装路径 {rel}")
        if path.is_symlink():
            target = os.readlink(path)
            if os.path.isabs(target) or not path.resolve(strict=True).is_relative_to(tree):
                raise ValueError(f"越界链接 {rel}")
            value = "link:" + target
        elif path.is_file():
            value = sha(path)
        elif path.is_dir():
            continue
        else:
            raise ValueError(f"不支持的文件 {rel}")
        digest.update(f"{rel}\0{path.lstat().st_mode}\0{value}\0".encode())
    data = {"key": os.environ[f"TR_{name.upper()}_KEY"], "digest": digest.hexdigest()}
    manifest = CACHE / name / "manifest.json"
    if restored and json.loads(manifest.read_text()) != data:
        raise ValueError("清单或指纹不一致")
    return data


def perl_command(stage, args, **kwargs):
    # 默认 make 会隐藏成功任务的输出，将失败原因带入摘要，同时限制输出长度。
    try:
        result = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, errors="replace", **kwargs)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise ValueError(f"{stage}：{error}") from error
    if result.returncode:
        lines = result.stdout.strip().splitlines()
        detail = " | ".join(lines if len(lines) <= 12 else lines[:6] + ["..."] + lines[-6:])
        raise ValueError(f"{stage}退出码 {result.returncode}：{detail[:2000]}")


def smoke(name, prefix=None):
    # 等 make 构建好主机依赖库再试运行。失败时触发工作流原有的源码重试。
    tree = Path(prefix) if prefix else CACHE / name / "tree"
    if name == "libunistring":
        # 主机只安装静态库。实际编译链接一次，检测头文件缺失、损坏或架构不匹配。
        subprocess.run(["gcc", "-I" + str(tree / "include"), "-x", "c", "-", "-x", "none",
                        tree / "lib/libunistring.a", "-o", os.devnull], check=True, timeout=20,
                       input=b'#include <unistr.h>\nint main(void){return u8_strlen((const uint8_t*)"");}')
        return
    if name == "python3":
        subprocess.run([tree / "bin/python3.11", "-IB", "-c",
                        "import sys,sysconfig,ctypes,encodings,ssl,setuptools,pip,pathlib;"
                        "assert sys.version.split()[0]==sys.argv[1];"
                        "assert pathlib.Path(sys.prefix).resolve()==pathlib.Path(sys.argv[2]).resolve();"
                        "assert all(pathlib.Path(m.__file__).resolve().is_relative_to(sys.prefix) "
                        "for m in (pip,setuptools,ctypes,encodings))",
                        TOOLS[name][2], tree], timeout=30, check=True)
        return
    if name == "perl":
        # 清除外部 Perl 库路径，验证解释器实际从本次安装树加载核心模块。
        env = {k: v for k, v in os.environ.items() if k not in ("PERL5LIB", "PERLLIB", "PERL5OPT")}
        perl_command(f"Perl 运行校验 ({tree})", [
            tree / "usr/bin/perl", "-MCwd=abs_path", "-MConfig", "-MExtUtils::MakeMaker", "-e",
            'die "Perl version: $^V, expected $ARGV[0]" unless sprintf("%vd",$^V) eq $ARGV[0];'
            'for my $module ("Config.pm", "ExtUtils/MakeMaker.pm") {'
            'my $path = abs_path($INC{$module});'
            'die "$module loaded from $path, expected $ARGV[1]" unless index($path,$ARGV[1]) == 0;}',
            TOOLS[name][2], str((tree / "usr").resolve()) + "/"], timeout=20, env=env)
        if not os.access(tree / "usr/bin/generate_uudmap", os.X_OK):
            raise ValueError(f"缺少或不可执行：{tree / 'usr/bin/generate_uudmap'}")
        return
    programs = ["cmake", "ctest", "cpack"] if name == "cmake" else ["msgfmt", "xgettext", "msgmerge", "gettext"]
    for program in programs:
        version = subprocess.check_output([tree / "bin" / program, "--version"], timeout=10)
        if TOOLS[name][2].encode() not in version:
            raise ValueError(f"{program} 版本不匹配")


def collect(name, prefix):
    # DESTDIR 保留原始安装前缀。只取本工具的隔离安装结果，绝不扫描共享 staging_dir。
    base = CACHE / name
    (base / "dest" / prefix.lstrip("/")).rename(base / "tree")
    data = verify(name)
    if name == "perl":
        smoke(name, prefix)
    if name == "python3":
        for module in ("pip", "setuptools"):
            if not (base / "tree/lib/python3.11/site-packages" / module / "__init__.py").is_file():
                raise ValueError(f"隔离副本缺少 {module}")
    smoke(name)
    (base / "manifest.json").write_text(json.dumps(data))
    if name == "python3":
        return
    ready(name)


def ready(name):
    log(name, "源码安装完成，独立安装树校验通过")
    output(name + "_ready", "true")


def collect_perl(build_dir, prefix):
    base = CACHE / "perl"
    # 同一工作流的多个机型共享目录。已有归档时不重复收集，失败只清除本次创建的副本。
    try:
        CACHE.mkdir(parents=True, exist_ok=True)
        base.mkdir()
    except FileExistsError:
        return
    except OSError as error:
        log("perl", f"{os.environ['TR_HOST_DEVICE']} 无法创建收集目录：{error}；继续使用上游安装结果")
        return
    stage = "隔离安装"
    try:
        # Perl 5.40.5 的 Getopt::Long 禁用了长参数的单横线等号形式。
        # --destdir=... 只安装基础解释器及核心库，保留上游在共享目录中的扩展重链接流程。
        perl_command(stage, ["./miniperl", "installperl", f"--destdir={base / 'dest'}"],
                     cwd=build_dir, timeout=180)
        stage = "收集 generate_uudmap"
        shutil.copy2(Path(build_dir) / "generate_uudmap",
                     base / "dest" / prefix.lstrip("/") / "usr/bin/")
        stage = "安装树完整性及运行校验"
        collect("perl", prefix)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        log("perl", f"{os.environ['TR_HOST_DEVICE']} 缓存收集失败（{stage}）：{error}；继续使用上游安装结果")
        shutil.rmtree(base, ignore_errors=True)


def enable(name):
    directory, host, _, expected = TOOLS[name]
    recipe = Path(directory) / "Makefile"
    key = os.getenv(f"TR_{name.upper()}_KEY")
    if not key or sha(recipe) != expected:
        return
    base = CACHE / name
    prefix = Path.cwd() / "staging_dir" / host
    original = recipe.read_text()
    helper = 'python3 "$(GITHUB_WORKSPACE)/.github/host-cache.py"'
    if os.getenv(f"TR_{name.upper()}_HIT") == "true":
        verify(name, restored=True)
        copy = f'mkdir -p "{prefix}"\n\tcp -a "{base}/tree/." "{prefix}/"'
        prepare = "Host/Prepare = :"
        install = copy
        if name in ("python3", "perl"):
            upstream = original.split("define Host/Install\n")[1].split("\nendef")[0]
            if name == "python3":
                # 仍由上游清理旧模块、应用 pip/setuptools 补丁并写入本轮标记。
                # 重复安装时保留已有补丁标记对应的模块，避免用未打补丁的文件覆盖。
                copy = copy.replace("cp -a", "cp -an")
                install = upstream.replace("$(call Host/Install/Default)", copy).lstrip()
            else:
                # 保留源码提供的 Makefile.PL，但在源码树外重链接。
                # MakeMaker 会自动识别父级 Perl 源码树，误用尚未配置的 config.h 和 libperl.a。
                # 缓存命中时应使用已安装的 CORE 头文件与静态库，不能进入未编译的源码树。
                prepare = ""
                # installperl 将核心库设为只读。共享 staging 中再次安装时先解除旧文件链接，
                # 再复制归档文件，避免覆盖失败或通过硬链接改写其他文件。
                copy = copy.replace("cp -a ", "cp -a --remove-destination ")
                relink = "$(HOST_BUILD_DIR)-cache-relink"
                upstream_relink = upstream[upstream.index("$(MAKE) -C "):].replace(
                    "$(HOST_BUILD_DIR)/relink", relink)
                install = (copy + f'\n\tmkdir -p "{relink}"'
                           f'\n\tcp "$(HOST_BUILD_DIR)/relink/Makefile.PL" "{relink}/"'
                           + "\n\t" + upstream_relink
                           + f'\n\trm -rf "{relink}"')
            install += f'\n\t{helper} smoke {name} "{prefix}"'
        # 只替换主机构建方法，保留依赖图、安装后钩子及本轮 make 生成的标记。
        block = f"""
{prepare}
Hooks/HostConfigure/Pre := $(filter-out autoreconf_host,$(Hooks/HostConfigure/Pre))
Host/Configure = :
Host/Compile = :
define Host/Install
	python3 "$(GITHUB_WORKSPACE)/.github/host-cache.py" smoke {name}
	{install}
	python3 "$(GITHUB_WORKSPACE)/.github/host-cache.py" used {name} || true
endef
"""
        log(name, f"精确命中并校验通过，等待安装 `{key}`")
    else:
        # Python 在正式安装前隔离安装，避免 ensurepip 发现已安装版本后跳过写入。
        # 其余工具在正式安装后收集。两种情况都不改变原始安装是否成功的判定。
        hook = "HostCompile" if name == "python3" else "HostInstall"
        if base.exists():
            log(name, "恢复目录异常，跳过收集")
            return
        if name == "gettext":
            install = ("$(MAKE) -j1 -C $(HOST_BUILD_DIR) install SUBDIRS='$(PKG_SUBDIRS)' "
                       f'DESTDIR="{base}/dest" && ln -sf msgfmt "{base}/dest{prefix}/bin/gmsgfmt"')
        elif name == "cmake":
            install = f'DESTDIR="{base}/dest" $(NINJA) -C $(HOST_BUILD_DIR) install'
        elif name == "perl":
            install = f'{helper} perl-collect "$(HOST_BUILD_DIR)" "{prefix}"'
        else:
            install = f'$(MAKE) -C "$(HOST_BUILD_DIR)" install DESTDIR="{base}/dest"'
        if name == "perl":
            block = f"""
define TR/Collect
	{install}
endef
Hooks/{hook}/Post += TR/Collect
"""
        else:
            # 共享目录下重复执行 Host/Install 时不再收集。+ 保留 Ninja 的 jobserver 描述符。
            block = f"""
define TR/Collect
	+if [ ! -d "{base}" ]; then ( {install} && python3 "$(GITHUB_WORKSPACE)/.github/host-cache.py" collect {name} "{prefix}" ) || echo "Skipped {name} cache"; fi
endef
Hooks/{hook}/Post += TR/Collect
"""
        if name == "python3":
            block += f"""
define TR/CheckPython
	[ ! -f "{base}/manifest.json" ] || {helper} python-ready "{prefix}" || echo "Skipped Python cache"
endef
Hooks/HostInstall/Post += TR/CheckPython
"""
        log(name, f"未命中，按需源码构建 `{key}`")
    marker = "$(eval $(call HostBuild))"
    (TEMP / f"{name}.original").write_text(original)
    candidate = recipe.with_suffix(".tr-cache")
    candidate.write_text(original.replace(marker, "ifeq ($(TR_HOST_ACTIVE),1)\n" + block + "endif\n" + marker))
    candidate.replace(recipe)


def reset():
    # 单线程兜底前恢复原始配方。配方哈希变化使 OpenWrt 重新判定准备阶段。
    for name, (directory, _, _, _) in TOOLS.items():
        original = TEMP / f"{name}.original"
        if original.exists():
            shutil.copyfile(original, Path(directory) / "Makefile")
            log(name, "已恢复原始配方，后续使用源码流程")


if __name__ == "__main__":
    action, *args = sys.argv[1:]
    if action == "prepare":
        prepare()
    elif action == "enable":
        for tool in TOOLS:
            try:
                enable(tool)
            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
                log(tool, f"缓存不可用，保留上游配方（{error}）")
    elif action == "check":
        threads = TEMP / "perl-threads"
        mismatch = threads.exists() and (("CONFIG_PERL_THREADS=y" in Path(".config").read_text().splitlines())
                                         != json.loads(threads.read_text()))
        sys.exit(mismatch or profile(Path(".config")) != json.loads((TEMP / "host-profile").read_text()))
    elif action == "collect":
        collect(*args)
    elif action == "perl-collect":
        collect_perl(*args)
    elif action == "python-ready":
        smoke("python3", args[0])
        ready("python3")
    elif action == "smoke":
        try:
            smoke(*args)
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            if args[0] == "perl":
                log("perl", f"{os.environ['TR_HOST_DEVICE']} 缓存安装校验失败：{error}；交由上游源码重试")
            raise
    elif action == "used":
        log(args[0], os.environ["TR_HOST_DEVICE"] + " 已安装缓存工具")
    elif action == "reset":
        reset()
