# DesktopNote

[English](README.md) | 简体中文

![Platform](https://img.shields.io/badge/platform-Windows%2010%20%7C%2011-lightgrey)
![Python](https://img.shields.io/badge/python-3.10%2B-lightgrey)
![Version](https://img.shields.io/badge/dynamic/toml?url=https%3A%2F%2Fraw.githubusercontent.com%2FSinGuLaRiTy2001%2FDesktopNote%2Fmain%2Fpyproject.toml&query=%24.project.version&label=version&color=lightgrey)
[![CI](https://github.com/SinGuLaRiTy2001/DesktopNote/actions/workflows/ci.yml/badge.svg)](https://github.com/SinGuLaRiTy2001/DesktopNote/actions/workflows/ci.yml)
[![License](https://img.shields.io/badge/license-MIT-lightgrey)](LICENSE)

DesktopNote 是一款轻量的 Windows 桌面便笺应用。毛玻璃效果的便笺可以记录文本、待办事项和提醒事项，在浅色或深色模式下都能与任意壁纸自然融合，并始终停留在你放置的位置——无论是在哪块显示器上，还是暂时收起在屏幕边缘、需要时再滑出。

它适合那些工作时想一直看得见的小事：购物清单、接下来的三项任务、下午三点的电话。便笺会自动保存，提醒事项到期时会通知你，命令行还能让脚本和 AI 智能体帮你往便笺里添加内容。

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/screenshot-dark.png">
  <img src="docs/screenshot-light.png" width="860" alt="DesktopNote 便笺：待办、提醒、Markdown、代码，以及在独立面板中打开的条目">
</picture>

## 功能

### 便笺与效率

- 每张便笺可包含三种条目：自由文本、可勾选完成的待办事项，以及带日期和时间的提醒事项。
- 提醒事项在一小时内到期时变为橙色，到期时显示 Windows 通知。
- 可为便笺添加标题；按住条目片刻再拖动，即可调整顺序。
- 便笺中的每项更改都可撤销和重做；支持键盘快捷键，并可跨条目选择文本。
- 条目支持 Markdown：标题、列表、链接，以及带语法着色的代码块。
- 在便笺与其他应用之间复制和粘贴时保留格式。
- 便笺中可以放图片：粘贴或拖入即可，单击可放大查看。
- 把条目拖出便笺，即可在单独的面板中打开。
- 在当前便笺或所有便笺中查找文本。
- 颜色标签：可从预设颜色或任意自定义颜色中选择，便于区分不同便笺。
- 窗口置顶：让需要的便笺始终显示在其他窗口之上；全屏游戏和视频仍会盖住它们。

### 桌面体验

- 毛玻璃效果的便笺，跟随 Windows 的浅色或深色模式，也可手动选择主题。
- 对齐吸附：把便笺拖到另一张便笺附近，它会贴靠过去并与之边缘对齐；靠近显示器边缘时会贴住边缘。
- 屏幕边缘停靠：把便笺、面板或放大的图片推入任意显示器的左、右或上边缘即可收起，或让它贴靠一张已收起的便笺；光标移到边缘时它会滑出。
- 混合 DPI 多显示器支持：可在 Windows 显示缩放不同的显示器之间移动便笺，便笺保持原有大小。
- 通过系统托盘菜单新建便笺、把所有便笺带到最前、按名称跳转到某张便笺、查看每张便笺的完成进度，以及更改设置。
- 流畅的缓动动画，支持英文和简体中文，并提供五档文字大小。

### 自动化与可靠性

- 命令行工具 `desktopnote-cli` 可读取和修改便笺，并以 JSON 输出，适用于脚本和 AI 智能体。
- 输入时自动保存，同时保留上一版本的备份，以及最近一周每天一份的副本。
- 按需检查更新并一键安装；更新中断时会自动回滚。

## 安装

需要 64 位 Windows 10 或 11。完整的毛玻璃效果需要 Windows 11 22H2 或更高版本；更早的版本使用较简单的模糊效果。

1. 从 [Releases](https://github.com/SinGuLaRiTy2001/DesktopNote/releases) 下载 `DesktopNote-<version>-win64.zip`。
2. 解压到任意位置（例如 `%LOCALAPPDATA%\Programs\`），然后运行 `DesktopNote\DesktopNote.exe`。无需安装。
3. 如果 Windows 提示这是来自未知发布者的应用，请选择 **更多信息** → **仍要运行**。

如需移除 DesktopNote，先关闭 **开机自动启动**，退出应用，再删除其文件夹。你的便笺仍保存在数据文件夹中（见[数据与隐私](#数据与隐私)）。

## 快速上手

DesktopNote 在系统托盘中运行，并随 Windows 一起启动。首次启动时，一张欢迎便笺会介绍基本用法。界面中把每张便笺称为“记事板”。

- **新建便笺：** 在托盘菜单或便笺的 **⋯** 菜单中选择 **新建记事板**。拖动顶部的小横条可移动便笺，拖动边缘或角落可调整大小。
- **编辑：** 双击便笺，或点按右下角的铅笔按钮。用底部的按钮添加文本、待办事项和提醒事项，然后点按 **完成** 或按 `Esc`。
- **删除条目：** 编辑时按住条目的 **×**，直到圆环闭合。按 `Ctrl+Z` 即可恢复。
- **整理：** 按住条目片刻，再拖到新位置；拖出便笺则会在单独的面板中打开它。
- **查找：** 按 `Ctrl+F`。点按箭头旁的按钮可查找所有便笺。
- **收起便笺：** 把便笺推入显示器的左、右或上边缘，直到它变为半透明，然后松开。把光标移到留下的细边上即可让它滑出。
- **颜色标签与设置：** 便笺的 **⋯** 菜单中有颜色标签和 **置于顶层**。右键单击托盘图标可查看便笺列表和 **设置**。

### 快捷键

| 按键 | 作用 |
| --- | --- |
| `Ctrl+E` | 开始或结束编辑 |
| `Tab`、`Shift+Tab` | 移到下一条或上一条；在最后一条按 `Tab` 会新增一条 |
| `Ctrl+Enter` | 在下方新增一条 |
| `Ctrl+Z`、`Ctrl+Y` | 撤销和重做便笺中的任何更改 |
| `Ctrl+F` | 查找；按 `Enter` 和 `Shift+Enter` 跳到下一个和上一个结果 |
| `Ctrl+B`、`Ctrl+I`、`Ctrl+Shift+X`、`Ctrl+K` | 粗体、斜体、删除线、链接 |
| `Ctrl+Shift+V` | 粘贴为纯文本 |
| `Esc` | 结束编辑，或关闭查找栏 |

## 命令行

`desktopnote-cli.exe` 位于 `DesktopNote.exe` 旁边。脚本和 AI 智能体可以用它读取便笺，以及添加、修改、勾选或删除条目。

```text
desktopnote-cli notes                                            # 所有便笺：id、标题、条目数
desktopnote-cli show Work                                        # 一张便笺及其条目（含 id）
desktopnote-cli add todo "Reply to Anna" --note Work             # 添加到 "Work"，不存在则新建
desktopnote-cli add reminder "Dentist" --due "2026-11-05 09:00"  # 添加到 "Inbox"
desktopnote-cli edit <item id> --text "Reply by Friday" --done   # 另有 --due、--no-due、--undone
desktopnote-cli delete <item id>                                 # 删除一个条目
```

每条命令都以 JSON 输出结果，`desktopnote-cli --help` 列出所有命令。DesktopNote 运行时，修改会立即显示。

## 数据与隐私

便笺和设置保存在 `%APPDATA%\DesktopNote\notes.json` 中（**设置** → **打开数据文件夹**），输入时自动保存。DesktopNote 会把上一版本保留为 `notes.json.bak`，并在 `backups\` 中保留最近一周每天一份副本。如需恢复，先退出 DesktopNote，再用其中一份覆盖 `notes.json`；要把便笺迁移到另一台电脑，复制整个文件夹即可。

无法读取的便笺文件永远不会被覆盖：DesktopNote 会保留它，从备份中恢复便笺，并在托盘中提示你。

DesktopNote 不会上传或同步你的便笺。它只在你点按 **检查更新** 时联网，向 GitHub 查询并下载最新版本。你允许使用命令行的脚本和 AI 智能体，会按各自的方式处理便笺。

## 获取帮助

请在 [GitHub Issues](https://github.com/SinGuLaRiTy2001/DesktopNote/issues) 中报告问题或提问，并附上 **关于 DesktopNote** 中显示的版本号。警告和错误会记录在数据文件夹中的 `desktopnote.log` 里。

## 开发

需要 Windows 上的 Python 3.10 或更高版本。开发在 `dev` 分支上进行，`main` 分支保存最新的发布版本；请基于 `dev` 修改代码和提交拉取请求。

```powershell
git clone -b dev https://github.com/SinGuLaRiTy2001/DesktopNote.git
cd DesktopNote
py -3 -m venv .venv
.\.venv\Scripts\pip install -e ".[dev]"          # PySide6，以及用于代码检查的 ruff
.\.venv\Scripts\pythonw DesktopNote.pyw         # 运行应用
.\.venv\Scripts\python -m desktopnote.cli list  # 运行命令行
```

按 CI 的方式运行测试和代码检查：

```powershell
$env:QT_QPA_PLATFORM = "offscreen"              # 可选：不在屏幕上显示窗口
.\.venv\Scripts\python -m unittest discover tests
.\.venv\Scripts\ruff check .                  # 代码和文档字符串
npx markdownlint-cli2                           # Markdown 格式；需要 Node.js
```

| 路径 | 用途 |
| --- | --- |
| [`desktopnote/`](desktopnote/) | 应用程序及其命令行和更新程序 |
| [`tests/`](tests/) | 自动化测试 |
| [`tools/`](tools/README.md) | 屏幕检查工具：对齐、文字大小、对比度和启动时间 |
| [`scripts/`](scripts/) | 发布构建与 CI 测试运行 |
| [`docs/`](docs/) | [架构](docs/ARCHITECTURE.md)、[设计决策](docs/decisions/)、[发布流程](docs/RELEASING.md)（英文） |
| [`CLAUDE.md`](CLAUDE.md) | 产品要求，以及代码、文档和提交的规则（英文） |
| `DesktopNote.pyw`、`DesktopNoteCLI.py` | 应用和命令行的启动脚本 |

各版本的变更见 [CHANGELOG.md](CHANGELOG.md)。

## 许可证

[MIT](LICENSE)。Windows 发布版本包含 Qt、PySide6 和 Python；详见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
