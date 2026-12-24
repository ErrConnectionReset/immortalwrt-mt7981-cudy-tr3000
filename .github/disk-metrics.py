"""采样同一 Runner 的构建盘余量，按机型记录，不扫描或修改构建目录。"""

import os
from pathlib import Path
import shutil
import sys
import time
from collections import defaultdict


def sample(log, phase):
    with log.open("a", encoding="utf-8") as out:
        print(phase, shutil.disk_usage("/workdir").free, sep="\t", file=out)


def monitor(log, phase_file, parent):
    # 父 shell 消失时自动退出，正常结束由 EXIT trap 停止采样。
    while os.getppid() == parent:
        sample(log, phase_file.read_text().strip())
        time.sleep(5)


def report(log):
    groups = defaultdict(list)
    all_samples = []
    for row in log.read_text().splitlines():
        phase, value = row.split("\t")
        value = int(value)
        groups[phase].append(value)
        all_samples.append(value)
    if not groups:
        return
    lines = [
        "### 💽 构建期间磁盘余量",
        "",
        "每 5 秒采样，并在机型切换和结束时补充采样。最低值为采样期间观测值。",
        "",
        "| 阶段 | 开始 GiB | 最低 GiB | 最后 GiB | 采样次数 |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for phase, values in [*groups.items(), ("全轮", all_samples)]:
        lines.append(f"| {phase} | {values[0]/2**30:.2f} | {min(values)/2**30:.2f} | "
                     f"{values[-1]/2**30:.2f} | {len(values)} |")
    lines.append("")
    message = "\n".join(lines)
    print(message)
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as out:
        print(message, file=out)


if __name__ == "__main__":
    action, *args = sys.argv[1:]
    log = Path(os.environ["RUNNER_TEMP"]) / "disk-samples.tsv"
    if action == "monitor":
        monitor(log, Path(args[0]), int(args[1]))
    elif action == "sample":
        sample(log, args[0])
    elif action == "report":
        report(log)
