"""在 OpenWrt 根目录采集单个机型的构建统计，不修改缓存或编译目录。"""

import json
import os
from pathlib import Path
import subprocess
import sys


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


def main():
    path = Path(os.environ["RUNNER_TEMP"]) / "build-metrics.json"
    if sys.argv[1] == "start":
        path.unlink(missing_ok=True)
        path.write_text(json.dumps(snapshot()))
        return

    device, download, parallel, retry, status = sys.argv[2:]
    before = json.loads(path.read_text())
    after = snapshot()
    report = f"""### ⏱️ {device} 构建统计（{status}）

| 下载 | 并行编译 | 单线程重试 | dl（前 → 后） | ccache（前 → 后） |
| --- | --- | --- | --- | --- |
| {duration(download)} | {duration(parallel)} | {duration(retry)} | {before['dl']} → {after['dl']} | {before['cache']} → {after['cache']} |

本轮 ccache：{usage(before['stats'], after['stats'])}
"""
    print(report)
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as summary:
        print(report, file=summary)


if __name__ == "__main__":
    main()
