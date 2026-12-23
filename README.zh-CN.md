# telegram-scheduler

> ▶ **开始使用：直接打开 `tg_sched_gui.bat` 即可启动图形界面程序。**（需先安装 Python 3.10+ 与 Pillow，详见下方说明。）

语言：[繁體中文](README.md) | [简体中文](README.zh-CN.md) | [English](README.en.md)

一个运行于 Windows 的 Telegram Desktop 排程消息管理工具：通过图形界面或命令行，为任意群组／频道／对话创建 **Telegram 原生排程消息**，并按照自定义重复规则自动补充排程。

![简体中文界面](screenshots/ui_main_zh_hans.png)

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

### 4. 完整图形界面（Tkinter）

- 工作列表：新增、复制、删除、上移／下移工作。
- 工作设置：名称、对话类型、最多保留条数、对话名称、消息内容、排程规则。
- 全局设置：时区、最小提前量、自动排程间隔、状态文件、日志目录、Telegram 窗口位置与大小。
- 操作按钮：
  - **预览**：预览接下来会创建的排程（对应 CLI `dry-run`）。
  - **立即创建排程**：执行一轮实际创建（对应 CLI `run`）。
  - **开始自动排程／停止自动排程**：后台定时补充排程（对应 CLI `watch`），可按按钮停止。
  - **查看排程数**：只读检查配置中各对话当前已有多少条待发排程。
- 执行日志即时显示，后台任务进行中会锁定编辑字段，避免配置不一致。
- 关闭程序时如果仍有后台任务，会先要求确认。

### 5. 多语言界面

- 支持 **繁體中文／简体中文／English** 三种界面语言。
- 右上角「语言」下拉菜单可即时切换，无需重新启动。
- 语言偏好保存在 `ui_prefs.json`，下次打开时沿用。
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
- Python 3.10 以上（本机以 Python 3.14 测试）
- Pillow：`python -m pip install pillow`
- 执行补充排程时，Windows 桌面需处于解锁状态。

## 四、安装与启动

1. 解压 ZIP（或 clone 项目）到任意文件夹，例如 `C:\telegram-scheduler`。
2. 安装 Pillow：
   ```powershell
   python -m pip install pillow
   ```
3. 如果没有 `config.json`，复制示例：
   ```powershell
   copy config.example.json config.json
   ```
   再改成自己的对话、消息与排程规则。
4. 启动图形界面：
   ```powershell
   python tg_sched_gui.py --config config.json
   ```
   或双击 `tg_sched_gui.bat`。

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
| `tg_sched_gui.py` | 图形界面（Tkinter） |
| `tg_sched_gui.bat` | 启动 GUI 的批处理文件 |
| `tg_sched.bat` | CLI 批处理文件 |
| `tg_i18n.py` | 多语言翻译与语言偏好读写 |
| `tg_schedule_core.py` | 配置验证、排程展开、去重 ledger、规划逻辑 |
| `tg_ui.py` | Telegram Desktop 自动化（找窗口、切对话、数排程、创建排程） |
| `tg_uia.ps1` | UI Automation 桥接程序（PowerShell） |
| `config.example.json` | 配置示例 |
| `config.test.json` | 测试用配置（群组 `TEST`） |
| `messages/` | 消息文本文件示例（UTF-8） |
| `screenshots/` | 三种语言的界面截图 |
| `tests/` | `unittest` 测试（核心、GUI 辅助、菜单定位、多语言） |
| `state.json` | 排程记录（程序自动维护，不建议手动修改） |
| `ui_prefs.json` | GUI 语言偏好（可不存在，默认繁體中文） |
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

目前测试共 **46 项全部通过**，涵盖：

- 核心配置验证、排程展开、名额规划、ledger 去重
- GUI 辅助手动输入解析
- Telegram 发送菜单项定位（普通对话／已保存的消息）
- 多语言字符串、格式化、语言偏好保存、界面切换后配置保持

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

---

使用Deepseek Hannes（DeepSeek Harness）制作
