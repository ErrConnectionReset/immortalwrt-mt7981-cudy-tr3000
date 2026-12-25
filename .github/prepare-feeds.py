"""并行获取独立 Git feeds，随后沿用上游顺序建立索引。"""

from hashlib import sha256
import os
from pathlib import Path
import subprocess
import tempfile
import time


source = Path("scripts/feeds")
audited = "546f5fce709676b856ddb4951859ef2637cc6909ad067a1276c4137746913eae"

# fork 仅包围原有的单 feed 更新逻辑。先等待所有更新退出，再生成共享配置和索引。
original = """			update_feed($type, $name, $src, $opts{f}, $opts{r}, $opts{s}) == 0 or $failed=1;"""
parallel = """			my $pid = @workers < 3 ? fork() : undef;
			if (defined($pid)) {
				exit(update_feed($type, $name, $src, $opts{f}, $opts{r}, $opts{s})) if $pid == 0;
				push @workers, $pid;
			} else {
				update_feed($type, $name, $src, $opts{f}, $opts{r}, $opts{s}) == 0 or $failed=1;
			}
			if (@workers >= 3) {
				waitpid(shift @workers, 0) > 0 && $? == 0 or $failed=1;
			}"""


def update():
    command = [str(source), "update", "-a"]
    # 自定义上游或已有工作树继续执行原脚本，兼容其配置格式和更新方式。
    if sha256(source.read_bytes()).hexdigest() != audited or Path("feeds").exists():
        subprocess.run(command, check=True)
        return
    config = Path("feeds.conf")
    if not config.exists():
        config = Path("feeds.conf.default")
    if not config.is_file():
        subprocess.run(command, check=True)
        return
    lines = [line.split("#", 1)[0].split() for line in config.read_text().splitlines()]
    feeds = [line for line in lines if line]
    # 仅并行独立的 Git 源。包含文件和其他类型继续由原脚本解析。
    if len(feeds) < 2 or any(len(line) != 3 or line[0] not in ("src-git", "src-git-full") for line in feeds):
        subprocess.run(command, check=True)
        return
    script = source.read_text().replace(original, parallel, 1)
    script = script.replace("my @index_feeds;", "my (@index_feeds, @workers);", 1)
    script = script.replace("foreach my $name (@index_feeds) {",
                            "for my $pid (@workers) { waitpid($pid, 0) > 0 && $? == 0 or $failed=1; }\n"
                            "\tforeach my $name (@index_feeds) {", 1)
    # 临时脚本与原脚本同目录，使 FindBin、metadata 和 TOPDIR 保持一致。
    with tempfile.NamedTemporaryFile(dir=source.parent, prefix=".feeds-ci-", mode="w") as candidate:
        candidate.write(script)
        candidate.flush()
        if subprocess.run(["perl", "-c", candidate.name]).returncode == 0:
            print("并行获取 Git feeds，最多 3 路。", flush=True)
            if subprocess.run(["perl", candidate.name, "update", "-a"]).returncode == 0:
                return
    print("并行更新未完成，使用上游命令。", flush=True)
    subprocess.run(command, check=True)


if __name__ == "__main__":
    start = time.monotonic()
    update()
    updated = time.monotonic()
    subprocess.run([str(source), "install", "-a"], check=True)
    report = f"feeds 更新与索引 {updated-start:.1f}s，安装 {time.monotonic()-updated:.1f}s。"
    print(report)
    if summary := os.getenv("GITHUB_STEP_SUMMARY"):
        with open(summary, "a", encoding="utf-8") as out:
            print(report, file=out)
