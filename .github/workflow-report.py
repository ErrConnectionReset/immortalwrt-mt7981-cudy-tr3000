"""构建观测与下载缓存保留策略。统计和清理均由独立的非阻塞步骤调用。"""

from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import urlencode

TEMP = Path(os.environ["RUNNER_TEMP"])
BASE = TEMP / "dl-before.json"


def summary(message):
    print(message)
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as out:
        print(message, file=out)


def downloads():
    # 与原 find -type f 一致，不跟随符号链接，复用旧键的 NUL 分隔和字节排序。
    files = {}
    for root, _, names in os.walk("."):
        for name in names:
            path = Path(root) / name
            if not path.is_symlink() and path.is_file():
                files[str(path)] = path.stat().st_size
    return files


def compare():
    after = downloads()
    if not after:
        summary("下载目录为空，不保存或清理快照。")
        return
    digest = hashlib.sha256()
    for row in sorted(os.fsencode(f"{p} {size}") for p, size in after.items()):
        digest.update(row + b"\0")
    key = os.environ["PREFIX"] + digest.hexdigest()
    changed = key != os.environ["RESTORED"]
    with open(os.environ["GITHUB_OUTPUT"], "a") as out:
        print("current=" + key, file=out)
        if changed:
            print("key=" + key, file=out)
    summary("### 📦 下载缓存差异\n\n" + ("清单变化，准备保存。" if changed else "清单未变化，跳过重复保存。"))
    if not BASE.exists():
        summary("缺少恢复时清单，无法比较。")
        return
    before = json.loads(BASE.read_text())
    added = after.keys() - before.keys()
    removed = before.keys() - after.keys()
    modified = {p for p in before.keys() & after.keys() if before[p] != after[p]}
    delta = (sum(after.values()) - sum(before.values())) / 2**20
    lines = [f"新增 {len(added)}，大小变化 {len(modified)}，删除 {len(removed)}，净变化 {delta:+.2f} MiB。"
             "按文件名与长度比较，不检测等长内容替换。"]
    for label, group in (("新增", added), ("大小变化", modified), ("删除", removed)):
        for path in sorted(group, key=lambda p: -abs(after.get(p, 0) - before.get(p, 0)))[:5]:
            safe = re.sub(r"[^\w./+@~-]", "_", path)[:160]
            lines.append(f"- {label}：<code>{safe}</code>，{before.get(path, 0)} → {after.get(path, 0)} B")
    summary("\n".join(lines))


def api(route, delete=False):
    cmd = ["gh", "api", "repos/{owner}/{repo}/actions/" + route]
    if delete:
        subprocess.run(cmd + ["--method", "DELETE", "--silent"], check=True, timeout=20)
    else:
        return json.loads(subprocess.check_output(cmd, timeout=20))


def complete(route, field, **query):
    # 只在得到完整列表时决策。超过单页上限时保守跳过清理。
    data = api(route + "?" + urlencode(dict(query, per_page=100)))
    if len(data[field]) != data["total_count"]:
        raise ValueError("API 列表不完整")
    return data[field]


def cleanup():
    prefix, ref, current = (os.environ[k] for k in ("PREFIX", "GITHUB_REF", "CURRENT"))
    keep = int(os.environ["DL_CACHE_KEEP"])
    if keep < 2 or not ref.startswith("refs/heads/") or not re.fullmatch(
            r"Linux-openwrt-[0-9a-f]{16}-[\w./-]+-dl-", prefix):
        raise ValueError("不支持的保留数量、引用或缓存前缀")
    # 同一仓库其他分支也可能读取默认分支缓存。并发时留给下一轮清理。
    runs = complete("workflows/openwrt-builder.yml/runs", "workflow_runs", status="in_progress")
    if {r["id"] for r in runs} != {int(os.environ["GITHUB_RUN_ID"])}:
        summary("检测到并发构建或当前运行不可见，暂缓清理下载快照。")
        return
    rows = complete("caches", "actions_caches", key=prefix, ref=ref)
    rows = [r for r in rows if r["ref"] == ref and r["key"].startswith(prefix)
            and re.fullmatch("[0-9a-f]{64}", r["key"][len(prefix):]) and r["size_in_bytes"] > 0]
    matching = [r for r in rows if r["key"] == current]
    if len(matching) != 1:
        summary("远端未确认本轮唯一有效快照，保留全部下载缓存。")
        return
    # 不跨缓存版本。按 ID 删除，禁止按前缀批量删。保护新写入及本轮实际使用的快照。
    rows = sorted((r for r in rows if r["version"] == matching[0]["version"]),
                  key=lambda r: (r["created_at"], r["id"]), reverse=True)
    protected = {current, os.environ["RESTORED"]}
    deleted = freed = 0
    for row in rows[keep:]:
        if row["key"] in protected or row["created_at"] >= matching[0]["created_at"]:
            continue
        api("caches/" + str(int(row["id"])), delete=True)
        deleted += 1
        freed += row["size_in_bytes"]
    summary(f"下载快照保留目标 {keep} 份，本次匹配 {len(rows)} 份，删除 {deleted} 份，"
            f"释放约 {freed / 2**30:.2f} GiB。受保护快照可能暂时超出目标。")


def timing():
    # 按 attempt 查询，避免把重新运行前的步骤混入；不统计正在执行的报告和后续 Post。
    jobs = complete(f"runs/{os.environ['GITHUB_RUN_ID']}/attempts/{os.environ['GITHUB_RUN_ATTEMPT']}/jobs",
                    "jobs")
    lines = ["### ⏱️ Workflow 已完成步骤耗时（不含排队、本报告及后续 Post）", "",
             "| 任务 | 步骤 | 耗时 | 结果 |", "| --- | --- | ---: | --- |"]
    for job in jobs:
        for step in job["steps"]:
            if step["status"] != "completed" or not step["started_at"] or not step["completed_at"]:
                continue
            start, end = [datetime.fromisoformat(step[k].replace("Z", "+00:00"))
                          for k in ("started_at", "completed_at")]
            seconds = int((end - start).total_seconds())
            lines.append(f"| {job['name']} | {step['name']} | {seconds // 60:02}:{seconds % 60:02} | "
                         f"{step['conclusion']} |")
    summary("\n".join(lines))


if __name__ == "__main__":
    try:
        if sys.argv[1] == "start":
            BASE.write_text(json.dumps(downloads()))
        else:
            {"compare": compare, "cleanup": cleanup, "timing": timing}[sys.argv[1]]()
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        summary(f"⚠️ {sys.argv[1]} 未完成，停止本步骤，保留后续发布流程。")
        raise SystemExit(str(error))
