#!/bin/bash
# 只调整仪表盘自身的菜单，卸载或取消选包后由 LuCI 自动恢复原首页。
set -e
app=package/luci-app-vantage
[ -d "$app" ] || exit 0

python3 - "$app/root/usr/share/luci/menu.d/zz-luci-app-vantage.json" <<'PY'
import json
from pathlib import Path
import sys

path = Path(sys.argv[1])
menu = json.loads(path.read_text(encoding="utf-8"))
dashboard = menu["admin/dashboard"]
if dashboard["action"] != {"type": "view", "path": "vantage/overview"}:
    sys.exit("Unexpected Vantage dashboard action, check upstream menu")

# QuickStart 的顺序为 1，原生状态菜单为 10。保留 ACL，由 firstchild 选择可用入口。
dashboard["order"] = 0
dashboard["depends"].setdefault("fs", {}).update({
    "/www/luci-static/resources/view/vantage/overview.js": "file",
    "/www/luci-static/resources/vantage/app.css": "file",
    "/usr/share/rpcd/ucode/luci.vantage": "file",
    "/usr/share/rpcd/acl.d/luci-app-vantage.json": "file",
})
path.write_text(json.dumps(menu, ensure_ascii=False, indent="\t") + "\n", encoding="utf-8")
PY
