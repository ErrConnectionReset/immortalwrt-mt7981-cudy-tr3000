#!/bin/bash
#
# https://github.com/P3TERX/Actions-OpenWrt
# File name: diy-part2.sh
# Description: OpenWrt DIY script part 2 (After Update feeds)
#
# Copyright (c) 2019-2024 P3TERX <https://p3terx.com>
#
# This is free software, licensed under the MIT License.
# See /LICENSE for more information.
#

# 客制化出厂配置总开关（所有机型共用）。只改这一行，提交推送后重新构建。
# 0 = 关闭（默认），沿用上游 LAN 地址和 root 密码。
# 1 = 开启，出厂 LAN 地址为 10.0.0.1，root 密码为 root。首次登录后请立即改密。
# 具体设置见 customizations/firmware/factory-defaults/apply.sh。
ENABLE_FACTORY_DEFAULTS=1

# Modify default theme
#sed -i 's/luci-theme-bootstrap/luci-theme-argon/g' feeds/luci/collections/luci/Makefile

# Modify hostname
#sed -i 's/OpenWrt/P3TERX-Router/g' package/base-files/files/bin/config_generate

# Modules inherit the OpenWrt source root as their working directory.
# Source fixes are prepared before menuconfig/device selection; =m packages
# need the same fixes as =y packages. Keep package-specific guards in modules.
CUSTOMIZATIONS_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)/customizations" || exit 1

case "$ENABLE_FACTORY_DEFAULTS" in
    0) echo "Custom factory defaults: disabled" ;;
    1) bash "$CUSTOMIZATIONS_DIR/firmware/factory-defaults/apply.sh" || exit $? ;;
    *) echo "ERROR: ENABLE_FACTORY_DEFAULTS must be 0 or 1" >&2; exit 1 ;;
esac

for MODULE in \
    packages/luajit/apply.sh \
    packages/rust/apply.sh \
    build/image-name.sh \
    firmware/tr3000-fip/apply.sh \
    packages/base-files/apply.sh \
    packages/luci-app-vantage/apply.sh \
    packages/libxcrypt/apply.sh \
    firmware/smart-drivedb/apply.sh \
    packages/luci-app-openclash/apply.sh \
    firmware/usb-tether/install-nat66.sh \
    packages/luci-app-mwan3/apply.sh \
    packages/luci-app-watchcat/apply.sh \
    firmware/usb-tether/apply.sh
do
    bash "$CUSTOMIZATIONS_DIR/$MODULE" || exit $?
done
