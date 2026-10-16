# 构建定制文件

`diy-part2.sh` 是唯一编排入口，在 OpenWrt 源码根目录运行，按原有顺序
通过独立 Bash 进程调用模块。模块定位自己的资源目录，不依赖仓库固定
路径，也不要求新脚本在 Git 中带有可执行位。模块失败会传回入口。

- `packages/<包名>/`：修改对应软件包源码。`apply.sh` 负责源码定位、
  原有兼容判断和资源安装；新增文件按功能存放，不镜像深层目标路径。
- `firmware/`：写入 OpenWrt 全局 `files/` 的固件预设，不属于应用 IPK。
- `build/`：构建系统调整，目前为固件名称时间戳。

第一轮只拆文件，不更改选包、源码修复、策略识别或运行时降级规则。
准备阶段仍以源码存在/结构兼容为依据，不以当时 `.config` 中的 `y` 为
开关，因为用户随后可能通过 menuconfig 改配置，且 `m` 包同样需要修复。
工作流、软件包导出清单和 Release 逻辑保持原样。

USB NAT66 安装与首次启动脚本同属 `firmware/usb-tether/`。入口分别调用
`install-nat66.sh` 和 `apply.sh`，以保留原来的 NAT66 → mwan3 页面 →
USB 首启配置的执行顺序。首次启动脚本的 `0644` 权限也保持原样。

脚本中的运行时判断留在对应资源文件中。例如 mwan3 策略发现、服务状态
和回退逻辑在功能目录的 `helper.sh`；USB/IPv6 判断在 `firstboot.sh`。
OpenClash 的两项修复保留原有条件式 sed，以保持旧源码/已修复/未知布局
的处理行为，未在本次迁移中转换为统一补丁机制。

资源统一使用 LF，避免 Windows 检出为 CRLF 后直接复制进 Linux 软件包。
模块均由 Bash 调用，安装到路由器的 Shell 资源仍使用原来的 `/bin/sh`。

本地验证：`python -B -m unittest discover -s tests`。
