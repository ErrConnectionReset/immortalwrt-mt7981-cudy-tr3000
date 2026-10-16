#!/bin/bash
# Run from the OpenWrt source root.

ASSET_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)" || exit 1

# ============================================================
# First-boot USB tether WAN + optional IPv6 + mwan3
# failover / load-balancing configuration
#
# Wired WAN:
#   wan      -> eth0
#   wan6     -> eth0
#
# USB tether WAN:
#   usbwan   -> usb0   (DHCPv4)
#   usbwan6  -> usb0   (DHCPv6 / SLAAC)
#
# Priority:
#   Wired WAN = 10
#   USB WAN   = 20
#
# Compatibility:
#   Missing USB network drivers -> skip safely
#   Missing odhcp6c             -> IPv4 only
#   Missing mwan3               -> normal routing metrics
#   USB cable not connected     -> interfaces remain configured
# ============================================================

echo "============================================================"
echo " Installing USB tether WAN first-boot configuration"
echo "============================================================"

USB_TETHER_DEFAULTS="files/etc/uci-defaults/98-usb-tether-failover"

mkdir -p "$(dirname "$USB_TETHER_DEFAULTS")"

install -m 0644 "$ASSET_DIR/firstboot.sh" "$USB_TETHER_DEFAULTS" || exit 1

chmod 0644 "$USB_TETHER_DEFAULTS"

echo "USB tether WAN first-boot script installed:"
echo "  $USB_TETHER_DEFAULTS"
