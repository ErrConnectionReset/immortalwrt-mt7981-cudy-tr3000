#!/bin/bash
# Run from the OpenWrt source root.

ASSET_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)" || exit 1

# ============================================================
# USB tether IPv6 NAT66 fallback for firewall4
#
# Only forwarded IPv6 traffic leaving through usb0 is
# masqueraded.
#
# This intentionally does NOT enable zone-wide masq6:
#   - native wired WAN6 IPv6 remains untouched
#   - LAN ULA can use USB WAN6
#   - LAN GUA learned from wired WAN6 can still survive
#     failover to USB WAN6
# ============================================================

USBWAN6_NAT66_FILE="files/etc/usbwan6-nat66.nft"

mkdir -p "$(dirname "$USBWAN6_NAT66_FILE")"

install -m 0644 "$ASSET_DIR/nat66.nft" "$USBWAN6_NAT66_FILE" || exit 1

chmod 0644 "$USBWAN6_NAT66_FILE"

echo "USB tether IPv6 NAT66 nftables snippet installed:"
echo "  $USBWAN6_NAT66_FILE"



