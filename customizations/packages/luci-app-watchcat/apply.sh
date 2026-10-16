#!/bin/bash
# Run from the OpenWrt source root, before menuconfig/device selection.

ASSET_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)" || exit 1
WATCHCAT_LUCI_DIR=''

for DIR in \
    feeds/luci/applications/luci-app-watchcat \
    package/feeds/luci/luci-app-watchcat \
    package/luci-app-watchcat
do
    if [ -d "$DIR" ]; then
        WATCHCAT_LUCI_DIR="$DIR"
        break
    fi
done

if [ -z "$WATCHCAT_LUCI_DIR" ]; then
    echo "INFO: luci-app-watchcat source not found; service control skipped"
    exit 0
fi

MENU="$WATCHCAT_LUCI_DIR/root/usr/share/luci/menu.d/luci-app-watchcat.json"
if [ ! -f "$MENU" ]; then
    echo "WARNING: modern Watchcat menu not found; service control skipped"
    exit 0
fi

# Missing repository resources are an error, rather than upstream incompatibility.
for ASSET in service-control/helper.sh service-control/view.js \
    service-control/menu.json service-control/acl.json \
    translations/header.po translations/additions.zh_Hans.po prepare-menu.py
do
    [ -s "$ASSET_DIR/$ASSET" ] || {
        echo "ERROR: missing Watchcat enhancement resource: $ASSET" >&2
        exit 1
    }
done

MENU_STATUS=0
python3 "$ASSET_DIR/prepare-menu.py" "$MENU" || MENU_STATUS=$?
case "$MENU_STATUS" in
    0) ;;
    2) exit 0 ;;
    *) exit "$MENU_STATUS" ;;
esac

install -d "$WATCHCAT_LUCI_DIR/root/usr/sbin" \
    "$WATCHCAT_LUCI_DIR/root/usr/share/rpcd/acl.d" \
    "$WATCHCAT_LUCI_DIR/htdocs/luci-static/resources/view/watchcat" \
    "$WATCHCAT_LUCI_DIR/po/zh_Hans" || exit 1
install -m 0755 "$ASSET_DIR/service-control/helper.sh" \
    "$WATCHCAT_LUCI_DIR/root/usr/sbin/watchcat-service-control" || exit 1
install -m 0644 "$ASSET_DIR/service-control/view.js" \
    "$WATCHCAT_LUCI_DIR/htdocs/luci-static/resources/view/watchcat/service-control.js" || exit 1
install -m 0644 "$ASSET_DIR/service-control/menu.json" \
    "$WATCHCAT_LUCI_DIR/root/usr/share/luci/menu.d/luci-app-watchcat-service.json" || exit 1
install -m 0644 "$ASSET_DIR/service-control/acl.json" \
    "$WATCHCAT_LUCI_DIR/root/usr/share/rpcd/acl.d/luci-app-watchcat-service.json" || exit 1

PO="$WATCHCAT_LUCI_DIR/po/zh_Hans/watchcat.po"
if [ ! -f "$PO" ]; then
    install -m 0644 "$ASSET_DIR/translations/header.po" "$PO" || exit 1
fi
# Add single-line PO pairs without replacing upstream translations.
while IFS= read -r MSGID; do
    [ -n "$MSGID" ] || continue
    IFS= read -r MSGSTR || exit 1
    if ! grep -Fqx "$MSGID" "$PO"; then
        printf '\n%s\n%s\n' "$MSGID" "$MSGSTR" >> "$PO" || exit 1
    fi
done < "$ASSET_DIR/translations/additions.zh_Hans.po" || exit 1

echo "OK: Watchcat settings preserved; Services -> Watchcat -> Service Control installed"
