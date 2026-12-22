"""复用 Go 主机编译结果，保留 feeds 的源码准备、补丁和安装步骤。"""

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
CACHE = Path(os.environ["GO_HOST_CACHE"])
FEED = Path("feeds/packages/lang/golang")
RECIPE = FEED / "golang/Makefile"
PARTS = ("bin", "pkg/tool", "pkg/include", "src")


def log(message):
    print(message)
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as out:
        print(f"\n- Go Host：{message}", file=out)


def files(root):
    digest = hashlib.sha256()
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            raise ValueError(f"不支持符号链接 {path}")
        if path.is_file():
            digest.update(str(path.relative_to(root)).encode() + b"\0")
            digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def prepare():
    names = {"256M": "256m", "128M": "128m", "128M-Ubootmod": "128muboot"}
    device = os.environ["DEVICE_INPUT"]
    configs = [(ROOT / "config" / (names[d] + ".config")).read_text()
               for d in (names if device == "all" else [device])]
    # 本项目由 frp 引入 Go。用户指定引导编译器或缓存位置时不接管。
    if not any(re.search(r"^CONFIG_PACKAGE_frp[cs]=[ym]$", c, re.M) for c in configs):
        return
    if any(re.search(r'^CONFIG_GOLANG_(EXTERNAL_BOOTSTRAP_ROOT|BUILD_CACHE_DIR)="[^"]', c, re.M)
           for c in configs):
        return
    if not Path("package/feeds/packages/golang").samefile(RECIPE.parent):
        return
    flags = sorted({line for c in configs for line in c.splitlines()
                    if line.startswith(("CONFIG_GOLANG_", "CONFIG_PKG_ASLR_", "CONFIG_TARGET_ARCH_PACKAGES="))})
    inputs = [os.environ["REPO_URL"], os.getenv("ImageOS"), platform.machine(), platform.libc_ver(),
              subprocess.check_output(["gcc", "-dumpfullversion"], text=True).strip(),
              subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
              flags, files(FEED)]
    key = "go-host-v1-" + hashlib.sha256(json.dumps(inputs).encode()).hexdigest()
    with open(os.environ["GITHUB_OUTPUT"], "a") as out:
        print("key=" + key, file=out)


def verify(root):
    for name in ("bin/go", "bin/gofmt", "pkg/tool/linux_amd64/compile", "pkg/tool/linux_amd64/link"):
        if not os.access(root / name, os.X_OK):
            raise ValueError(f"缺少可执行文件 {name}")
    return {"key": os.environ["TR_GO_KEY"], "digest": files(root)}


def enable():
    text = RECIPE.read_text()
    head, body = text.split("define Host/Compile\n")
    compile_cmd, tail = body.split("\nendef", 1)
    if ("GoCompiler/Host/Make" not in compile_cmd or "GoCompiler/Host/Install/Src" not in tail
            or "HOST_BUILD_DIR:=$(BUILD_DIR_HOST)/go-" not in head):
        log("配方变化，沿用源码编译")
        return
    helper = 'python3 "$(GITHUB_WORKSPACE)/.github/go-cache.py"'
    if os.getenv("TR_GO_HIT") == "true":
        try:
            if verify(CACHE / "host") != json.loads((CACHE / "manifest.json").read_text()):
                raise ValueError("清单不匹配")
        except (OSError, ValueError) as error:
            log(f"缓存校验失败，沿用源码编译（{error}）")
            return
        # 仅当 make 调用 Host/Compile 时才恢复。复制失败后仍可执行原始多行配方。
        compile_cmd = (f'\t{helper} restore "$(HOST_BUILD_DIR)" || ( \\\n'
                       + " && \\\n".join(line for line in compile_cmd.replace("\\\n", " ").splitlines()
                                         if line.strip()) + " )")
        log("归档校验通过，等待上游编译任务")
    else:
        compile_cmd += f'\n\t{helper} collect "$(HOST_BUILD_DIR)" || echo "Go cache skipped"'
        log("未命中，按需编译并收集")
    # Go 包默认使用 tmp/go-build，单独指定持久目录，不改变固件配置或重复缓存 dl/go-mod-cache。
    values = FEED / "golang-values.mk"
    old = values.read_text()
    if "$(TMP_DIR)/go-build" in old:
        values.write_text(old.replace("$(TMP_DIR)/go-build", "$(GO_HOST_CACHE)/gocache"))
    temp = RECIPE.with_suffix(".cache-tmp")
    temp.write_text(head + "define Host/Compile\n" + compile_cmd + "\nendef" + tail)
    temp.replace(RECIPE)


def collect(build):
    # 只保存安装所需的编译器、工具和含引导生成文件的源码，不携带任何 make 标记。
    with tempfile.TemporaryDirectory(dir=CACHE.parent) as tmp:
        stage = Path(tmp) / "host"
        for part in PARTS:
            shutil.copytree(build / part, stage / part)
        data = verify(stage)
        CACHE.mkdir(exist_ok=True)
        stage.rename(CACHE / "host")
    (CACHE / "manifest.json").write_text(json.dumps(data))
    log("已收集主机编译器，全部机型成功后保存")
    with open(os.environ["GITHUB_OUTPUT"], "a") as out:
        print("go_ready=true", file=out)


def restore(build):
    # 先在同一文件系统暂存，出错时恢复原目录，再由原始配方重新编译。
    with tempfile.TemporaryDirectory(dir=build) as tmp:
        stage = Path(tmp) / "host"
        shutil.copytree(CACHE / "host", stage)
        replaced = []
        try:
            for part in PARTS:
                dest = build / part
                dest.parent.mkdir(exist_ok=True)
                backup = Path(tmp) / dest.name
                if dest.exists():
                    dest.rename(backup)
                replaced.append((dest, backup))
                (stage / part).rename(dest)
        except OSError:
            for dest, backup in reversed(replaced):
                if dest.exists():
                    shutil.rmtree(dest)
                if backup.exists():
                    backup.rename(dest)
            raise
    log("已复用 Go 主机编译器，继续上游安装")


if __name__ == "__main__":
    actions = {"prepare": prepare, "enable": enable, "collect": collect, "restore": restore}
    actions[sys.argv[1]](*map(Path, sys.argv[2:]))
