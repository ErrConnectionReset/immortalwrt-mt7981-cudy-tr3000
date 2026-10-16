# mwan3 LuCI 增强

`apply.sh` 保留原有源码查找顺序：LuCI feed、package/feeds 链接、
package 下独立源码。未找到源码时警告并跳过。

| 本目录资源 | 相对 luci-app-mwan3 源码的目标位置 |
| --- | --- |
| `mode-switch/helper.sh` | `root/usr/sbin/mwan3-mode` |
| `mode-switch/view.js` | `htdocs/luci-static/resources/view/mwan3/network/mode.js` |
| `mode-switch/menu.json` | `root/usr/share/luci/menu.d/luci-app-mwan3-mode.json` |
| `mode-switch/acl.json` | `root/usr/share/rpcd/acl.d/luci-app-mwan3-mode.json` |
| `service-control/helper.sh` | `root/usr/sbin/mwan3-service-control` |
| `service-control/view.js` | `htdocs/luci-static/resources/view/mwan3/network/service-control.js` |
| `service-control/menu.json` | `root/usr/share/luci/menu.d/luci-app-mwan3-service.json` |
| `service-control/acl.json` | `root/usr/share/rpcd/acl.d/luci-app-mwan3-service.json` |
| `translations/header.po` | 目标 `po/zh_Hans/mwan3.po` 不存在时使用的头部 |
| `translations/additions.zh_Hans.po` | 合并到目标 `po/zh_Hans/mwan3.po` |

辅助脚本安装权限为 `0755`，页面、菜单和 ACL 为 `0644`。
翻译增量仅使用单行 `msgid` / `msgstr` 对；合并保留已有 msgid 的翻译，
不覆盖上游整个 PO 文件，也不重复追加同一 msgid。这与切分前行为一致。

所有目标仍在软件包源码内部，增强随 `luci-app-mwan3` 和其中文翻译包
构建并导出；不包括 `firmware/usb-tether/` 中的固件网络预设。
