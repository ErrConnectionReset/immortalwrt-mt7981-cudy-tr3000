"""在 OpenWrt 根目录采集分机型统计，临时接入上游计时器。"""

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time


def instrument():
    # 默认静默构建会丢弃 time.pl 的标准输出。沿用其测量值，不改变命令、输出或退出码。
    script = Path("scripts/time.pl")
    original = script.read_text()
    marker = "exit $exitcode;"
    if original.count(marker) != 1 or "my (undef, undef, $cuser, $csystem)" not in original:
        raise SystemExit("Unsupported scripts/time.pl")
    hook = r"""
    if ($ENV{TR_PACKAGE_TIMES} && $prefix =~ m{^time: ((?:package|tools)/[a-zA-Z0-9_+./-]+/(?:[a-zA-Z0-9_+.-]+-)?compile)$}) {
        my $task = $1;
        if (open(my $log, '>>', $ENV{TR_PACKAGE_TIMES})) {
            printf $log "%s\t%.2f\t%.2f\t%d\n", $task,
                ($sec2 - $sec) + ($usec2 - $usec) / 1000000, $cuser + $csystem, $exitcode;
            close $log;
        }
    }
    """
    candidate = script.with_name("time.pl.metrics")
    try:
        shutil.copy2(script, Path(os.environ["RUNNER_TEMP"]) / "time.pl.original")
        candidate.write_text(original.replace(marker, hook + marker))
        shutil.copystat(script, candidate)
        subprocess.run(["perl", "-c", str(candidate)], check=True)
        candidate.replace(script)
    finally:
        candidate.unlink(missing_ok=True)


def ranking(rows, title):
    if not rows:
        return f"本轮无可用的{title}计时记录。"
    lines = [f"#### {title}耗时前 15（独立调用，含重试，任务可重叠，不能相加）",
             "", "| 编译任务 | 经过时间 | CPU 秒 | 退出码 |", "| --- | ---: | ---: | ---: |"]
    for wall, task, cpu, code in sorted(rows, reverse=True)[:15]:
        lines.append(f"| `{task}` | {duration(round(wall))} | {cpu:.1f} | {code} |")
    return "\n".join(lines)


def packages(path, tools_restored=False):
    rows = []
    if path.exists():
        for line in path.read_text(errors="replace").splitlines():
            match = re.fullmatch(r"((?:package|tools)/[\w+./-]+compile)\t(\d+\.\d+)\t(\d+\.\d+)\t(\d+)", line)
            if match:
                task, wall, cpu, code = match.groups()
                rows.append((float(wall), task, float(cpu), code))
    # 保留软件包总榜。Host 是其子集，tools 单列，不能跨榜累加。
    packages = [r for r in rows if r[1].startswith("package/")]
    tools = [r for r in rows if r[1].startswith("tools/")]
    return "\n\n".join([
        ranking(packages, "软件包"),
        ranking([r for r in packages if r[1].endswith("/host-compile")], "软件包主机工具（Host）"),
        "主机工具（tools）阶段已从缓存恢复，本轮无独立编译任务。"
        if tools_restored and not tools else ranking(tools, "主机工具（tools）"),
    ])


def counters():
    # 首轮工具链尚未建立时使用系统 ccache，后续优先读取上游实际使用的版本。
    host = Path("staging_dir/host/bin/ccache")
    binary = str(host) if host.is_file() else "ccache"
    try:
        output = subprocess.check_output([binary, "--print-stats"], text=True)
        return dict(line.split() for line in output.splitlines())
    except (OSError, subprocess.CalledProcessError, ValueError):
        return {}


def size(path):
    if not Path(path).exists():
        return "0 MiB"
    try:
        return subprocess.check_output(["du", "-sm", path], text=True).split()[0] + " MiB"
    except (OSError, subprocess.CalledProcessError):
        return "未知"


def snapshot():
    return dict(stats=counters(), dl=size("dl"), cache=size(os.environ["CCACHE_DIR"]))


def usage(before, after):
    # 不在机型间清零。命中率仅计算可缓存调用，不把增量构建跳过的任务算作命中。
    def delta(key):
        value = int(after[key]) - int(before[key])
        if value < 0:
            raise ValueError
        return value

    try:
        hits = delta("direct_cache_hit") + delta("preprocessed_cache_hit")
        misses = delta("cache_miss")
        cleanups = delta("cleanups_performed")
    except (KeyError, ValueError):
        return "统计不可用或计数已重置"
    total = hits + misses
    rate = f"{hits / total:.2%}" if total else "无可缓存调用"
    return f"命中 {hits}/{total}（{rate}），未命中 {misses}，清理 {cleanups} 次"


def duration(seconds):
    if seconds == "-":
        return "未触发"
    minutes, sec = divmod(int(seconds), 60)
    return f"{minutes // 60:02}:{minutes % 60:02}:{sec:02}"


def stages(start, end):
    # 只读当前轮次内更新的上游完成标记，不拆分 make，也不把共享目录的旧标记算入本轮。
    # 相邻标记的间隔包含其他并行任务，增量构建缺少标记时不推算该阶段耗时。
    stamps = [
        ("主机工具", "host/stamp/.tools_compile*"),
        ("工具链", "toolchain-*/stamp/.toolchain_compile"),
        ("目标编译", "target-*/stamp/.target_compile"),
        ("软件包编译", "target-*/stamp/.package_compile"),
        ("软件包安装", "target-*/stamp/.package_install"),
        ("镜像生成", "target-*/stamp/.target_install"),
    ]
    points = []
    for name, pattern in stamps:
        times = [p.stat().st_mtime for p in Path("staging_dir").glob(pattern)]
        current = [t for t in times if start <= t <= end]
        if current:
            points.append((max(current), name))
    if not points:
        return "本轮未检测到新的阶段完成标记。"
    previous = start
    rows = []
    for stamp, name in sorted(points):
        rows.append(f"{name} +{duration(round(stamp - previous))}")
        previous = stamp
    return "编译阶段标记间隔（估算，含并行任务）：" + " → ".join(rows)


def main():
    if sys.argv[1] == "instrument":
        instrument()
        return
    path = Path(os.environ["RUNNER_TEMP"]) / "build-metrics.json"
    if sys.argv[1] == "start":
        path.unlink(missing_ok=True)
        path.write_text(json.dumps(snapshot()))
        return

    device, download, parallel, retry, status = sys.argv[2:]
    end = time.time()
    start = Path(os.environ["RUNNER_TEMP"]) / "mtwifi-start"
    timeline = stages(start.stat().st_mtime, end) if start.exists() else ""
    before = json.loads(path.read_text())
    after = snapshot()
    report = f"""### ⏱️ {device} 构建统计（{status}）

| 下载 | 并行编译 | 单线程重试 | dl（前 → 后） | ccache（前 → 后） |
| --- | --- | --- | --- | --- |
| {duration(download)} | {duration(parallel)} | {duration(retry)} | {before['dl']} → {after['dl']} | {before['cache']} → {after['cache']} |

本轮 ccache：{usage(before['stats'], after['stats'])}

{timeline}

{packages(path.parent / f"package-times-{device}.tsv", os.getenv("TR_TOOLS_RESTORED") == "1")}
"""
    print(report)
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as summary:
        print(report, file=summary)


if __name__ == "__main__":
    main()
