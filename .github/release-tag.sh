#!/usr/bin/env bash
# 在构建仓库根目录执行。只操作本次运行的轻量标签，不移动已有标签。
set -euo pipefail

if [[ $1 == reserve ]]; then
    # 同秒并发靠运行 ID 区分。重新运行沿用首次创建时间和 ID，不使用尝试次数。
    created=$(gh api "repos/$GITHUB_REPOSITORY/actions/runs/$GITHUB_RUN_ID" --jq .created_at)
    [[ -n $created && $created != null ]] || exit 1
    RELEASE_TAG="ImmortalWrt-$(date -d "$created" +%Y%m%d-%H%M%S)-$GITHUB_RUN_ID"
    echo "release_tag=$RELEASE_TAG" >> "$GITHUB_OUTPUT"
fi

[[ $GITHUB_RUN_ID =~ ^[0-9]+$ && $RELEASE_TAG =~ ^ImmortalWrt-[0-9]{8}-[0-9]{6}-$GITHUB_RUN_ID$ ]]
[[ $BUILD_REPO_SHA =~ ^[0-9a-f]{40}$ ]]
ref="refs/tags/$RELEASE_TAG"

if [[ $1 == cleanup ]]; then
    # 上传中断时可能已有草稿或正式版。查询失败也保留标签，避免破坏已有发布。
    if ! releases=$(gh api --paginate "repos/$GITHUB_REPOSITORY/releases?per_page=100" --jq '.[].tag_name'); then
        echo "::warning::Cannot verify releases, keeping $RELEASE_TAG"
        exit 0
    fi
    if grep -Fxq "$RELEASE_TAG" <<< "$releases"; then
        echo "Keeping $RELEASE_TAG for its existing release or draft"
        exit 0
    fi
    # 只有远端仍指向原提交时才删除，避免覆盖其他人的并发操作。
    git push --force-with-lease="$ref:$BUILD_REPO_SHA" origin ":$ref"
    exit 0
fi

[[ $1 == reserve || $1 == verify ]] || exit 1
remote=$(git ls-remote --refs origin "$ref")
if [[ -n $remote ]]; then
    if [[ $remote != "$BUILD_REPO_SHA"$'\t'"$ref" ]]; then
        echo "::error::Refusing to move $RELEASE_TAG to $BUILD_REPO_SHA"
        exit 1
    fi
    echo "Verified $RELEASE_TAG at $BUILD_REPO_SHA"
    exit 0
fi

if [[ $1 == verify ]]; then
    echo "::error::Reserved tag $RELEASE_TAG disappeared before upload"
    exit 1
fi

# 空 lease 要求远端标签不存在。只有实际新建标签的尝试才有清理资格。
result=$(git push --porcelain --force-with-lease="$ref:" origin "$BUILD_REPO_SHA:$ref")
echo "$result"
if grep -q '^\*' <<< "$result"; then
    echo "created=true" >> "$GITHUB_OUTPUT"
fi
