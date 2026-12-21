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

# Modify default IP
#sed -i 's/192.168.1.1/192.168.50.5/g' package/base-files/files/bin/config_generate

# Modify default theme
#sed -i 's/luci-theme-bootstrap/luci-theme-argon/g' feeds/luci/collections/luci/Makefile

# Modify hostname
#sed -i 's/OpenWrt/P3TERX-Router/g' package/base-files/files/bin/config_generate

# Modules inherit the OpenWrt source root as their working directory.
# Source fixes are prepared before menuconfig/device selection; =m packages
# need the same fixes as =y packages. Keep package-specific guards in modules.
CUSTOMIZATIONS_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)/customizations" || exit 1

for MODULE in \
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
