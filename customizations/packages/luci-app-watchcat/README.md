# Watchcat 服务控制

沿用 mwan3 服务控制的交互：开机启用/禁用是待保存设置，通过 LuCI
保存并应用（或强制应用）生效；启动、停止、重启是立即操作。两种状态
独立，重置仅撤销页面里尚未保存的选择，不修改 Watchcat 的监测规则。

`apply.sh` 依次定位 LuCI feed、package/feeds、package 下的应用源码。
源码缺失、旧 Lua 菜单、未知菜单结构时记录并跳过；本仓库资源缺失、
菜单 JSON 损坏或安装失败时报错。准备时机与现有模块一致，`y`、`m`
都增强，不修改设备选包，也不在构建过程中启停服务。

现代菜单 `admin/services/watchcat` 改为子页入口，原配置页保留在
`admin/services/watchcat/config`；服务页为 `admin/services/watchcat/service`。
保留原菜单依赖。重复执行不重复增加菜单或翻译；未知的第三方菜单改造
不会被强行覆盖。新增权限仅允许专用 helper 的六项命令，不开放通用 Shell。

| 资源 | 相对 luci-app-watchcat 源码的目标 |
| --- | --- |
| `service-control/helper.sh` | `root/usr/sbin/watchcat-service-control`，0755 |
| `service-control/view.js` | `htdocs/luci-static/resources/view/watchcat/service-control.js` |
| `service-control/menu.json` | `root/usr/share/luci/menu.d/luci-app-watchcat-service.json` |
| `service-control/acl.json` | `root/usr/share/rpcd/acl.d/luci-app-watchcat-service.json` |
| `translations/*.po` | 为目标 `po/zh_Hans/watchcat.po` 创建头部并合并增量 |

后端启动脚本缺失或前端状态读取失败时，页面显示不可用并禁用控制；
helper 拒绝修改。运行实例仍取决于原有 Watchcat 配置，不重写监测、
重启或接口恢复规则。Watchcat 能执行重启操作，实机验证应避免意外启动。

增强归属 `luci-app-watchcat`，中文由 `luci-i18n-watchcat-zh-cn` 编译。
本次不改变 `package-export` 导出清单；需要独立导出时显式添加包名。
