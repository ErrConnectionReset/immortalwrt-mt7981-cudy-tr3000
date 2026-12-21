#!/bin/bash
# 仅在 diy-part2.sh 开启客制化出厂配置时执行，工作目录为 OpenWrt 源码根目录。
set -e

# 出厂 LAN 管理地址。沿用上游掩码，不修改 WAN 或故障恢复模式的地址。
LAN_IP=10.0.0.1
# root 的初始密码为 root。更换时用 openssl passwd -6 交互生成并替换单引号内的值。
ROOT_HASH='$6$PKicDNHYKQF.cBnI$44xL76g1IykpaeTx2JhzxGG7wXQL39cglDYmf2P1t1NBQzd07d4URBcZM6xNqCjgvd1dgG5Z5gT7JOgOafM6p.'

# 只替换 base-files 中 root 的密码字段，保留其他账号和原有权限处理。
shadow=package/base-files/files/etc/shadow
if [ "$(grep -c '^root:[^:]*:' "$shadow")" != 1 ]; then
    echo "ERROR: expected one root account in $shadow" >&2
    exit 1
fi
sed -i "s|^root:[^:]*:|root:${ROOT_HASH}:|" "$shadow"

# 在板级网络定义之后提供默认值。config_generate 会跳过已有的网络配置。
mkdir -p files/etc/board.d
cat > files/etc/board.d/99-z-factory-lan <<EOF
#!/bin/sh
. /lib/functions/uci-defaults.sh
board_config_update
json_select network || exit 1
json_select lan || exit 1
json_add_string ipaddr '$LAN_IP'
json_select ..
json_select ..
board_config_flush
EOF
echo "Custom factory defaults: enabled (LAN $LAN_IP)"
