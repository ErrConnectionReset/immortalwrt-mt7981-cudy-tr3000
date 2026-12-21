#!/bin/bash
# Run from the OpenWrt source root.

ASSET_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)" || exit 1

# ============================================================
# Set default LuCI theme with runtime fallback
#
# Priority:
#   Vantage
#   -> Argon
#   -> Aurora
#   -> Material
#   -> OpenWrt 2020
#   -> OpenWrt classic
#   -> Bootstrap
#
# The actual theme files are checked on first boot, so missing
# themes are skipped automatically instead of leaving LuCI
# pointing to a non-existent theme.
# ============================================================

DEFAULT_THEME_SCRIPT="package/base-files/files/etc/uci-defaults/99-z-default-luci-theme"

mkdir -p "$(dirname "$DEFAULT_THEME_SCRIPT")"

install -m 0644 "$ASSET_DIR/default-theme.sh" "$DEFAULT_THEME_SCRIPT" || exit 1

chmod 0755 "$DEFAULT_THEME_SCRIPT"

echo "Default LuCI theme fallback script installed:"
echo "  Vantage -> Argon -> Aurora -> Material -> OpenWrt 2020 -> OpenWrt -> Bootstrap"

