# dsh-window-fusion

一个用于 **DeepSeek Harness** 的桌面窗口整理插件：把多个独立的 AI 桌面客户端收进同一个窗口，通过顶部的标签栏切换，免去在任务栏与多个窗口之间反复跳转。

![界面预览](docs/screenshot.png)

**English** · A desktop window organizer plugin for **DeepSeek Harness** on Windows. It collects standalone AI desktop clients — ChatGPT, Gemini, Doubao, WorkBuddy and others — into a single window with a tab bar on top, so you no longer need to jump between overlapping windows. The plugin enumerates clients at the process level, strips each client's title bar and border so the content fills the area without black edges, and keeps window size and position in sync with the host window. Written in Python using only `ctypes`; no `SetParent`, no `WS_CHILD` — every client stays a real top-level window, which is why clicking and typing keep working correctly.

*Known limitation: Doubao (豆包) locks its own window size, so it will not fill the content area.*

---

## 项目背景

随着各类 Agent 桌面客户端逐渐增多，日常使用起来颇为不便。以笔者自身为例，通常需要同时打开 ChatGPT、Gemini、豆包、WorkBuddy 等多个应用，并在它们之间频繁切换。窗口层层叠放，既占用桌面空间，也影响操作效率。

为此开发了这款**桌面整理插件**，将上述场景整合为单一窗口：所有客户端共享同一块显示区域，通过顶部标签栏一键切换，视觉上等同于在一个窗口内完成全部工作。

---

## 功能特性

- **统一入口**：多个 AI 客户端收编至同一窗口，标签栏一键切换。
- **界面无痕**：自动移除客户端窗口的标题栏与边框，并关闭 DWM 非客户区渲染，内容区完整铺满，不产生黑边。
- **进程级检索**：点击 `+` 按**进程**枚举本机 AI 客户端，只要后台存在即可被检索到，不依赖当前是否已打开窗口。
- **尺寸跟随**：客户端尺寸始终与主窗口内容区同步；拖动、缩放主窗口时客户端实时跟随。
- **统一最小化**：在任意客户端上执行最小化，整组窗口一并收至任务栏。
- **干净退出**：点击标签上的 `×` 后客户端转为后台运行，桌面与任务栏均不留残余窗口。
- **层级正确**：标签栏跟随主窗口层级，其他程序置于前景时不会悬浮遮挡。

---

## 支持的 AI 客户端

插件通过进程名匹配识别客户端，目前覆盖以下产品：

| 类别 | 客户端 |
| --- | --- |
| 对话助手 | ChatGPT、Claude、Gemini、Grok、Copilot、Perplexity、Poe、Character.AI、You.com |
| 国产大模型 | 豆包、DeepSeek、Kimi、通义千问、Qwen |
| 桌面客户端 | WorkBuddy、ZCode、Cherry Studio、Chatbox、ChatWise、LM Studio |
| 编程工具 | Cursor、Windsurf、Antigravity |
| 其他 | Monica、Sider、Notion |

已在 **WorkBuddy**、**Gemini**、**ChatGPT**、**豆包**、**ZCode** 上完成实际验证。

若需增加新的客户端，可在 `dsh_host.py` 的 `_AI_HINTS` 中追加对应的进程名关键字。

---

## 已知问题

### 豆包（Doubao）会触发小窗显示

豆包客户端的窗口尺寸由其自身布局逻辑锁定，外部无法通过 `SetWindowPos` 调整。因此收编后它仍会以原始尺寸（约 520×720）显示在内容区左上角，不会铺满整个内容区，右侧会露出主窗口背景。

这是应用自身的行为限制，无法通过窗口句柄层面的操作绕过。如需完整铺满，建议改用自适应布局的客户端（如 WorkBuddy、Gemini、ChatGPT）。

### 其他说明

- 部分经过高度定制的客户端会拒绝外部调整尺寸，其表现与豆包类似。
- 从系统托盘恢复的客户端，其内置浏览器视图可能不会立即重绘，需在应用内切换一次页面才会恢复内容。

---

## 安装

### 前置条件

- Windows 10 / 11
- Python 3.11 及以上（需安装 `pywin32` 之外的仅标准库依赖，本项目仅使用 `ctypes`，无需额外安装）
- DeepSeek Harness 桌面版

### 部署步骤

1. 将 `plugin-dsh-window-fusion` 目录复制到 DSH 的插件目录；
2. 在 DSH 配置中启用插件（`dsh.profile.bundles` 中加入 `dsh-window-fusion`）；
3. 重启 DeepSeek Harness，插件会自动拉起伴生进程。

---

## 使用说明

| 操作 | 说明 |
| --- | --- |
| 点击标签 | 切换到对应客户端 |
| 点击标签上的 `×` | 客户端转入后台，桌面与任务栏不留残余 |
| 点击 `+` | 打开客户端选择列表，选中即可收编 |
| 拖动主窗口 | 所有客户端同步移动 |
| 缩放主窗口 | 所有客户端同步缩放至内容区尺寸 |

---

## 交给 AI 助手安装

本插件同样可以由 AI 助手（DeepSeek Harness、Claude Code、Cursor 等具备文件读写与命令执行能力的智能体）完成部署。将下面这段指令原样发送给助手即可：

```text
请帮我在本机安装 dsh-window-fusion 插件（GitHub: https://github.com/zwh0714/dsh-window-fusion）。

要求：
1. 克隆仓库到本地任意目录；
2. 将 plugin-dsh-window-fusion 目录部署到 DSH 的插件目录，
   并在 DSH 配置的 dsh.profile.bundles 中加入 dsh-window-fusion；
3. 确认本机已安装 Python 3.11+，且 pythonw.exe 可用；
4. 安装完成后重启 DeepSeek Harness，并检查伴生进程是否正常拉起；
5. 若启动失败，请读取 %LOCALAPPDATA%\AIWindowFusion\plugin.log 定位原因并修复。

环境说明：Windows 10/11，DeepSeek Harness 桌面版。
请先说明你计划执行的每一步，等我确认后再动手。
```

### 让助手排查问题

若插件行为异常，可把以下信息一并提供给助手，便于快速定位：

```text
插件运行异常，请帮忙排查。

现象：（在这里描述，例如"点 + 加不进豆包"）
日志：%LOCALAPPDATA%\AIWindowFusion\plugin.log
状态：%LOCALAPPDATA%\AIWindowFusion\dsh_host.json

请先读取日志确认是否有异常，再检查伴生进程是否在运行，最后给出修复方案。
```

### 给助手的技术要点

如果助手需要修改代码，以下约定可以减少试错：

- 客户端一律保持顶层窗口，**不要**改用 `SetParent` + `WS_CHILD`，否则会出现「看得见、点不到」；
- 跨进程窗口定位优先使用异步（`SWP_ASYNCWINDOWPOS`），避免阻塞主窗口的拖动循环；
- 静止状态不应产生任何窗口操作，否则会出现频闪；
- 新增客户端支持时，在 `dsh_host.py` 的 `_AI_HINTS` 中追加进程名关键字即可。

---

## 工作原理

### 采用「切换器」而非「窗口融合」

每个客户端**始终保持为独立的顶层窗口**。插件不执行 `SetParent`、不修改 `WS_CHILD` 风格，仅做三件事：

1. 将选中窗口的位置与尺寸设置为主窗口内容区；
2. 将其提升至主窗口上方并移交键盘焦点；
3. 其余成员以 `SW_HIDE` 隐藏。

同一时刻仅显示一个客户端。这样做的原因是：一旦将窗口真正嵌入（`SetParent`），画面由 Chromium 合成层统一绘制，客户端的点击、输入法与窗口按钮会逐层错位，且主窗口每次重绘都需要重新同步，极易出现「看得见、点不到」的问题。

### 视觉无痕的实现

收编时移除标题栏与边框，并关闭 DWM 为非客户区绘制的边框与阴影（`DWMNCRP_DISABLED`），因此内容恰好铺满内容区，无标题栏、无黑边。

### 避免闪烁与卡顿

- 位置变化只调用 `MoveWindow`，不触发标签栏重绘；
- 拖拽期间使用异步窗口定位（`SWP_ASYNCWINDOWPOS`），避免阻塞主窗口的拖动循环；
- 静止状态不产生任何窗口操作。

---

## 目录结构

```
dsh-window-fusion/
├── dsh_host.py                     插件主进程（窗口接管、标签栏、下拉列表）
├── win32.py                        Win32 API 封装（枚举、样式、窗口区域、日志）
├── layered.py                      分层窗口绘制（标签栏与下拉列表）
├── w32ui.py                        轻量窗口类与消息循环
├── plugin-dsh-window-fusion/       DSH 插件包
│   ├── package.json
│   ├── cordis.patch.yml
│   ├── lib/plugin.js               插件入口，负责拉起伴生进程
│   └── runtime/                    运行时副本（Python 源码）
└── docs/
    └── screenshot.png
```

---

## 技术限制

- 客户端窗口被定位为主窗口内容区的等大矩形，因此**主窗口无法向上缩放或最大化**（子窗口会被裁剪）。这是当前方案的固有限制。
- 客户端尺寸由主窗口决定，不支持在内容区内为各客户端单独设定不同尺寸。
- 窗口控制仅作用于窗口矩形，无法改变应用内部的布局逻辑，故部分锁定尺寸的客户端无法铺满。

---

## 许可

本项目基于 [MIT License](LICENSE) 开源，可自由使用、修改与分发，包括商业用途。

如果这个插件对你有帮助，欢迎点一个 Star，也欢迎提交 Issue 反馈问题或补充更多客户端的适配。
