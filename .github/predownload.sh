#!/usr/bin/env bash
set -euo pipefail

device=$1
rule=include/toplevel.mk
# 已核对的上游 download 配方依次调用多个子 make。让任一阶段失败都传回本轮退出码。
original=$'	@+$(foreach dir,$(DOWNLOAD_DIRS),$(SUBMAKE) $(dir);)'
replacement=$'	@+set -e; $(foreach dir,$(DOWNLOAD_DIRS),$(SUBMAKE) $(dir);)'
if [[ -f "$rule" && $(grep -Fxc -- "$original" "$rule") == 1 ]]; then
    backup=$(mktemp "$RUNNER_TEMP/download-rule.XXXXXX")
    cp -p -- "$rule" "$backup"
    trap 'mv -f -- "$backup" "$rule"' EXIT
    # 只修改预下载使用的配方，退出时保留上游文件内容和时间戳。
    awk -v from="$original" -v to="$replacement" '$0 == from { $0 = to } { print }' "$backup" > "$rule"
fi

# 通过上游支持的 CURL_OPTIONS 接口约束慢连接和单次传输。整轮超时也覆盖 Git 等下载方式。
export CURL_OPTIONS="${CURL_OPTIONS:+$CURL_OPTIONS }--speed-limit 1024 --speed-time 30 --max-time 120"
start=$SECONDS
echo "⬇️ $device 开始预下载源码"
if timeout --kill-after=5s 10m make download -j"$(nproc)"; then
    exit 0
else
    first_status=$?
fi
first_time=$((SECONDS - start))
echo "::warning::$device 首次预下载退出码 $first_status，耗时 ${first_time}s。保留已下载文件，使用 2 路并行重试。"

if timeout --kill-after=5s 5m make download -j2 V=s; then
    status=0
else
    status=$?
fi
{
    printf '\n### %s 预下载重试\n\n' "$device"
    printf '首次退出码 %s，耗时 %ss。重试退出码 %s，累计耗时 %ss。\n\n' \
        "$first_status" "$first_time" "$status" "$((SECONDS - start))"
} >> "$GITHUB_STEP_SUMMARY"
if (( status != 0 )); then
    echo "::error::$device 预下载两次失败（退出码 $first_status/$status，累计 $((SECONDS - start))s）"
fi
exit "$status"
