#!/bin/bash
# Run from the OpenWrt source root.

ASSET_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)" || exit 1

# ============================================================
# LuCI mwan3 mode switch integration
#
# Adds:
#   Network -> MultiWAN Manager -> Mode Switch
#
# UI:
#   - Segmented Control
#   - Native LuCI Save & Apply / Force Apply / Reset
#   - Staged selection: selecting a mode does not apply it
#   - Inline operation status instead of modal notifications
#   - Success message survives the post-apply page reload
#   - Theme-independent alignment for Argon / Aurora / etc.
#   - Native LuCI i18n
# ============================================================

echo "============================================================"
echo " Installing LuCI mwan3 mode switch page"
echo "============================================================"

MWAN3_LUCI_DIR=""

for d in \
    "feeds/luci/applications/luci-app-mwan3" \
    "package/feeds/luci/luci-app-mwan3" \
    "package/luci-app-mwan3"
do
    if [ -d "$d" ]; then
        MWAN3_LUCI_DIR="$d"
        break
    fi
done

if [ -z "$MWAN3_LUCI_DIR" ]; then

    echo "WARNING: luci-app-mwan3 source not found;"
    echo "         LuCI mode switch page skipped"

else

    echo "Found luci-app-mwan3:"
    echo "  $MWAN3_LUCI_DIR"

    MWAN3_MODE_HELPER="$MWAN3_LUCI_DIR/root/usr/sbin/mwan3-mode"
    MWAN3_MODE_VIEW="$MWAN3_LUCI_DIR/htdocs/luci-static/resources/view/mwan3/network/mode.js"
    MWAN3_MODE_MENU="$MWAN3_LUCI_DIR/root/usr/share/luci/menu.d/luci-app-mwan3-mode.json"
    MWAN3_MODE_ACL="$MWAN3_LUCI_DIR/root/usr/share/rpcd/acl.d/luci-app-mwan3-mode.json"
    MWAN3_MODE_ZH="$MWAN3_LUCI_DIR/po/zh_Hans/mwan3.po"

    mkdir -p "$(dirname "$MWAN3_MODE_HELPER")"
    mkdir -p "$(dirname "$MWAN3_MODE_VIEW")"
    mkdir -p "$(dirname "$MWAN3_MODE_MENU")"
    mkdir -p "$(dirname "$MWAN3_MODE_ACL")"
    mkdir -p "$(dirname "$MWAN3_MODE_ZH")"

    # --------------------------------------------------------
    # Dedicated mwan3 mode switch helper
    #
    # Keep this inside luci-app-mwan3 instead of global files/
    # so package installation/removal controls its lifecycle.
    # --------------------------------------------------------

    install -m 0644 "$ASSET_DIR/mode-switch/helper.sh" "$MWAN3_MODE_HELPER" || exit 1

    chmod 0755 "$MWAN3_MODE_HELPER"

    echo "mwan3 mode switch helper added to luci-app-mwan3 package:"
    echo "  /usr/sbin/mwan3-mode"

    # --------------------------------------------------------
    # LuCI menu
    # --------------------------------------------------------

    install -m 0644 "$ASSET_DIR/mode-switch/menu.json" "$MWAN3_MODE_MENU" || exit 1

    # --------------------------------------------------------
    # RPC ACL
    #
    # Only expose the dedicated mwan3-mode helper.
    # Never expose /bin/sh or another general shell.
    # --------------------------------------------------------

    install -m 0644 "$ASSET_DIR/mode-switch/acl.json" "$MWAN3_MODE_ACL" || exit 1

    # --------------------------------------------------------
    # LuCI JavaScript view
    # --------------------------------------------------------

    install -m 0644 "$ASSET_DIR/mode-switch/view.js" "$MWAN3_MODE_VIEW" || exit 1

    chmod 0644 "$MWAN3_MODE_VIEW"
    chmod 0644 "$MWAN3_MODE_MENU"
    chmod 0644 "$MWAN3_MODE_ACL"

    # --------------------------------------------------------
    # Simplified Chinese translation
    #
    # English msgid values are the canonical source strings.
    # luci-i18n-mwan3-zh-cn will compile these PO entries into
    # the runtime LMO translation.
    # --------------------------------------------------------

    if [ ! -f "$MWAN3_MODE_ZH" ]; then

        install -m 0644 "$ASSET_DIR/translations/header.po" "$MWAN3_MODE_ZH" || exit 1

    fi

    # These local additions use single-line msgid/msgstr pairs.
    # Keep existing upstream translations, as the original integration did.
    while IFS= read -r MSGID; do
        [ -n "$MSGID" ] || continue
        IFS= read -r MSGSTR || exit 1
        if ! grep -Fqx "$MSGID" "$MWAN3_MODE_ZH"; then
            printf '\n%s\n%s\n' "$MSGID" "$MSGSTR" >> "$MWAN3_MODE_ZH" || exit 1
        fi
    done < "$ASSET_DIR/translations/additions.zh_Hans.po" || exit 1

    echo "OK: LuCI mwan3 mode switch page installed"
    echo "  Network -> MultiWAN Manager -> Mode Switch"
    echo "  Chinese UI -> 模式切换"

    # ========================================================
    # LuCI mwan3 service control integration
    #
    # Adds:
    #   Network -> MultiWAN Manager -> Service Control
    #
    # URL:
    #   /cgi-bin/luci/admin/network/mwan3/service
    #
    # Features:
    #   - Boot enable / disable as a staged selection
    #   - Native LuCI Save & Apply / Force Apply / Reset
    #   - Immediate Start / Stop / Restart controls
    #   - Boot state and runtime state are independent
    #   - Graceful handling if the mwan3 backend disappears
    #   - Theme-independent alignment for Argon / Aurora / etc.
    #   - Package-owned helper/menu/ACL/view:
    #       removing luci-app-mwan3 removes this enhancement too
    #   - Native LuCI i18n
    # ========================================================

    echo "============================================================"
    echo " Installing LuCI mwan3 service control page"
    echo "============================================================"

    MWAN3_SERVICE_HELPER="$MWAN3_LUCI_DIR/root/usr/sbin/mwan3-service-control"
    MWAN3_SERVICE_VIEW="$MWAN3_LUCI_DIR/htdocs/luci-static/resources/view/mwan3/network/service-control.js"
    MWAN3_SERVICE_MENU="$MWAN3_LUCI_DIR/root/usr/share/luci/menu.d/luci-app-mwan3-service.json"
    MWAN3_SERVICE_ACL="$MWAN3_LUCI_DIR/root/usr/share/rpcd/acl.d/luci-app-mwan3-service.json"

    mkdir -p "$(dirname "$MWAN3_SERVICE_HELPER")"
    mkdir -p "$(dirname "$MWAN3_SERVICE_VIEW")"
    mkdir -p "$(dirname "$MWAN3_SERVICE_MENU")"
    mkdir -p "$(dirname "$MWAN3_SERVICE_ACL")"

    # --------------------------------------------------------
    # Dedicated service helper
    #
    # Keep this inside luci-app-mwan3 instead of global files/
    # so package installation/removal controls its lifecycle.
    # --------------------------------------------------------

    install -m 0644 "$ASSET_DIR/service-control/helper.sh" "$MWAN3_SERVICE_HELPER" || exit 1

    chmod 0755 "$MWAN3_SERVICE_HELPER"

    # --------------------------------------------------------
    # LuCI menu
    #
    # The visible URL remains:
    #
    #   /cgi-bin/luci/admin/network/mwan3/service
    #
    # while the actual JS filename deliberately uses
    # "service-control" to reduce the chance of colliding with
    # a future upstream service.js.
    # --------------------------------------------------------

    install -m 0644 "$ASSET_DIR/service-control/menu.json" "$MWAN3_SERVICE_MENU" || exit 1

    # --------------------------------------------------------
    # RPC ACL
    #
    # Expose only the dedicated helper.
    # Never expose /bin/sh or another general shell.
    # --------------------------------------------------------

    install -m 0644 "$ASSET_DIR/service-control/acl.json" "$MWAN3_SERVICE_ACL" || exit 1

    # --------------------------------------------------------
    # LuCI JavaScript view
    # --------------------------------------------------------

    install -m 0644 "$ASSET_DIR/service-control/view.js" "$MWAN3_SERVICE_VIEW" || exit 1

    chmod 0644 "$MWAN3_SERVICE_VIEW"
    chmod 0644 "$MWAN3_SERVICE_MENU"
    chmod 0644 "$MWAN3_SERVICE_ACL"

    # Helper itself must remain executable.
    chmod 0755 "$MWAN3_SERVICE_HELPER"

    # --------------------------------------------------------
    # Simplified Chinese translations
    #
    # Both pages' additions were merged into the PO file above.
    # --------------------------------------------------------

    echo "OK: LuCI mwan3 service control page installed"
    echo "  Network -> MultiWAN Manager -> Service Control"
    echo "  Chinese UI -> 服务控制"

fi

