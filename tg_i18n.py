"""Interface strings and locale helpers for the Telegram scheduler GUI.

The GUI works internally with stable schedule/chat-type codes.  This module
only maps those codes and the user-facing Traditional Chinese source strings to
Simplified Chinese and English.  Unknown strings fall back to the Traditional
Chinese source so new labels never crash the interface.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any


DEFAULT_LANGUAGE = "zh-Hant"

LANGUAGES = [
    ("zh-Hant", "繁體中文"),
    ("zh-Hans", "简体中文"),
    ("en", "English"),
]
LANG_DISPLAY = {code: name for code, name in LANGUAGES}
LANG_BY_DISPLAY = {name: code for code, name in LANGUAGES}

WEEKDAY_LABELS = {
    "zh-Hant": {"mon": "一", "tue": "二", "wed": "三", "thu": "四", "fri": "五", "sat": "六", "sun": "日"},
    "zh-Hans": {"mon": "一", "tue": "二", "wed": "三", "thu": "四", "fri": "五", "sat": "六", "sun": "日"},
    "en": {"mon": "Mon", "tue": "Tue", "wed": "Wed", "thu": "Thu", "fri": "Fri", "sat": "Sat", "sun": "Sun"},
}
WEEKDAY_ORDER = ["一", "二", "三", "四", "五", "六", "日"]

CHAT_TYPE_LABELS = {
    "zh-Hant": {
        "any": "不限（自動判斷）", "group": "群組", "channel": "頻道",
        "bot": "機器人", "private": "私聊", "user": "使用者",
    },
    "zh-Hans": {
        "any": "不限（自动判断）", "group": "群组", "channel": "频道",
        "bot": "机器人", "private": "私聊", "user": "用户",
    },
    "en": {
        "any": "Any (auto-detect)", "group": "Group", "channel": "Channel",
        "bot": "Bot", "private": "Private chat", "user": "User",
    },
}

SCHEDULE_KIND_LABELS = {
    "zh-Hant": {"times": "每日／每週固定時間", "interval": "固定區間重複", "once": "一次性"},
    "zh-Hans": {"times": "每日／每周固定时间", "interval": "固定间隔重复", "once": "一次性"},
    "en": {"times": "Daily / weekly fixed times", "interval": "Fixed interval", "once": "One-time"},
}

# Internal chat_type values are kept unchanged; the mapping below is what the
# existing config file stores and must not follow the UI language.
CHAT_TYPE_DISPLAY = [
    ("any", "不限（自動判斷）"),
    ("群組", "群組"),
    ("頻道", "頻道"),
    ("機器人", "機器人"),
    ("私聊", "私聊"),
    ("使用者", "使用者"),
]

_T: dict[str, tuple[str, str]] = {
    # Window and header
    "Telegram 排程訊息管理": ("Telegram 排程消息管理", "Telegram Scheduled Messages"),
    "編輯設定 → 預覽 → 立即建立排程／開始自動排程；實際發送由 Telegram 伺服器依原生排程執行": (
        "编辑配置 → 预览 → 立即创建排程／开始自动排程；实际发送由 Telegram 服务器按原生排程执行",
        "Edit settings → Preview → Create schedules / Start auto-schedule; Telegram servers send via native schedules",
    ),
    "語言": ("语言", "Language"),
    "設定檔": ("配置文件", "Config file"),
    "瀏覽…": ("浏览…", "Browse…"),
    "載入": ("加载", "Load"),
    "儲存設定": ("保存配置", "Save config"),
    "預覽": ("预览", "Preview"),
    "建立排程": ("创建排程", "Create schedules"),
    "自動排程": ("自动排程", "Auto-schedule"),
    "查看排程數": ("查看排程数", "Check count"),
    "立即建立排程": ("立即创建排程", "Create schedules now"),
    "開始自動排程": ("开始自动排程", "Start auto-schedule"),
    "停止自動排程": ("停止自动排程", "Stop auto-schedule"),
    "背景執行中…": ("后台运行中…", "Working…"),
    "就緒": ("就绪", "Ready"),
    "工作清單": ("任务列表", "Jobs"),
    "名稱": ("名称", "Name"),
    "對話": ("对话", "Chat"),
    "類型": ("类型", "Type"),
    "排程規則": ("排程规则", "Schedule"),
    "上限": ("上限", "Limit"),
    "新增": ("添加", "Add"),
    "複製": ("复制", "Duplicate"),
    "刪除": ("删除", "Delete"),
    "工作設定": ("任务设置", "Job settings"),
    "全域設定": ("全局设置", "Global settings"),
    "執行日誌": ("运行日志", "Log"),
    # Job editor
    "對話類型": ("对话类型", "Chat type"),
    "最多保留": ("最多保留", "Max pending"),
    "（需與 Telegram 顯示名稱完全一致）": (
        "（需与 Telegram 显示名称完全一致）",
        "(Must match the Telegram display name exactly)",
    ),
    "訊息內容": ("消息内容", "Message"),
    "直接輸入": ("直接输入", "Enter text"),
    "讀取文字檔（message_file）": ("读取文本文件（message_file）", "Load text file (message_file)"),
    "排程時間": ("排程时间", "Schedule"),
    "規則類型": ("规则类型", "Rule type"),
    "時間（HH:MM）": ("时间（HH:MM）", "Time (HH:MM)"),
    "多個時間以逗號分隔，例如 00:00, 12:00": (
        "多个时间以逗号分隔，例如 00:00, 12:00",
        "Separate multiple times with commas, e.g. 00:00, 12:00",
    ),
    "限制星期": ("限制星期", "Limit weekdays"),
    "開始日期（選填）": ("开始日期（选填）", "Start date (optional)"),
    "結束日期（選填）": ("结束日期（选填）", "End date (optional)"),
    "每": ("每", "Every"),
    "分鐘；每日": ("分钟；每日", "min; daily"),
    "至": ("至", "to"),
    "HH:MM，結束可填 24:00": ("HH:MM，结束可填 24:00", "HH:MM, end may be 24:00"),
    "日期時間": ("日期时间", "Date & time"),
    "格式 YYYY-MM-DD HH:MM（本地時間）；多筆請用分號分隔": (
        "格式 YYYY-MM-DD HH:MM（本地时间）；多笔请用分号分隔",
        "Format YYYY-MM-DD HH:MM (local time); separate multiple entries with semicolons",
    ),
    "套用此工作": ("应用此任务", "Apply job"),
    "重新載入此工作": ("重新加载此任务", "Reload job"),
    "執行或儲存設定時會自動套用目前編輯內容": (
        "执行或保存配置时会自动应用当前编辑内容",
        "Current edits are applied automatically when running or saving",
    ),
    # Global settings
    "一般設定": ("常规设置", "General"),
    "時區（IANA 名稱）": ("时区（IANA 名称）", "Timezone (IANA name)"),
    "例如 120；太接近現在的時間會被略過": (
        "例如 120；太接近现在的时间会被跳过",
        "e.g. 120; times too close to now are skipped",
    ),
    "最小提前量（秒）": ("最小提前量（秒）", "Minimum lead time (sec)"),
    "自動排程間隔（秒）": ("自动排程间隔（秒）", "Auto-schedule interval (sec)"),
    "每隔幾秒重新檢查並補上排程": (
        "每隔几秒重新检查并补上排程",
        "Seconds between rechecks and refills",
    ),
    "狀態檔（state.json）": ("状态文件（state.json）", "State file (state.json)"),
    "相對於設定檔資料夾": ("相对于配置文件文件夹", "Relative to the config folder"),
    "日誌資料夾": ("日志文件夹", "Log folder"),
    "失敗截圖與 tg_sched.log 所在位置": (
        "失败截图与 tg_sched.log 所在位置",
        "Folder for failure screenshots and tg_sched.log",
    ),
    "Telegram 視窗": ("Telegram 窗口", "Telegram window"),
    "寬度": ("宽度", "Width"),
    "高度": ("高度", "Height"),
    "操作後還原 Telegram 視窗位置與大小": (
        "操作后还原 Telegram 窗口位置与大小",
        "Restore Telegram window position and size after each run",
    ),
    "視窗至少 1200x800，建議 1500x1000；建立排程或自動排程期間請勿移動 Telegram 視窗。": (
        "窗口至少 1200x800，建议 1500x1000；创建排程或自动排程期间请勿移动 Telegram 窗口。",
        "Window at least 1200x800; 1500x1000 recommended. Do not move Telegram while creating schedules.",
    ),
    "說明": ("说明", "About"),
    (
        "• Telegram 原生排程是一次性的，重複規則由本工具展開並建立多筆原生排程。\n"
        "• 每個對話最多 100 則待發排程；「自動排程」會定時補滿空出的名額。\n"
        "• 「立即建立排程」與「自動排程」會實際操作已登入的 Telegram Desktop，期間請保持桌面解鎖。\n"
        "• 「查看排程數」只讀取設定中對話的已排程數量，不會建立或刪除訊息。"
    ): (
        "• Telegram 原生排程是一次性的，重复规则由本工具展开并创建多笔原生排程。\n"
        "• 每个对话最多 100 条待发排程；“自动排程”会定时补满空出的名额。\n"
        "• “立即创建排程”与“自动排程”会实际操作已登录的 Telegram Desktop，期间请保持桌面解锁。\n"
        "• “查看排程数”只读取设置中对话的已排程数量，不会创建或删除消息。",
        "• Telegram native schedules are one-time only; recurring rules expand into multiple native schedules.\n"
        "• Each chat allows up to 100 pending schedules; Auto-schedule refills freed slots periodically.\n"
        "• Create schedules and Auto-schedule operate your logged-in Telegram Desktop; keep the desktop unlocked while they run.\n"
        "• Check count only reads the pending schedule count for configured chats; it never creates or deletes messages.",
    ),
    # Dialog titles and file dialogs
    "選擇設定檔": ("选择配置文件", "Select config file"),
    "JSON 設定檔": ("JSON 配置文件", "JSON config"),
    "所有檔案": ("所有文件", "All files"),
    "選擇訊息文字檔": ("选择消息文本文件", "Select message text file"),
    "文字檔": ("文本文件", "Text files"),
    # Messages and statuses
    "載入設定失敗：{exc}": ("加载配置失败：{exc}", "Failed to load config: {exc}"),
    "載入設定失敗": ("加载配置失败", "Failed to load config"),
    "尚未載入設定": ("尚未加载配置", "Config not loaded"),
    "請輸入設定檔路徑。": ("请输入配置文件路径。", "Enter a config file path."),
    "已載入設定檔：{path}（{n} 個工作）": (
        "已加载配置文件：{path}（{n} 个任务）",
        "Loaded config: {path} ({n} job(s))",
    ),
    "就緒｜設定檔：{name}｜工作 {n} 筆": (
        "就绪｜配置文件：{name}｜任务 {n} 个",
        "Ready | Config: {name} | {n} job(s)",
    ),
    "「{name}」必須是整數": ("“{name}”必须是整数", "“{name}” must be an integer"),
    "「{name}」必須在 {minimum} 到 {maximum} 之間": (
        "“{name}”必须在 {minimum} 到 {maximum} 之间",
        "“{name}” must be between {minimum} and {maximum}",
    ),
    "「狀態檔」不能是空的": ("“状态文件”不能为空", "“State file” cannot be empty"),
    "「日誌資料夾」不能是空的": ("“日志文件夹”不能为空", "“Log folder” cannot be empty"),
    "視窗 X": ("窗口 X", "Window X"),
    "視窗 Y": ("窗口 Y", "Window Y"),
    "視窗寬度": ("窗口宽度", "Window width"),
    "視窗高度": ("窗口高度", "Window height"),
    "設定錯誤：{exc}": ("配置错误：{exc}", "Config error: {exc}"),
    "設定錯誤": ("配置错误", "Config error"),
    "儲存設定失敗：{exc}": ("保存配置失败：{exc}", "Failed to save config: {exc}"),
    "儲存設定失敗": ("保存配置失败", "Failed to save config"),
    "設定已儲存：{path}": ("配置已保存：{path}", "Config saved: {path}"),
    "設定已儲存｜{name}": ("配置已保存｜{name}", "Config saved | {name}"),
    "已儲存": ("已保存", "Saved"),
    "設定已儲存到：\n{path}": ("配置已保存到：\n{path}", "Config saved to:\n{path}"),
    "（未設定）": ("（未设置）", "(not set)"),
    "{name} 複製": ("{name} 副本", "{name} copy"),
    "正在編輯：{name}": ("正在编辑：{name}", "Editing: {name}"),
    "(未命名)": ("(未命名)", "(unnamed)"),
    "已新增工作，請填寫內容後儲存": ("已添加任务，请填写内容后保存", "Job added; fill in the details and save"),
    "已複製工作": ("已复制任务", "Job duplicated"),
    "刪除工作": ("删除任务", "Delete job"),
    "至少需要保留一個工作。": ("至少需要保留一个任务。", "At least one job is required."),
    "確定要刪除工作「{name}」？": ("确定要删除任务“{name}”？", "Delete job “{name}”?"),
    "已刪除工作（尚未儲存）": ("已删除任务（尚未保存）", "Job deleted (not saved)"),
    "工作已移到第 {index} 位": ("任务已移到第 {index} 位", "Job moved to position {index}"),
    "[無法讀取檔案：{exc}]": ("[无法读取文件：{exc}]", "[Cannot read file: {exc}]"),
    "檔案預覽": ("文件预览", "File preview"),
    "{units} / 4096（{mode}）": ("{units} / 4096（{mode}）", "{units} / 4096 ({mode})"),
    "請填寫「對話名稱」": ("请填写“对话名称”", "Enter the chat name"),
    "已選擇「讀取文字檔」，請填寫或選擇訊息檔案": (
        "已选择“读取文本文件”，请填写或选择消息文件",
        "Text-file mode is selected; enter or choose a message file",
    ),
    "訊息內容不能是空的": ("消息内容不能为空", "Message cannot be empty"),
    "已套用目前工作（記憶體中；尚未儲存）": (
        "已应用当前任务（内存中；尚未保存）",
        "Current job applied (in memory; not saved)",
    ),
    "已套用工作（尚未儲存）": ("已应用任务（尚未保存）", "Job applied (not saved)"),
    "已重新載入此工作": ("已重新加载此任务", "Job reloaded"),
    # Helper/validation messages
    "請至少輸入一個時間（HH:MM）": ("请至少输入一个时间（HH:MM）", "Enter at least one time (HH:MM)"),
    "已勾選「限制星期」，請至少選取一個星期": (
        "已勾选“限制星期”，请至少选择一个星期",
        "Weekday restriction is enabled; select at least one weekday",
    ),
    "「每 N 分鐘」必須是整數": ("“每 N 分钟”必须是整数", "“Every N minutes” must be an integer"),
    "請輸入每日區間的開始與結束時間（HH:MM）": (
        "请输入每日区间的开始与结束时间（HH:MM）",
        "Enter the daily active start and end times (HH:MM)",
    ),
    "請輸入日期時間（YYYY-MM-DD HH:MM）": (
        "请输入日期时间（YYYY-MM-DD HH:MM）",
        "Enter a date and time (YYYY-MM-DD HH:MM)",
    ),
    "未知的排程類型：{kind}": ("未知的排程类型：{kind}", "Unknown schedule type: {kind}"),
    "（無效規則）": ("（无效规则）", "(invalid rule)"),
    # Dynamic schedule descriptions
    "一次：{times}": ("一次：{times}", "Once: {times}"),
    "每 {every} 分鐘（{start}–{end}）": (
        "每 {every} 分钟（{start}–{end}）",
        "Every {every} min ({start}–{end})",
    ),
    "每日 {times}": ("每日 {times}", "Daily {times}"),
    " 星期 {days}": (" 星期 {days}", " on {days}"),
    # Action/log/status messages
    "正在{action}…": ("正在进行{action}…", "{action}…"),
    "開始：{action}": ("开始：{action}", "Start: {action}"),
    "完成：{action}": ("完成：{action}", "Done: {action}"),
    "完成（{action}）": ("完成（{action}）", "Done ({action})"),
    "失敗：{action}（代碼 {rc}）": ("失败：{action}（代码 {rc}）", "Failed: {action} (code {rc})"),
    "失敗（{action}，代碼 {rc}）": ("失败（{action}，代码 {rc}）", "Failed ({action}, code {rc})"),
    "確認立即建立排程": ("确认立即创建排程", "Confirm create schedules"),
    "這會實際操作 Telegram Desktop 建立原生排程訊息（每個對話最多 100 則）。\n\n確定要繼續嗎？": (
        "这会实际操作 Telegram Desktop 创建原生排程消息（每个对话最多 100 条）。\n\n确定要继续吗？",
        "This will operate Telegram Desktop to create native scheduled messages (max 100 per chat).\n\nContinue?",
    ),
    "自動排程進行中（按「停止自動排程」結束）": (
        "自动排程进行中（按“停止自动排程”结束）",
        "Auto-schedule running (click “Stop auto-schedule” to end)",
    ),
    "開始自動排程：每隔設定的秒數會檢查並補上排程，按「停止自動排程」結束（目前這一輪會先完成）": (
        "开始自动排程：每隔设置的秒数会检查并补上排程，按“停止自动排程”结束（当前这一轮会先完成）",
        "Auto-schedule started: rechecks and refills every configured interval. Click “Stop auto-schedule” to end (current round finishes first).",
    ),
    "已要求停止自動排程；等待目前動作完成…": (
        "已要求停止自动排程；等待当前操作完成…",
        "Stop requested; waiting for current action to finish…",
    ),
    "正在停止自動排程…": ("正在停止自动排程…", "Stopping auto-schedule…"),
    "[GUI] 下一次自動排程將在 {interval} 秒後進行": (
        "[GUI] 下一次自动排程将在 {interval} 秒后进行",
        "[GUI] Next auto-schedule check in {interval} seconds",
    ),
    "[WARN] 重新讀取設定失敗，使用 300 秒：{exc}": (
        "[WARN] 重新读取配置失败，使用 300 秒：{exc}",
        "[WARN] Failed to reload config; using 300 seconds: {exc}",
    ),
    "[GUI ERROR] 執行子程序失敗：{exc}": (
        "[GUI ERROR] 执行子进程失败：{exc}",
        "[GUI ERROR] Failed to run subprocess: {exc}",
    ),
    "連接 Telegram Desktop（查看排程數，只讀取，不會建立排程）…": (
        "连接 Telegram Desktop（查看排程数，只读，不会创建排程）…",
        "Connecting to Telegram Desktop (read-only check, no schedules created)…",
    ),
    "已連接視窗：{title}": ("已连接窗口：{title}", "Connected to window: {title}"),
    "對話「{chat}」（{ctype}）目前已有 {count} 則排程": (
        "对话“{chat}”（{ctype}）目前已有 {count} 条排程",
        "Chat “{chat}” ({ctype}) has {count} pending schedule(s)",
    ),
    "檢查失敗：{exc}": ("检查失败：{exc}", "Check failed: {exc}"),
    "關閉程式": ("关闭程序", "Close"),
    "背景工作仍在執行。關閉可能中斷正在進行的 Telegram 操作（例如排程對話框）。\n\n確定要關閉嗎？": (
        "后台任务仍在运行。关闭可能中断正在进行的 Telegram 操作（例如排程对话框）。\n\n确定要关闭吗？",
        "Background work is still running. Closing may interrupt the current Telegram operation (e.g. the schedule dialog).\n\nClose anyway?",
    ),
    "設定檔沒有可顯示的工作；請選擇其他設定檔或新增工作後儲存。": (
        "配置文件没有可显示的任务；请选择其他配置文件或添加任务后保存。",
        "No jobs to show in this config; choose another config or add and save a job.",
    ),
    "Telegram 排程訊息管理 UI": (
        "Telegram 排程消息管理 UI",
        "Telegram Scheduled Messages UI",
    ),
    "設定檔路徑（預設：config.json）": (
        "配置文件路径（默认：config.json）",
        "Config file path (default: config.json)",
    ),
    "[GUI ERROR] {error}": ("[GUI ERROR] {error}", "[GUI ERROR] {error}"),
    "[GUI ERROR] 執行子程序失敗：{error}": (
        "[GUI ERROR] 执行子进程失败：{error}",
        "[GUI ERROR] Failed to run subprocess: {error}",
    ),
    "[WARN] 重新讀取設定失敗，使用 300 秒：{error}": (
        "[WARN] 重新读取配置失败，使用 300 秒：{error}",
        "[WARN] Failed to reload config; using 300 seconds: {error}",
    ),
    "[無法讀取檔案：{error}]": (
        "[无法读取文件：{error}]",
        "[Unable to read file: {error}]",
    ),
    "儲存設定失敗：{error}": (
        "保存配置失败：{error}",
        "Failed to save config: {error}",
    ),
    "失敗（{action}，代碼 {code}）": (
        "失败（{action}，代码 {code}）",
        "Failed ({action}, code {code})",
    ),
    "失敗：{action}（代碼 {code}）": (
        "失败：{action}（代码 {code}）",
        "Failed: {action} (code {code})",
    ),
    "對話「{chat}」（{type}）目前已有 {count} 則排程": (
        "对话“{chat}”（{type}）目前已有 {count} 条排程",
        "Chat “{chat}” ({type}) has {count} pending schedule(s)",
    ),
    "工作已移到第 {pos} 位": (
        "工作已移到第 {pos} 位",
        "Job moved to position {pos}",
    ),
    "已載入設定檔：{path}（{count} 個工作）": (
        "已加载配置文件：{path}（{count} 个工作）",
        "Loaded config: {path} ({count} job(s))",
    ),
    "檢查失敗：{error}": (
        "检查失败：{error}",
        "Check failed: {error}",
    ),
    "設定錯誤：{error}": (
        "配置错误：{error}",
        "Configuration error: {error}",
    ),
    "載入設定失敗：{error}": (
        "加载配置失败：{error}",
        "Failed to load config: {error}",
    ),
    "（無效規則）": ("（无效规则）", "(invalid schedule)"),
    "未知的排程類型：{kind}": (
        "未知的排程类型：{kind}",
        "Unknown schedule kind: {kind}",
    ),
    # Weekdays (display labels)
    "一": ("一", "Mon"),
    "二": ("二", "Tue"),
    "三": ("三", "Wed"),
    "四": ("四", "Thu"),
    "五": ("五", "Fri"),
    "六": ("六", "Sat"),
    "日": ("日", "Sun"),
}


def translate(lang: str, text: str, **kwargs: Any) -> str:
    """Translate one source string and optionally apply str.format kwargs."""
    if lang == "zh-Hant" or lang not in LANG_DISPLAY:
        result = text
    else:
        pair = _T.get(text)
        if pair is None:
            result = text
        else:
            result = pair[0] if lang == "zh-Hans" else pair[1]
    if kwargs:
        try:
            result = result.format(**kwargs)
        except Exception:
            pass
    return result


def chat_type_label(lang: str, code: str) -> str:
    key = {
        "any": "any", "群組": "group", "頻道": "channel",
        "機器人": "bot", "私聊": "private", "使用者": "user",
    }.get(code, code)
    return CHAT_TYPE_LABELS.get(lang if lang in CHAT_TYPE_LABELS else DEFAULT_LANGUAGE, CHAT_TYPE_LABELS[DEFAULT_LANGUAGE]).get(key, code)


def schedule_kind_label(lang: str, kind: str) -> str:
    table = SCHEDULE_KIND_LABELS.get(lang if lang in SCHEDULE_KIND_LABELS else DEFAULT_LANGUAGE, SCHEDULE_KIND_LABELS[DEFAULT_LANGUAGE])
    return table.get(kind, kind)


def weekday_label(lang: str, code: str) -> str:
    table = WEEKDAY_LABELS.get(lang if lang in WEEKDAY_LABELS else DEFAULT_LANGUAGE, WEEKDAY_LABELS[DEFAULT_LANGUAGE])
    return table.get(code, code)


def load_language(path: Path) -> str:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        lang = data.get("language")
        if lang in LANG_DISPLAY:
            return lang
    except Exception:
        pass
    return DEFAULT_LANGUAGE


def save_language(path: Path, lang: str) -> None:
    if lang not in LANG_DISPLAY:
        return
    path = Path(path)
    try:
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"language": lang}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, path)
    except Exception:
        pass
