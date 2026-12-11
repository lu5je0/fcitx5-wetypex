# Fork 变更记录

当前以 panxuc/fcitx5-wetypex 的 [v3.0.3.697-2](https://github.com/panxuc/fcitx5-wetypex/releases/tag/v3.0.3.697-2) 为基线。合并前的 fork 最后一个提交是 `8e6ef47`，合并提交是 `9fa17ab`。

## Fork 保留的行为

| 功能 | 行为 |
| --- | --- |
| 按应用记住中英文 | 同一应用的输入框共享上次选择，切换应用或切回 WeTypeX 时恢复。记忆保存在 Fcitx5 进程中，初次使用的应用采用 `default_language`。本机设为英文，fork 的内置默认值仍为中文。关闭 `remember_language_per_app` 后，各应用共享一个中英文状态。 |
| 清除候选词学习 | 在中文候选中，`Ctrl+Backspace` 清除高亮词的学习记录。自造词会消失，内置词恢复原排序，之后仍可重新学习。已验证 x86_64 原核 2.2.3.657 和 3.0.3.697。`Ctrl+Delete` 使用原版屏蔽列表。 |
| 中英文 D-Bus 接口 | 会话总线上的 `org.fcitx.Fcitx5` 在 `/wetypex` 提供 `org.fcitx.Fcitx.WeTypeX1` 的 `IsAsciiMode()` 和 `SetAsciiMode(b)`。切换会取消当前组合并更新所属应用的语言选择。 |
| 普通候选分页 | 普通单行面板也分批加载后续候选，能翻页并选择第 50 项以后的生僻字。沿用上游扩展候选的 512 项和字节数上限。候选回包中的预编辑只有在内容、格式或光标变化时才更新，提交后重新开始的相同拼写也会正常显示。 |
| tmux 前缀透传 | 空闲时 `Ctrl+B` 及随后的一个命令键交给应用，包含该键的重复事件和释放。切走输入焦点或重置时清除待处理的前缀。 |

## 合并后使用的上游实现和本机配置

- **裸按 Shift**提交原始拼写并切换语言，由上游实现。修饰键组合按各自的快捷键处理。
- **剪贴板同步保留 Wayland 输入焦点**由上游实现。没有可用的 data-control 协议时使用静默 XWayland 路径，读取失败就跳过该轮。
- **预编辑和候选窗**使用上游的异步更新逻辑。旧 fork 的 `preedit_cursor_at_beginning` 开关已移除。本机由 dotfiles 中 Fcitx5 的 `preedit-anchor.patch` 固定外部候选窗位置，应用内光标仍可随拼写移动。
- **状态图标、候选标签、每页默认数量和微信表情**采用上游的显示策略。每页候选默认 5 项，可在用户设置中修改。普通应用可使用 Unicode emoji，微信专用表情按应用识别。
- **Nix 打包及原核安装**沿用上游 flake 的包输出。fork 的 Nix 包根据兼容清单直接获取官方 ZIP，校验并把原核、词典及配套资源放进 Nix store。dotfiles 直接引用该包，原核版本随 NixOS 配置更新和回滚。词库、配对和同步状态继续保存在用户目录。设置 `bundleOriginalRuntime = false` 可使用用户级原核安装。TLS 证书与 JSON UTF-8 校验由上游实现。

## 回归检查

- `tests/fcitx_dbus_smoke.py` 在独立会话中验证实际加载的插件、中英文状态、D-Bus、裸按 Shift、tmux 前缀及生僻字分页。系统构建验证时用 `--fcitx` 指向同一系统闭包内的 Fcitx5。
- `tests/backend_forget_smoke.py` 使用临时词库验证内置词恢复排序、自造词清除和重新学习、屏蔽列表及重启后的结果。
- 两个脚本均用 `--package` 指定系统包。省略 `--runtime` 可在空白用户目录中验证 Nix 自带原核，指定 `--runtime` 可测试用户级原核。合并后验证系统构建和原核首次启动。
