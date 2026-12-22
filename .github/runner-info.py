"""记录 GitHub Runner 可见的资源和实际缓存恢复期间的网络表现。"""

import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys


def command(*args):
    try:
        return subprocess.check_output(args, text=True, stderr=subprocess.DEVNULL, timeout=5).strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def memory_speed():
    # 虚拟机往往没有真实内存条信息。只展示固件明确报告的速率，不换算成物理频率。
    dmi = command("sudo", "-n", "dmidecode", "-t", "17")
    for field in ("Configured Memory Speed", "Configured Clock Speed", "Speed"):
        speeds = re.findall(rf"(?m)^\s*{field}:\s*([1-9]\d* (?:MT/s|MHz))", dmi)
        if speeds:
            return "、".join(sorted(set(speeds)))
    return "虚拟机未提供"


def received(path):
    # 使用默认路由网卡，避免重复计算本地回环和容器虚拟网卡。
    for route in Path("/proc/net/route").read_text().splitlines()[1:]:
        interface, dest, *_ = route.split()
        if dest == "00000000":
            for line in path.read_text().splitlines():
                name, _, values = line.partition(":")
                if name.strip() == interface:
                    return int(values.split()[0])
    return None


def throughput(elapsed):
    try:
        before = received(Path(os.environ["RUNNER_TEMP"]) / "cache-net-start")
        after = received(Path("/proc/net/dev"))
    except (OSError, ValueError):
        return "不可用"
    if before is None or after is None or after <= before or elapsed <= 0:
        return "不可用"
    return f"{(after - before) * 8 / elapsed / 1e6:.1f} Mbit/s"


def main():
    network = throughput(int(sys.argv[1]))
    mem = {k: int(v) / 1024**2 for k, v in re.findall(
        r"(?m)^(MemTotal|MemAvailable|SwapTotal):\s+(\d+)", Path("/proc/meminfo").read_text())}
    disk = shutil.disk_usage("/workdir")
    fs = command("findmnt", "-n", "-o", "FSTYPE", "-T", "/workdir") or "未知"
    # 单次 GitHub HTTPS 请求，不下载测速大文件，也不把 TCP 建连时间当作 ICMP 延迟。
    timing = command("curl", "-q", "-fsSI", "--max-time", "4", "-o", "/dev/null",
                     "-w", "%{time_namelookup} %{time_connect} %{time_starttransfer}", "https://github.com/")
    latency = "不可用"
    if timing:
        dns, connect, first = map(float, timing.split())
        latency = f"TCP 建连约 {max(0, connect - dns)*1000:.0f} ms，首字节 {first*1000:.0f} ms"
    report = f"""- 系统：{os.getenv('ImageOS', platform.system())} / {platform.release()} / {platform.machine()}
- RAM：{mem['MemTotal']:.1f} GiB，可用 {mem['MemAvailable']:.1f} GiB，Swap {mem['SwapTotal']:.1f} GiB，DMI 速率：{memory_speed()}
- 构建磁盘 /workdir：{fs}，总计 {disk.total/2**30:.1f} GiB，剩余 {disk.free/2**30:.1f} GiB
- 网络：缓存恢复期间平均接收 {network}（含查询、解压等待及其他流量，非带宽上限）
- GitHub HTTPS 单次探测：{latency}
"""
    print(report)
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as summary:
        print(report, file=summary)


if __name__ == "__main__":
    main()
