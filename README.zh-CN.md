# telegram-scheduler

> ▶ **建议打开方式（源码版）**：在 GitHub 按「Code → Download ZIP」下载并解压，先执行一次 `python -m pip install -r requirements.txt`，之后双击 **`tg_sched_gui.bat`** 启动图形界面（不显示 CMD 黑窗；需要 Python 3.10+）。

> 🟦 **免安装便携版（可选项）**：解压 `TelegramScheduler-Portable-v1.0.0.zip` 后运行 `TelegramScheduler.exe`，**不需安装 Python 或软件包**。便携版是**未签名**的 PyInstaller 打包，Windows SmartScreen 或杀毒软件（例如 360）可能误报或拦截；请先核对发行版 SHA-256，**不要关闭杀毒保护或直接加入信任**。若被拦截，请改用源码版的 `tg_sched_gui.bat`。

语言：[繁體中文](README.md) | [简体中文](README.zh-CN.md) | [English](README.en.md)

一个运行于 Windows 的 Telegram Desktop 排程消息管理工具：通过图形界面或命令行，为任意群组／频道／对话创建 **Telegram 原生排程消息**，并按照自定义重复规则自动补充排程。

![简体中文界面](screenshots/ui_main_zh_hans.png)

![简体中文深色界面](screenshots/ui_main_zh_hans_dark.png)

> 截图使用测试配置（目标群组 `TEST`），不代表任何实际使用的私人配置。

## 一、项目定位

Telegram Desktop 的「排程消息」原生功能一次只能创建一条，并且有「每个对话最多 100 条待发排程」的限制。本项目负责：

1. 按照重复规则展开未来的发送时段；
2. 通过 UI Automation 操作已登录的 Telegram Desktop，创建原生排程；
3. 记录已创建的排程，避免重复；
4. 在名额空出时自动补充下一批时段。

本工具 **不使用 Telegram API、Bot Token 或账号密码**，也不直接发送消息。实际发送时间由 Telegram 服务器按照原生排程执行，因此排程创建完成后，即使关机也能照常发送。

## 二、核心功能

### 1. 任意对话、消息与重复规则

- **任意对话**：按完整显示名称精确搜索并切换群组、频道、机器人、私聊或「已保存的消息」；可指定对话类型。
- **任意消息**：直接输入文本（支持 emoji、多行、空白），或从 UTF-8 文本文件读取（`message_file`）。
- **多种重复规则**：
  - 每日／每周固定时间（可设置多个 `HH:MM`、星期几、起止日期）
  - 固定间隔重复（每 N 分钟，可设置每日生效时间段与起止日期）
  - 一次性（可一次列出多个日期时间）
- **多个工作**：同一配置文件可设置多个工作，各自指定对话、消息、规则与待发上限。

### 2. 自动补排与名额管理

- 计算每个对话当前已有多少条待发排程，只使用剩余名额。
- `watch`（或图形界面的「开始自动排程」）会定时重新规划并补充排程，直到达到上限或没有可排时段。
- 每个工作可设置 `max_pending`（0–100），同一对话的多个工作共用 Telegram 的 100 条总上限。
- `min_lead_seconds` 可避免创建距离现在太近、来不及处理的时段（默认 120 秒）。

### 3. 避免重复与状态记录

- 使用 `state.json`（ledger）记录已创建的「工作＋时段＋消息内容」。
- 相同的排程不会重复创建；如果消息内容改变，会被视为新的一条。
- `--force` 可忽略记录（可能造成重复，默认不建议使用）。
- `dry-run` 与界面「预览」只做试算，不操作 Telegram、不写入状态文件。

### 4. 完整图形界面（PySide6 / Qt 6）

- 工作列表：新增、复制、删除、上移／下移工作；按住 Ctrl 或 Shift 可多选任务后一次删除（至少保留一个任务）；栏宽自动填满可用宽度。
- 工作设置：名称、对话类型、最多保留条数、对话名称、消息内容、排程规则。
- 全局设置：时区、最小提前量、自动排程间隔、状态文件、日志目录、Telegram 窗口位置与大小。
- 操作按钮：
  - **预览**：预览接下来会创建的排程（对应 CLI `dry-run`）。
  - **立即创建排程**：执行一轮实际创建（对应 CLI `run`）。
  - **开始自动排程／停止自动排程**：后台定时补充排程（对应 CLI `watch`），可按按钮停止。
  - **查看排程数**：只读检查配置中各对话当前已有多少条待发排程。
  - **清除历史记录**：确认后清空界面运行日志、删除 `logs/` 下的 `*.log` 并重置 `state.json`（已在 Telegram 创建的排程不受影响，但工具会忘记记录，之后可能重复补充排程）。
- 执行日志即时显示，后台任务进行中会锁定编辑字段，避免配置不一致。
- **鼠标移动时自动暂停**：执行「立即创建排程」或「开始自动排程」时，会先等待鼠标停止移动 5 秒后才开始；执行中只要检测到鼠标移动，会在当前这条排程完成后立即暂停自动化（状态栏与日志同步提示），鼠标停止移动 5 秒后自动继续。
- 关闭程序时如果仍有后台任务，会先要求确认。
- **对话名称输入**：支持中文 IME、英文、数字、符号与空格；可用右键菜单或快捷键（`Ctrl+A` 全选、`Ctrl+C/V/X`、`Ctrl+Shift+Insert`）剪切／复制／粘贴；粘贴内容中的换行会转为空格，保存时仅去除首尾空白并保留名称内部空格。
- **字体大小**：右上角「字体大小」可调 8–12（默认 10、步进 1），按 Enter、失去焦点或按上下箭头即刻生效；设置与语言／主题一同保存在 `ui_prefs.json`，重新打开后沿用。列表栏宽会随字体自动调整。
- **流畅拖动窗口**：界面采用 Qt 6 原生控件栈；移动窗口时不会重建布局，也不会整窗重绘，按钮与面板拖动不会拖影。默认窗口 1180×820，可自由缩放。
- **无黑窗启动**：`tg_sched_gui.bat` 会通过 `tg_sched_gui.vbs` 和 `pythonw` 启动 `tg_sched_gui_qt.pyw`；也可直接双击 `tg_sched_gui.vbs` 或 `pythonw tg_sched_gui_qt.pyw`。子进程（`tg_sched.py`、PowerShell UIA 桥接）同样以不显示窗口的方式启动；未预期错误与回溯写入 `logs/gui_error.log`。旧 Tkinter 启动文件（`tg_sched_gui.pyw`／`tg_sched_gui.py`）保留作为备用入口。

### 5. 多语言界面

- 支持 **繁體中文／简体中文／English** 三种界面语言。
- 右上角「语言」下拉菜单可即时切换，无需重新启动。
- 语言偏好保存在 `ui_prefs.json`，下次打开时沿用。
- 右上角可切换「☀ 浅色／☾ 深色」主题（使用 PySide6 内置的 Qt QSS 浅色／深色样式表即时生效），主题偏好同样保存在 `ui_prefs.json`，重新打开时沿用。
- 切换语言或主题都不会改变已填写的配置值、消息内容与运行日志。
- 切换界面语言不会改变已填写的配置值、消息内容，也不会改变 Telegram Desktop 本身的界面语言。
- 界面字符串集中在 `tg_i18n.py`，便于扩展其他语言。

### 6. 命令行工具（CLI）

- `tg_sched.py` 提供 `run`、`dry-run`、`watch`、`status` 子命令。
- 支持 `--config` 指定配置文件，`--force` 忽略 ledger。
- 提供 `tg_sched.bat` 与 `tg_sched_gui.bat` 两个 Windows 批处理文件，可直接双击或在计划任务中使用。
- 退出码：`0` 成功（含无事可做）、`1` 界面自动化失败、`2` 配置错误。

### 7. 记录与错误截图

- 日志与失败截图写入 `log_dir`（默认 `logs/`）。
- 操作失败（例如找不到对话、排程对话框未打开、数量不符）时会留下截图，方便排查。
- `tg_sched.py status` 可查看当前配置与 ledger 中记录的未来排程。

## 三、系统要求

- Windows 10 / 11（Win32、Windows PowerShell 5.1、UI Automation）
- 已登录的 Telegram Desktop（需保持运行）
- 便携版（`TelegramScheduler.exe`）：Windows x64，不需安装 Python；源码版才需要以下 Python 软件包
- Python 3.10 以上（本机以 Python 3.14 测试）
- Pillow、ttkbootstrap 2.2.9 以上、PySide6-Essentials 6.12.1 以上与 tzdata：`python -m pip install pillow ttkbootstrap PySide6-Essentials tzdata`
- 执行补充排程时，Windows 桌面需处于解锁状态。

## 四、安装与启动

### 方式 A：源码版（建议，需要 Python）

1. 解压 ZIP（或 clone 项目）到任意文件夹，例如 `C:\telegram-scheduler`。
2. 一次安装全部依赖：
   ```powershell
   python -m pip install -r requirements.txt
   ```
   （核心为 pillow、PySide6-Essentials、tzdata；ttkbootstrap 仅用于旧版 Tk 备用界面。）
3. 如果没有 `config.json`，复制示例：
   ```powershell
   copy config.example.json config.json
   ```
   再改成自己的对话、消息与排程规则。
4. 启动图形界面：
   ```powershell
   python tg_sched_gui_qt.py --config config.json
   ```
   **建议直接双击 `tg_sched_gui.bat`**（不显示 CMD 黑窗）；也可直接运行 `tg_sched_gui.vbs` 或 `pythonw tg_sched_gui_qt.pyw --config config.json`。旧 Tkinter 入口仍可使用 `python tg_sched_gui.py --config config.json`。

### 方式 B：便携版（免安装 Python；未签名，可能被杀毒软件误报）

1. 下载 GitHub Release 的 `TelegramScheduler-Portable-v1.0.0.zip`，核对 SHA-256 后解压到任意可写文件夹（请保留 `_internal` 与 `cli/` 与 exe 同层）。
2. 双击 `TelegramScheduler.exe`，不会出现 CMD 黑窗。首次启动若没有 `config.json`，程序会自动复制 `config.example.json` 与示例 `messages/`；接着在界面把「对话名称」改成你的 Telegram 显示名称并按「保存配置」。
3. 若 Windows SmartScreen 或杀毒软件（例如 360）警告或拦截：**不要关闭杀毒保护或直接加入信任**；先比对文件杂凑与发行版 SHA-256，确认来源后自行决定；若无法确认，请改用「方式 A：源码版」的 `tg_sched_gui.bat`。
4. `state.json`、`ui_prefs.json`、`logs/` 与失败截图都会写入 exe 同层文件夹；升级便携版时可保留它们。命令行版本位于 `cli\TelegramSchedulerCLI.exe`。

## 五、快速开始（GUI）

1. 打开 `tg_sched_gui.bat`（可加 `--config config.test.json` 测试）。
2. 在左侧「工作列表」按「新增」，编辑：
   - 名称、对话类型（不限／群组／频道／机器人／私聊／用户）、最多保留条数
   - 对话名称（需与 Telegram 显示名称完全一致）
   - 消息内容：直接输入，或勾选「读取文本文件 (message_file)」
   - 排程时间：每日／每周固定时间、固定间隔重复或一次性
3. 按「保存配置」。
4. 先按「预览」确认要创建的时段（不操作 Telegram）。
5. 按「立即创建排程」执行一轮；确认对话框后请勿操作鼠标键盘，等待完成。
6. 需要持续补充排程时按「开始自动排程」，可随时按「停止自动排程」。
7. 按「查看排程数」可只读查看当前待发数量。

> 第一次可使用 `config.test.json`：目标为群组 `TEST`、每天 12:00、最多 2 条，消息标明可删除。确认流程正常后再换成正式配置。

## 六、排程规则与展开方式

- **固定时间**：
  ```json
  { "times": ["00:00", "12:00"], "weekdays": ["mon", "tue"], "start_date": "2027-01-01", "end_date": "2027-03-31" }
  ```
  `times` 为 24 小时制 `HH:MM`；`weekdays` 可用 `mon..sun` 或完整星期名称，省略表示每天；`start_date`、`end_date` 可省略（包含当日）。
- **固定间隔**：
  ```json
  { "interval": { "every_minutes": 30, "active_start": "08:00", "active_end": "22:00" }, "start_date": "2027-01-01" }
  ```
  从 `active_start` 起每 N 分钟一次，不含 `active_end`；`every_minutes` 范围 1–1440。
- **一次性**：
  ```json
  { "once": ["2027-01-01 09:00", "2027-01-02 09:00"] }
  ```
  也支持单一时间 `at`，格式 `YYYY-MM-DD HH:MM` 或 ISO 8601。

排程会按配置的时区展开成未来时段，再由 Telegram Desktop 创建为多条原生排程。

## 七、配置文件参考

### 最外层字段

| 字段 | 说明 |
| --- | --- |
| `timezone` | IANA 时区名称，例如 `Asia/Hong_Kong`；不填使用系统时区 |
| `window` | `x`、`y`、`width`、`height`（至少 1200x800，建议 1500x1000）、`restore`（结束时还原窗口位置） |
| `min_lead_seconds` | 距现在小于此秒数的时段不创建（默认 120） |
| `watch_interval_seconds` | `watch` 每轮间隔秒数（默认 300） |
| `state_file` | 排程记录 JSON 路径（默认 `state.json`，相对于配置文件所在文件夹） |
| `log_dir` | 日志与失败截图文件夹（默认 `logs`） |
| `jobs` | 非空的工作列表 |

### 工作（job）字段

| 字段 | 说明 |
| --- | --- |
| `name` | 工作名称（显示于记录与日志；未填自动 `job-1`…） |
| `chat` | 对话完整名称（精确比对；请避免在公开文档贴出私人名称） |
| `chat_type` | `any`、`群組`、`頻道`、`機器人`、`私聊`、`使用者` |
| `message` 或 `message_file` | 二选一：直接写消息，或指定文件路径。消息不可空白、最多 4096 UTF-16 单位；文件以 UTF-8 读取并去除结尾换行；中间换行与 emoji 原样保留 |
| `schedule` | 排程规则（固定时间／间隔／一次性） |
| `max_pending` | 此工作在该对话最多同时保留多少条待发排程（0–100，默认 100；同对话多个工作共用总上限 100） |

完整示例见 `config.example.json`。

## 八、命令行参考

```powershell
python tg_sched.py dry-run --config config.json   # 只预览
python tg_sched.py run --config config.json       # 执行一轮补充排程
python tg_sched.py watch --config config.json     # 持续定时补充（Ctrl+C 停止）
python tg_sched.py status --config config.json    # 显示配置与 ledger 中未来排程
```

- `--force` 可忽略 ledger 已记录项目（可能造成重复排程）。
- 也可用 `tg_sched.bat run` 等批处理文件执行。

### 开机或后台自动补充排程

可以在 Windows「任务计划程序」创建工作：执行程序选 `tg_sched.bat`、参数填 `run`、设置重复周期（例如每 5 分钟），并勾选「只在用户登录时运行」。同样可使用图形界面的「开始自动排程」保持程序打开。

> 注意：`tg_sched.py watch` 会在前台操作 Telegram Desktop，执行期间请不要使用键盘鼠标；如果桌面锁定或屏幕保护程序启动，自动化会失败。

## 九、项目结构

| 文件／文件夹 | 用途 |
| --- | --- |
| `tg_sched.py` | CLI 入口 |
| `tg_sched_gui_qt.py` | 图形界面（PySide6 / Qt 6，默认入口） |
| `tg_sched_gui_qt.pyw` | 无控制台窗口的 Qt 图形界面入口 |
| `tg_sched_gui.py` | 旧版 Tkinter + ttkbootstrap 图形界面（兼容备用） |
| `tg_sched_gui.bat` | 启动 GUI 的批处理文件（改用隐藏窗口的 VBS／pythonw 启动） |
| `tg_sched_gui.vbs` | VBScript 隐藏窗口启动器（不显示 CMD 黑窗） |
| `tg_sched_gui.pyw` | 无控制台窗口的 Python GUI 入口 |
| `tg_sched.bat` | CLI 批处理文件 |
| `tg_i18n.py` | 多语言翻译与语言偏好读写 |
| `tg_theme.py` | 浅色／深色主题偏好读写（Qt QSS 配色与旧版 ttkbootstrap 对应） |
| `tg_paths.py` | 源码版与 PyInstaller 冻结版的数据／资源路径整合 |
| `packaging/build_portable.ps1` | 重新构建免安装便携 ZIP 的 PyInstaller 构建脚本 |
| `requirements.txt` | Python 套件需求（Pillow、ttkbootstrap、PySide6-Essentials、tzdata） |
| `tg_schedule_core.py` | 配置验证、排程展开、去重 ledger、规划逻辑 |
| `tg_ui.py` | Telegram Desktop 自动化（找窗口、切对话、数排程、创建排程） |
| `tg_uia.ps1` | UI Automation 桥接程序（PowerShell） |
| `config.example.json` | 配置示例 |
| `config.test.json` | 测试用配置（群组 `TEST`） |
| `messages/` | 消息文本文件示例（UTF-8） |
| `screenshots/` | 三种语言、浅色与深色界面截图 |
| `tests/` | `unittest` 测试（核心、GUI 辅助、菜单定位、多语言、主题、输入／字体／无黑窗／滚动条重绘） |
| `state.json` | 排程记录（程序自动维护，不建议手动修改） |
| `ui_prefs.json` | GUI 语言、主题与字体大小偏好（可不存在，默认繁體中文、浅色、字号 10） |
| `logs/` | 日志与失败截图 |

## 十、运作原理与安全设计

1. 读取并验证配置文件。
2. 根据当前时间、规则、已记录 ledger 与每个对话剩余名额，计算本次要创建的时段。
3. 通过 `tg_uia.ps1` 以 UI Automation 获取 Telegram Desktop 窗口、对话列表、按钮与菜单项；以鼠标键盘模拟操作。
4. 在目标对话输入消息、打开「排程消息／设置提醒」对话框、设置日期与时间、提交。
5. 每成功创建一条即更新 ledger；全部完成后输出结果。
6. 失败时写入日志与截图，方便检查。

安全与隐私：

- 不读取或保存 Telegram 账号密码，不使用网络 API。
- `config.json`、`state.json`、`logs/`、`ui_prefs.json` 含本机配置与操作记录，`.gitignore` 已排除；上传 GitHub 或分享前请勿提交私人版本。
- 截图可能包含窗口内容，分享前请自行检查。
- 这是桌面自动化工具，会操作前台窗口，请在受控环境使用。

## 十一、测试与验证

```powershell
python -m unittest discover -s tests -v
```

目前测试共 **99 项全部通过**，涵盖：

- 核心配置验证、排程展开、名额规划、ledger 去重
- GUI 辅助手动输入解析
- Telegram 发送菜单项定位（普通对话／已保存的消息）
- 多语言字符串、格式化、语言偏好保存、界面切换后配置保持
- 浅色／深色主题配色、主题偏好保存、切换主题后内容与语言保持、重新打开还原
- ttkbootstrap 的 bootstrap-light／bootstrap-dark 主题应用与即时切换
- 对话名称规范化与中文／空白粘贴、输入后保存与重启保留、字体大小偏好验证与即时生效、无黑窗启动参数、滚动条重绘合并
- 窗口移动后重绘计数增加，且左侧「任务列表」面板的屏幕坐标与主窗口同步位移
- 任务列表列宽按实际较长名称、对话与多时段排程量测，不截断文字并提供水平滚动条
- 清除历史记录（UI 日志、`*.log`、`state.json` 重置）与鼠标移动时自动暂停／停止移动 5 秒后继续
- Qt 6 界面：重新启动后偏好保留、主题／字体／语言即时切换、任务列表编辑、排程编辑器往返、表格栏宽自动适配，以及指向 Qt 入口的无黑窗启动器
- **防火墙与打包**：便携版排除 Qt TUIO 触控插件与 QtNetwork 依赖、`firewall_block.ps1` 只建立针对性的入站阻止规则（不关闭防火墙、不修改全局通知设置）

另外已在 Telegram 群组 `TEST` 实测 GUI 端到端流程：查看排程数 → 预览 → 立即创建一条测试排程 → 核对已排程列表内容与时间 → 删除测试排程 → 再次查看排程数回到 0；并测试自动排程启动／停止与配置文件编辑保存。

## 十二、已知限制与注意事项

- **同一对话最多 100 条待发排程**：Telegram 官方限制；满了需等已有排程发送后再补。
- **重复是展开为多条原生排程**：Telegram Desktop 的重复选项目前为锁定状态，因此本工具只创建单次排程。
- **不支持删除／修改已创建的排程**：请在 Telegram 的「已排程的消息」中手动处理。
- **不直接发送消息**：只创建排程；`run` 会立即排入未来时段。
- **需保持桌面解锁与 Telegram 打开**：自动化使用前台键鼠操作。
- **窗口坐标基准**：日历与对话框以 1500x1000 为基准；其他尺寸为近似调整，建议采用默认值。
- **Telegram UI 语言**：发送菜单以 UI Automation 读取「排程訊息」「設定提醒」及英文 Schedule／Remind 等关键字；若使用其他语言，请在 `tg_ui.py` 的关键字列表扩展。
- **日期与时区**：所有时间按配置文件的 `timezone` 换算；请确认系统与配置时区一致。
- **多任务执行顺序与跳过提示**：多个任务会按对话逐一处理（先检查该对话的排程数，再建立其排程）。没有未来时段（例如一次性时间已过）、已达上限或所有未来时段都已记录的任务，会在运行日志列出原因后跳过；请调整该任务的排程时间或上限后再运行。

## 十三、防火墙与 SmartScreen 提示（FAQ）

- 本程序不使用 Telegram API、HTTP 或任何网络连接，只通过 Windows UI Automation 操作已登录的 Telegram Desktop，因此不需要放行防火墙，也不会开放任何端口。
- 若启动时出现 **Windows Defender 防火墙**提示（「Windows 安全性警报」）：可直接按「取消」，功能不受影响。若要避免再次出现，请在解压后的程序文件夹（便携版）或以管理员身份在源代码目录执行：
  ```powershell
  powershell -NoProfile -ExecutionPolicy Bypass -File .\firewall_block.ps1
  ```
  源代码目录请改用 `.\packaging\firewall_block.ps1`。
  此脚本只为 `TelegramScheduler.exe` 与 `TelegramSchedulerCLI.exe` 添加明确的「入站阻止」规则，不会关闭防火墙，也不会更改全局通知设置。可加 `-WhatIf` 预览；便携版移动文件夹后，用 `-DistDir` 指向新文件夹重新执行；要移除规则时用 `-Remove`。
- 若是 **「Windows 已保护你的电脑」**的 SmartScreen 提示：这不是防火墙，而是未签名／新发布文件的下载信誉警告。可在文件属性勾选「解除锁定」，或使用代码签名发布；不建议关闭 SmartScreen 或 Windows Defender。

---

使用Deepseek Hannes（DeepSeek Harness）制作
