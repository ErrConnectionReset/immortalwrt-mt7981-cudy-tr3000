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
    profiles = [profile(ROOT / "config" / (configs[d] + ".config"))
                for d in (configs if device == "all" else [device])]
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


def smoke(name):
    # 等 make 构建好主机依赖库再试运行。失败时触发工作流原有的源码重试。
    tree = CACHE / name / "tree"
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
    smoke(name)
    (base / "manifest.json").write_text(json.dumps(data))
    log(name, "源码安装完成，独立安装树校验通过")
    output(name + "_ready", "true")


def enable(name):
    directory, host, _, expected = TOOLS[name]
    recipe = Path(directory) / "Makefile"
    key = os.getenv(f"TR_{name.upper()}_KEY")
    if not key or sha(recipe) != expected:
        return
    base = CACHE / name
    prefix = Path.cwd() / "staging_dir" / host
    if os.getenv(f"TR_{name.upper()}_HIT") == "true":
        verify(name, restored=True)
        # 只替换主机构建方法，保留依赖图、安装后钩子及本轮 make 生成的标记。
        block = f"""
Host/Prepare = :
Hooks/HostConfigure/Pre := $(filter-out autoreconf_host,$(Hooks/HostConfigure/Pre))
Host/Configure = :
Host/Compile = :
define Host/Install
	python3 "$(GITHUB_WORKSPACE)/.github/host-cache.py" smoke {name}
	mkdir -p "{prefix}"
	cp -a "{base}/tree/." "{prefix}/"
	python3 "$(GITHUB_WORKSPACE)/.github/host-cache.py" used {name} || true
endef
"""
        log(name, f"精确命中并校验通过，等待安装 `{key}`")
    else:
        # 原始安装先完成。二次安装仅负责收集，失败不会使正常编译失败。
        if base.exists():
            log(name, "恢复目录异常，跳过收集")
            return
        if name == "gettext":
            install = ("$(MAKE) -j1 -C $(HOST_BUILD_DIR) install SUBDIRS='$(PKG_SUBDIRS)' "
                       f'DESTDIR="{base}/dest" && ln -sf msgfmt "{base}/dest{prefix}/bin/gmsgfmt"')
        else:
            install = f'DESTDIR="{base}/dest" $(NINJA) -C $(HOST_BUILD_DIR) install'
        # 共享目录下重复执行 Host/Install 时不再收集。+ 保留 Ninja 的 jobserver 描述符。
        block = f"""
define TR/Collect
	+if [ ! -d "{base}" ]; then ( {install} && python3 "$(GITHUB_WORKSPACE)/.github/host-cache.py" collect {name} "{prefix}" ) || echo "Skipped {name} cache"; fi
endef
Hooks/HostInstall/Post += TR/Collect
"""
        log(name, f"未命中，按需源码构建 `{key}`")
    marker = "$(eval $(call HostBuild))"
    original = recipe.read_text()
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
        sys.exit(profile(Path(".config")) != json.loads((TEMP / "host-profile").read_text()))
    elif action == "collect":
        collect(*args)
    elif action == "smoke":
        smoke(*args)
    elif action == "used":
        log(args[0], os.environ["TR_HOST_DEVICE"] + " 已安装缓存工具")
    elif action == "reset":
        reset()
