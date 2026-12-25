# telegram-scheduler

> ▶ **建議開啟方式（原始碼版）**：在 GitHub 按「Code → Download ZIP」下載並解壓，先執行一次 `python -m pip install -r requirements.txt`，之後雙擊 **`tg_sched_gui.bat`** 啟動圖形介面（不顯示 CMD 黑窗；需要 Python 3.10+）。

> 🟦 **免安裝便攜版（可選項）**：解壓 `TelegramScheduler-Portable-v1.0.0.zip` 後執行 `TelegramScheduler.exe`，**不需安裝 Python**。便攜檔是**未簽章**的 PyInstaller 打包，Windows SmartScreen 或防毒（例如 360）可能出現誤報或攔截；請先核對發行版 SHA-256，**不要關閉防毒或直接加入信任**。若被攔截，請改用原始碼版開啟方式。

語言：[繁體中文](README.md) | [简体中文](README.zh-CN.md) | [English](README.en.md)

一個運行於 Windows 的 Telegram Desktop 排程訊息管理工具：透過圖形介面或命令列，替任意群組／頻道／對話建立 **Telegram 原生排程訊息**，並依自訂的重複規則自動補排。

![繁體中文介面](screenshots/ui_main.png)

![繁體中文深色介面](screenshots/ui_main_dark.png)

> 畫面擷取自測試設定（目標群組 `TEST`），不代表任何實際使用中的私人設定。

## 一、專案定位

Telegram Desktop 的「排程訊息」原生功能一次只能建立一則，而且有「每個對話最多 100 則待發排程」的限制。本專案負責：

1. 依照重複規則展開未來的發送時段；
2. 透過 UI Automation 操作已登入的 Telegram Desktop，建立原生排程；
3. 記錄已建立的排程，避免重複；
4. 在名額空出時自動補排下一批時段。

本工具 **不使用 Telegram API、Bot Token 或帳號密碼**，也不直接發送訊息。實際發送時間由 Telegram 伺服器依原生排程執行，因此排程建立完成後，即使關機也能照常發送。

## 二、核心功能

### 1. 任意對話、訊息與重複規則

- **任意對話**：以完整顯示名稱精確搜尋並切換群組、頻道、機器人、私聊或「儲存的訊息」；可指定對話類型。
- **任意訊息**：直接輸入文字（支援 emoji、多行、空白），或從 UTF-8 文字檔讀取（`message_file`）。
- **多種重複規則**：
  - 每日／每週固定時間（可設定多個 `HH:MM`、星期幾、起訖日期）
  - 固定區間重複（每 N 分鐘，可設定每日生效區間與起訖日期）
  - 一次性（可一次列出多個日期時間）
- **多個工作**：同一設定檔可設定多個工作，各自指定對話、訊息、規則與待發上限。

### 2. 自動補排與名額管理

- 計算每個對話目前已有幾則待發排程，僅使用剩餘名額。
- `watch`（或 GUI 的「開始自動排程」）會定時重新規劃並補排，直到上限或沒有可排時段。
- 每個工作可設定 `max_pending`（0–100），同一對話的多個工作共用 Telegram 的 100 則總上限。
- `min_lead_seconds` 可避免建立距離現在太近、來不及處理的時段（預設 120 秒）。

### 3. 避免重複與狀態紀錄

- 使用 `state.json`（ledger）記錄已建立的「工作＋時段＋訊息內容」。
- 相同的排程不會重複建立；若訊息內容變更，會視為新的一則。
- `--force` 可忽略紀錄（可能造成重複，預設不建議使用）。
- `dry-run` 與 GUI「預覽」只做試算，不操作 Telegram、不寫入狀態檔。

### 4. 完整圖形介面（PySide6／Qt 6）

- 介面以 PySide6（Qt 6）原生控制項與 QSS 主題重寫，視窗縮放、移動與捲動由 Qt 原生處理；舊版 Tkinter + ttkbootstrap 介面仍保留為 `tg_sched_gui.py` 備援。
- 工作清單：新增、複製、刪除、上移／下移工作；按住 Ctrl 或 Shift 可多選工作後一次刪除（至少保留一個工作）；表格自動填滿可用寬度，欄寬依實際工作資料與字體大小分配，內容過長時以提示與捲動查看。
- 工作設定：名稱、對話類型、最多保留則數、對話名稱、訊息內容、排程規則。
- 全域設定：時區、最小提前量、自動排程間隔、狀態檔、日誌資料夾、Telegram 視窗位置與大小。
- 操作按鈕：
  - **預覽**：預覽接下來會建立的排程（對應 CLI `dry-run`）。
  - **立即建立排程**：執行一輪實際建立（對應 CLI `run`）。
  - **開始自動排程／停止自動排程**：背景定時補排（對應 CLI `watch`），可按鈕停止。
  - **查看排程數**：唯讀檢查設定中各對話目前已有幾則待發排程。
  - **清除歷史記錄**：確認後清空介面執行日誌、刪除 `logs/` 下的 `*.log` 並重置 `state.json`（已建立的 Telegram 排程不受影響，但工具會忘記紀錄、之後可能重複補排）。
- 執行日誌即時顯示，背景工作進行中會鎖定編輯欄位，避免設定不一致。
- **滑鼠移動時自動暫停**：執行「立即建立排程」或「開始自動排程」時，會先等待滑鼠停止移動 5 秒後才開始；執行中只要偵測到滑鼠移動，會在本則排程完成後立即暫停自動化（狀態列與日誌同步提示），滑鼠停止移動 5 秒後自動繼續。
- 關閉程式時若仍有背景工作，會先要求確認。
- **對話名稱輸入**：支援中文 IME、英文、數字、符號與空白；可用右鍵選單或快捷鍵（`Ctrl+A` 全選、`Ctrl+C/V/X`、`Ctrl+Shift+Insert`）剪下／複製／貼上；貼上內容中的換行會轉為空格，儲存時僅去除首尾空白並保留名稱內部空格。
- **字體大小**：右上角「字體大小」可調 8–12（預設 10、步進 1），按 Enter、失焦或按上下箭頭即時生效；設定與語言／主題一同儲存在 `ui_prefs.json`，重新開啟後沿用。列表框欄寬會隨字體自動調整。
- **流暢視窗拖動**：由 Qt 原生視窗系統處理移動與重繪，不再依賴 Tk 的 after 回呼強制重繪各子控制項，避免按鈕拖影與殘影。
- **無黑窗啟動**：`tg_sched_gui.bat` 會透過 `tg_sched_gui.vbs` 使用 `pythonw` 啟動 Qt 版 `tg_sched_gui_qt.pyw`；也可直接雙擊 `tg_sched_gui.vbs` 或 `pythonw tg_sched_gui_qt.pyw`。子程序（`tg_sched.py`、PowerShell UIA 橋接）同樣以不顯示視窗的方式啟動；未預期錯誤與回溯寫入 `logs/gui_error.log`。

### 5. 多語言介面

- 支援 **繁體中文／简体中文／English** 三種介面語言。
- 右上角「語言」下拉選單可即時切換，不需重新啟動。
- 語言偏好儲存在 `ui_prefs.json`，下次開啟時沿用。
- 右上角可切換「☀ 淺色／☾ 深色」主題（Qt 版以 QSS 統一配色，預設淺色；舊版 Tkinter 版對應 bootstrap-light／bootstrap-dark），主題偏好同樣儲存在 `ui_prefs.json`，重新開啟時沿用。
- 切換語言或主題都不會改變已填寫的設定值、訊息內容與執行日誌。
- 切換介面語言不會改變已填寫的設定值、訊息內容，也不會改變 Telegram Desktop 本身的介面語言。
- 介面字串集中於 `tg_i18n.py`，方便擴充其他語言。

### 6. 命令列工具（CLI）

- `tg_sched.py` 提供 `run`、`dry-run`、`watch`、`status` 子命令。
- 支援 `--config` 指定設定檔，`--force` 忽略 ledger。
- 提供 `tg_sched.bat` 與 `tg_sched_gui.bat` 兩個 Windows 批次檔，可直接雙擊或在工作排程器使用。
- 離開碼：`0` 成功（含無事可做）、`1` GUI 操作失敗、`2` 設定錯誤。

### 7. 紀錄與錯誤截圖

- 日誌與失敗截圖寫入 `log_dir`（預設 `logs/`）。
- 操作失敗（例如找不到對話、排程對話框未開啟、數量不符）時會留下截圖，方便排查。
- `tg_sched.py status` 可查看目前設定與 ledger 中已記錄的未來排程。

## 三、系統需求

- Windows 10 / 11（Win32、Windows PowerShell 5.1、UI Automation）
- 已登入的 Telegram Desktop（需保持執行）
- 便攜版（`TelegramScheduler.exe`）：Windows x64，不需安裝 Python；原始碼版才需要以下 Python 套件
- Python 3.10 以上（本機以 Python 3.14 測試）
- Pillow：`python -m pip install pillow`
- PySide6-Essentials 6.12.1 以上：`python -m pip install PySide6-Essentials`
- tzdata（`zoneinfo` 時區資料）：`python -m pip install tzdata`
- 舊版 Tkinter 介面（選用備援）：ttkbootstrap 2.2.9 以上，`python -m pip install ttkbootstrap`
- 執行補排時，Windows 桌面需處於解鎖狀態。

## 四、安裝與啟動

### 方式 A：原始碼版（建議，需 Python）

1. 解壓縮 ZIP（或 clone 專案）到任意資料夾，例如 `C:\telegram-scheduler`。
2. 一次安裝全部套件：
   ```powershell
   python -m pip install -r requirements.txt
   ```
   （核心為 pillow、PySide6-Essentials、tzdata；ttkbootstrap 只用於舊版 Tk 備援介面。）
3. 若沒有 `config.json`，複製範例：
   ```powershell
   copy config.example.json config.json
   ```
   再改成自己的對話、訊息與排程規則。
4. 啟動圖形介面：
   ```powershell
   python tg_sched_gui_qt.py --config config.json
   ```
   **建議直接雙擊 `tg_sched_gui.bat`**（不顯示 CMD 黑窗）；也可直接執行 `tg_sched_gui.vbs` 或 `pythonw tg_sched_gui_qt.pyw --config config.json`。舊版 Tkinter 介面仍可用 `python tg_sched_gui.py --config config.json`（需安裝 ttkbootstrap）。

### 方式 B：便攜版（免安裝 Python；未簽章，可能被防毒誤報）

1. 下載 GitHub Release 的 `TelegramScheduler-Portable-v1.0.0.zip`，核對 SHA-256 後解壓到任意可寫資料夾（不要只複製單一 exe，`_internal` 與 `cli/` 必須一起保留）。
2. 雙擊 `TelegramScheduler.exe`；不會出現 CMD 黑窗。首次啟動若沒有 `config.json`，程式會自動由 `config.example.json` 建立，並複製範例 `messages/`；接著在介面把「對話名稱」改成你的 Telegram 顯示名稱並「儲存設定」。
3. 若 Windows SmartScreen 或防毒（例如 360）顯示攔截或誤報：**不要關閉防毒或直接添加信任**；先比對檔案雜湊與發行版的 SHA-256，確認來源後才自行決定；若無法確認，請改用「方式 A：原始碼版」的 `tg_sched_gui.bat`。
4. `state.json`、`ui_prefs.json`、`logs/` 與失敗截圖都會寫在 exe 同層資料夾；升級便攜版時可保留它們。命令列版在 `cli\TelegramSchedulerCLI.exe`。

## 五、快速開始（GUI）

1. 開啟 `tg_sched_gui.bat`（可加 `--config config.test.json` 測試）。
2. 在左側「工作清單」按「新增」，編輯：
   - 名稱、對話類型（不限／群組／頻道／機器人／私聊／使用者）、最多保留則數
   - 對話名稱（需與 Telegram 顯示名稱完全一致）
   - 訊息內容：直接輸入，或勾選「讀取文字檔 (message_file)」
   - 排程時間：每日／每週固定時間、固定區間重複或一次性
3. 按「儲存配置」。
4. 先按「預覽」確認要建立的時段（不操作 Telegram）。
5. 按「立即建立排程」執行一輪；確認對話框後請勿操作滑鼠鍵盤，等待完成。
6. 需要持續補排時按「開始自動排程」，可隨時按「停止自動排程」。
7. 按「查看排程數」可唯讀查看目前待發數量。

> 第一次可使用 `config.test.json`：目標為群組 `TEST`、每天 12:00、最多 2 則，訊息標示可刪除。確認流程正常後再換成正式設定。

## 六、排程規則與展開方式

- **固定時段**：
  ```json
  { "times": ["00:00", "12:00"], "weekdays": ["mon", "tue"], "start_date": "2027-01-01", "end_date": "2027-03-31" }
  ```
  `times` 為 24 小時制 `HH:MM`；`weekdays` 可用 `mon..sun` 或完整星期名稱，省略表示每天；`start_date`、`end_date` 可省略（包含當日）。
- **固定區間**：
  ```json
  { "interval": { "every_minutes": 30, "active_start": "08:00", "active_end": "22:00" }, "start_date": "2027-01-01" }
  ```
  從 `active_start` 起每 N 分鐘一次，不含 `active_end`；`every_minutes` 範圍 1–1440。
- **一次性**：
  ```json
  { "once": ["2027-01-01 09:00", "2027-01-02 09:00"] }
  ```
  也支援單一時間 `at`，格式 `YYYY-MM-DD HH:MM` 或 ISO 8601。

排程會依設定的時區展開成未來時段，再由 Telegram Desktop 建立成多則原生排程。

## 七、設定檔參考

### 最外層欄位

| 欄位 | 說明 |
| --- | --- |
| `timezone` | IANA 時區名稱，例如 `Asia/Hong_Kong`；不填使用系統時區 |
| `window` | `x`、`y`、`width`、`height`（至少 1200x800，建議 1500x1000）、`restore`（結束時還原視窗位置） |
| `min_lead_seconds` | 距現在小於此秒數的時段不建立（預設 120） |
| `watch_interval_seconds` | `watch` 每輪間隔秒數（預設 300） |
| `state_file` | 排程紀錄 JSON 路徑（預設 `state.json`，相對設定檔所在資料夾） |
| `log_dir` | 日誌與失敗截圖資料夾（預設 `logs`） |
| `jobs` | 非空的工作清單 |

### 工作（job）欄位

| 欄位 | 說明 |
| --- | --- |
| `name` | 工作名稱（顯示於紀錄與日誌；未填自動 `job-1`…） |
| `chat` | 對話完整名稱（精確比對；請避免在公開文件貼出私人名稱） |
| `chat_type` | `any`、`群組`、`頻道`、`機器人`、`私聊`、`使用者` |
| `message` 或 `message_file` | 二選一：直接寫訊息，或指定檔案路徑。訊息不可空白、最多 4096 UTF-16 單位；檔案以 UTF-8 讀取並去除結尾換行；中間換行與 emoji 原樣保留 |
| `schedule` | 排程規則（固定時段／區間／一次性） |
| `max_pending` | 此工作在該對話最多同時保留幾則待發排程（0–100，預設 100；同對話多個工作共用總上限 100） |

完整範例見 `config.example.json`。

## 八、命令列參考

```powershell
python tg_sched.py dry-run --config config.json   # 只預覽
python tg_sched.py run --config config.json       # 執行一輪補排
python tg_sched.py watch --config config.json     # 持續定時補排（Ctrl+C 停止）
python tg_sched.py status --config config.json    # 顯示設定與 ledger 中未來排程
```

- `--force` 可忽略 ledger 已記錄項目（可能造成重複排程）。
- 也可用 `tg_sched.bat run` 等批次檔執行。

### 開機或背景自動補排

可以在 Windows「工作排程器」建立工作：執行程式選 `tg_sched.bat`、引數填 `run`、設定重複週期（例如每 5 分鐘），並勾選「只在使用者登入時執行」。同樣可用 GUI 的「開始自動排程」保持程式開啟。

> 注意：`tg_sched.py watch` 會在前景操作 Telegram Desktop，執行期間請不要使用鍵盤滑鼠；若桌面鎖定或螢幕保護程式啟動，自動化會失敗。

## 九、專案結構

| 檔案／資料夾 | 用途 |
| --- | --- |
| `tg_sched.py` | CLI 進入點 |
| `tg_sched_gui_qt.py` | 圖形介面（PySide6／Qt 6 + QSS） |
| `tg_sched_gui_qt.pyw` | 無主控台視窗的 Qt GUI 入口（預設啟動目標） |
| `tg_sched_gui.py` | 舊版圖形介面（Tkinter + ttkbootstrap，備援） |
| `tg_sched_gui.pyw` | 舊版 Tk GUI 的無主控台入口 |
| `tg_sched_gui.bat` | 啟動 GUI 的批次檔（改用隱藏視窗的 VBS／pythonw 啟動 Qt 版） |
| `tg_sched_gui.vbs` | VBScript 隱藏視窗啟動器（不顯示 CMD 黑窗） |
| `tg_sched.bat` | CLI 批次檔 |
| `tg_i18n.py` | 多語言翻譯與語言偏好讀寫 |
| `tg_theme.py` | 淺色／深色主題偏好讀寫（QSS／舊版 ttkbootstrap 對應） |
| `tg_paths.py` | 原始碼版與 PyInstaller 凍結版的資料／資源路徑整合 |
| `packaging/build_portable.ps1` | 重新建置免安裝便攜 ZIP 的 PyInstaller 建置腳本 |
| `requirements.txt` | Python 套件需求（Pillow、ttkbootstrap、PySide6-Essentials、tzdata） |
| `tg_schedule_core.py` | 設定驗證、排程展開、去重 ledger、規劃邏輯 |
| `tg_ui.py` | Telegram Desktop 自動化（找視窗、切對話、數排程、建立排程） |
| `tg_uia.ps1` | UI Automation 橋接程式（PowerShell） |
| `config.example.json` | 設定範例 |
| `config.test.json` | 測試用設定（群組 `TEST`） |
| `messages/` | 訊息文字檔範例（UTF-8） |
| `screenshots/` | 三種語言、淺色與深色介面截圖 |
| `tests/` | `unittest` 測試（核心、Tk/Qt GUI、選單定位、多語言、主題、輸入／字體／無黑窗／版面） |
| `state.json` | 排程紀錄（程式自動維護，不建議手動修改） |
| `ui_prefs.json` | GUI 語言與主題偏好（可不存在，預設繁體中文、淺色） |
| `logs/` | 日誌與失敗截圖 |

## 十、運作原理與安全設計

1. 讀取並驗證設定檔。
2. 根據目前時間、規則、已記錄 ledger 與每個對話剩餘名額，計算本次要建立的時段。
3. 透過 `tg_uia.ps1` 以 UI Automation 取得 Telegram Desktop 視窗、對話清單、按鈕與選單項目；以滑鼠鍵盤模擬操作。
4. 在目標對話輸入訊息、開啟「排程訊息／設定提醒」對話框、設定日期與時間、送出。
5. 每成功建立一則即更新 ledger；全部完成後輸出結果。
6. 失敗時寫入日誌與截圖，方便檢查。

安全與隱私：

- 不讀取或儲存 Telegram 帳號密碼，不使用網路 API。
- `config.json`、`state.json`、`logs/`、`ui_prefs.json` 含本機設定與操作紀錄，`.gitignore` 已排除；上傳 GitHub 或分享前請勿提交私人版本。
- 截圖可能包含視窗內容，分享前請自行檢查。
- 這是桌面自動化工具，會操作前景視窗，請在受控環境使用。

## 十一、測試與驗證

```powershell
python -m unittest discover -s tests -v
```

目前測試共 **99 項全部通過**，涵蓋：

- 核心設定驗證、排程展開、名額規劃、ledger 去重
- GUI 輔助手動輸入解析
- Telegram 送出選單項目定位（一般對話／儲存的訊息）
- 多語言字串、格式化、語言偏好儲存、介面切換後設定保持
- 淺色／深色主題配色、主題偏好保存、切換主題後內容與語言保持、重新開啟還原
- ttkbootstrap 的 bootstrap-light／bootstrap-dark 主題套用與即時切換
- 對話名稱正規化與中文／空白貼上、輸入後儲存與重啟保留、字體大小偏好驗證與即時生效、無黑窗啟動參數、捲軸重繪合併
- 視窗移動後重繪計數增加，且左側「工作清單」面板的螢幕座標與主視窗同步位移
- 工作清單欄寬依實際較長名稱、對話與多時段排程量測，不截斷文字並提供水平捲軸
- 清除歷史記錄（UI 日誌、`*.log`、`state.json` 重置）與滑鼠移動時自動暫停／停止移動 5 秒後續行
- **PySide6／Qt GUI**：離屏啟動、三語／深淺色／字體大小即時切換與偏好持久化、群組名稱與訊息編輯儲存後重載、三種排程規則轉換、工作清單新增／複製／刪除／移動、表格欄寬填滿視窗、Qt 啟動器與相依套件檢查
- **防火牆與打包**：可攜版排除 Qt TUIO 觸控插件與 QtNetwork 依賴、`firewall_block.ps1` 只建立針對性的入站封鎖規則（不關閉防火牆、不改全域通知設定）

另外已在 Telegram 群組 `TEST` 以共用核心後端實測端到端流程：查看排程數 → 預覽 → 立即建立一則測試排程 → 核對已排程清單內容與時間 → 刪除測試排程 → 再次查看排程數回到 0；並測試自動排程啟動／停止與設定檔編輯儲存。PySide6 新版 GUI 以離屏單元測試覆蓋上述編輯、儲存、偏好與版面行為。

## 十二、已知限制與注意事項

- **同一對話最多 100 則待發排程**：Telegram 官方限制；滿了需等既有排程發送後再補。
- **重複是展開成多則原生排程**：Telegram Desktop 的重複選項目前為鎖定狀態，因此本工具只建立單次排程。
- **不支援刪除／修改已建立的排程**：請在 Telegram 的「已排程的訊息」中手動處理。
- **不直接發送訊息**：只建立排程；`run` 會立即排入未來時段。
- **需保持桌面解鎖與 Telegram 開啟**：自動化使用前景鍵鼠操作。
- **視窗座標基準**：日曆與對話框以 1500x1000 為基準；其他尺寸為近似調整，建議採預設值。
- **Telegram UI 語言**：送出選單以 UI Automation 讀取「排程訊息」「設定提醒」及英文 Schedule／Remind 等關鍵字；若使用其他語言，請在 `tg_ui.py` 的關鍵字清單擴充。
- **日期與時區**：所有時間以設定檔的 `timezone` 換算；請確認系統與設定時區一致。
- **多工作執行順序與跳過提示**：多個工作會依對話逐一處理（先檢查該對話排程數，再建立其排程）。沒有未來時段（例如一次性時間已過）、已達上限或所有未來時段都已記錄的工作，會在執行日誌列出原因後跳過；請調整該工作的排程時間或上限後再執行。

## 十三、防火牆與 SmartScreen 提示（FAQ）

- 本程式不使用 Telegram API、HTTP 或任何網路連線，只以 Windows UI Automation 操作已登入的 Telegram Desktop，因此不需要放行防火牆，也不會開啟任何連接埠。
- 若啟動時出現 **Windows Defender 防火牆**提示（「Windows 安全性警訊」）：可直接按「取消」，功能不受影響。若要避免再次出現，請在解壓縮後的程式資料夾（便攜版）或以系統管理員身分在原始碼目錄執行：
  ```powershell
  powershell -NoProfile -ExecutionPolicy Bypass -File .\firewall_block.ps1
  ```
  原始碼目錄請改用 `.\packaging\firewall_block.ps1`。
  此腳本只為 `TelegramScheduler.exe` 與 `TelegramSchedulerCLI.exe` 新增明確的「入站封鎖」規則，不會關閉防火牆，也不會更改全域通知設定。可加 `-WhatIf` 預覽；便攜版搬移資料夾後，用 `-DistDir` 指向新資料夾重新執行；要移除規則時用 `-Remove`。
- 若是 **「Windows 已保護您的電腦」**的 SmartScreen 提示：這不是防火牆，而是未簽章／新發佈檔案的下載信譽警告。可在檔案內容勾選「解除封鎖」，或使用程式碼簽章發佈；不建議關閉 SmartScreen 或 Windows Defender。

---

使用Deepseek Hannes（DeepSeek Harness）製作
