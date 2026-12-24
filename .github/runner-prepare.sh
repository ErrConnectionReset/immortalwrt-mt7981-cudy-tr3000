#!/usr/bin/env bash
set -euo pipefail

# 仅在需要安装缺失包时刷新 APT 索引。保留原有的推荐依赖策略。
start=$SECONDS
packages=("$@")
missing=()
versions_before=$(dpkg-query -W -f='${Package}\t${Version}\t${db:Status-Status}\n' gcc g++ libc6 libstdc++6 libssl-dev zlib1g-dev 2>/dev/null || true)
for package in "${packages[@]}"; do
    status=$(dpkg-query -W -f='${db:Status-Status}' "$package" 2>/dev/null) || status=
    [[ "$status" == installed ]] || missing+=("$package")
done
check_time=$((SECONDS - start))
update_time=0
install_time=0
{
    echo "### 🛠️ 环境依赖按需安装"
    echo
    echo "- 依赖总数 ${#packages[@]}，已安装 $((${#packages[@]} - ${#missing[@]}))，缺失 ${#missing[@]}。检查耗时 ${check_time}s。"
    if (( ${#missing[@]} )); then
        echo "- 缺失依赖：${missing[*]}"
    fi
} | tee -a "$GITHUB_STEP_SUMMARY"

if (( ${#missing[@]} )); then
    start=$SECONDS
    sudo -E apt-get -qq update
    update_time=$((SECONDS - start))
    start=$SECONDS
    sudo -E apt-get -qq install -y "${missing[@]}"
    install_time=$((SECONDS - start))
else
    echo "全部依赖已安装，跳过 APT 更新和安装。"
fi
versions_after=$(dpkg-query -W -f='${Package}\t${Version}\t${db:Status-Status}\n' gcc g++ libc6 libstdc++6 libssl-dev zlib1g-dev 2>/dev/null || true)

start=$SECONDS
sudo timedatectl set-timezone "$TZ"
sudo mkdir -p /workdir
sudo chown "$USER:$GROUPS" /workdir
{
    echo "- APT 索引更新 ${update_time}s，缺失依赖安装 ${install_time}s，目录与时区初始化 $((SECONDS - start))s。"
    if [[ "$versions_before" != "$versions_after" ]]; then
        echo "- 缓存相关系统依赖版本发生变化，后续沿用既有版本指纹进行兼容校验。"
        printf '\n```diff\n'
        diff -u <(printf '%s\n' "$versions_before") <(printf '%s\n' "$versions_after") || true
        printf '```\n'
    fi
    echo
} | tee -a "$GITHUB_STEP_SUMMARY"
