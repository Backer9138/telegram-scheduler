"""Pure-Python scheduling rules, planning and ledger for telegram-scheduler.

No Telegram, Windows or GUI dependencies live here so every rule can be
exercised by unit tests.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


GLOBAL_SCHEDULED_LIMIT = 100
MAX_MESSAGE_UNITS = 4096  # Telegram counts UTF-16 code units
ALLOWED_CHAT_TYPES = {"any", "群組", "頻道", "機器人", "私聊", "使用者"}
WEEKDAY_NAMES = {
    "mon": 0,
    "tue": 1,
    "wed": 2,
    "thu": 3,
    "fri": 4,
    "sat": 5,
    "sun": 6,
}
WEEKDAY_FULL_NAMES = {
    "monday": 0,
    "tuesday": 1,
    "wednesday": 2,
    "thursday": 3,
    "friday": 4,
    "saturday": 5,
    "sunday": 6,
}
TOP_LEVEL_KEYS = {
    "timezone",
    "window",
    "min_lead_seconds",
    "watch_interval_seconds",
    "jobs",
    "state_file",
    "log_dir",
}
WINDOW_KEYS = {"x", "y", "width", "height", "restore"}
JOB_KEYS = {
    "name",
    "chat",
    "chat_type",
    "message",
    "message_file",
    "schedule",
    "max_pending",
}


class ConfigError(ValueError):
    """Raised for malformed configuration or schedule rules."""


def _require_int(value: Any, name: str, *, min_value: int | None = None, max_value: int | None = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ConfigError(f"{name} 必須是整數")
    if min_value is not None and value < min_value:
        raise ConfigError(f"{name} 不能小於 {min_value}")
    if max_value is not None and value > max_value:
        raise ConfigError(f"{name} 不能大於 {max_value}")
    return value


def parse_time_string(value: Any, *, allow_24: bool = False) -> int:
    """Parse HH:MM into minutes after midnight. 24:00 is only allowed for interval ends."""
    if not isinstance(value, str):
        raise ConfigError("時間必須是 HH:MM 字串")
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", value.strip())
    if not m:
        raise ConfigError(f"無效時間：{value!r}（應為 HH:MM）")
    hour, minute = int(m.group(1)), int(m.group(2))
    if allow_24 and hour == 24 and minute == 0:
        return 24 * 60
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ConfigError(f"無效時間：{value!r}")
    return hour * 60 + minute


def _parse_date(value: Any, name: str) -> date:
    if not isinstance(value, str):
        raise ConfigError(f"{name} 必須是 YYYY-MM-DD 字串")
    try:
        return date.fromisoformat(value.strip())
    except ValueError as exc:
        raise ConfigError(f"{name} 無效：{value!r}（應為 YYYY-MM-DD）") from exc


def parse_event_datetime(value: Any) -> datetime:
    if isinstance(value, dict):
        if set(value) != {"at"}:
            raise ConfigError("once 物件只接受 at 欄位")
        value = value["at"]
    if not isinstance(value, str):
        raise ConfigError("一次性時間必須是 'YYYY-MM-DD HH:MM' 字串")
    text = value.strip()
    try:
        dt = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ConfigError(f"無效日期時間：{value!r}") from exc
    if dt.tzinfo is not None:
        raise ConfigError("一次性時間請填本地時間，不要帶時區偏移")
    if dt.second != 0 or dt.microsecond != 0:
        raise ConfigError("Telegram 排程只支援分鐘精度，請將秒數設為 00")
    return dt


def parse_schedule(raw: Any) -> dict[str, Any]:
    """Validate and normalise one schedule object.

    Exactly one of ``times`` (daily/weekly), ``interval`` or ``once``/``at``
    must be present.
    """
    if not isinstance(raw, dict):
        raise ConfigError("schedule 必須是物件")
    kinds = [k for k in ("times", "interval", "once", "at") if k in raw]
    if len(kinds) != 1:
        raise ConfigError("schedule 必須且只能設定 times、interval、once/at 其中一種")
    kind = kinds[0]

    if kind == "times":
        unknown = set(raw) - {"times", "weekdays", "start_date", "end_date"}
        if unknown:
            raise ConfigError(f"schedule 含未知欄位：{', '.join(sorted(unknown))}")
        values = raw.get("times")
        if not isinstance(values, list) or not values:
            raise ConfigError("schedule.times 必須是非空的時間清單")
        minutes = sorted({parse_time_string(v) for v in values})
        weekdays: list[int] | None = None
        if "weekdays" in raw:
            wd_raw = raw["weekdays"]
            if not isinstance(wd_raw, list) or not wd_raw:
                raise ConfigError("schedule.weekdays 必須是非空清單；不設定代表每天")
            parsed = set()
            for item in wd_raw:
                if isinstance(item, int) and not isinstance(item, bool) and 0 <= item <= 6:
                    parsed.add(item)
                else:
                    token = item.strip().lower() if isinstance(item, str) else ""
                    if token in WEEKDAY_NAMES:
                        parsed.add(WEEKDAY_NAMES[token])
                    elif token in WEEKDAY_FULL_NAMES:
                        parsed.add(WEEKDAY_FULL_NAMES[token])
                    else:
                        raise ConfigError(f"無效星期：{item!r}（可用 mon..sun 或 monday..sunday）")
            weekdays = sorted(parsed)
        start_date = _parse_date(raw["start_date"], "start_date") if "start_date" in raw else None
        end_date = _parse_date(raw["end_date"], "end_date") if "end_date" in raw else None
        if start_date and end_date and start_date > end_date:
            raise ConfigError("start_date 不能晚於 end_date")
        return {
            "type": "times",
            "times": minutes,
            "weekdays": weekdays,
            "start_date": start_date,
            "end_date": end_date,
        }

    if kind == "interval":
        unknown = set(raw) - {"interval", "start_date", "end_date"}
        if unknown:
            raise ConfigError(f"schedule 含未知欄位：{', '.join(sorted(unknown))}")
        body = raw["interval"]
        if not isinstance(body, dict):
            raise ConfigError("schedule.interval 必須是物件")
        unknown = set(body) - {"every_minutes", "active_start", "active_end"}
        if unknown:
            raise ConfigError(f"schedule.interval 含未知欄位：{', '.join(sorted(unknown))}")
        if "every_minutes" not in body or "active_start" not in body or "active_end" not in body:
            raise ConfigError("interval 需要 every_minutes、active_start、active_end")
        step = _require_int(body["every_minutes"], "interval.every_minutes", min_value=1, max_value=1440)
        start_min = parse_time_string(body["active_start"])
        end_min = parse_time_string(body["active_end"], allow_24=True)
        if end_min <= start_min:
            raise ConfigError("interval.active_end 必須晚於 active_start")
        start_date = _parse_date(raw["start_date"], "start_date") if "start_date" in raw else None
        end_date = _parse_date(raw["end_date"], "end_date") if "end_date" in raw else None
        if start_date and end_date and start_date > end_date:
            raise ConfigError("start_date 不能晚於 end_date")
        return {
            "type": "interval",
            "every_minutes": step,
            "active_start": start_min,
            "active_end": end_min,
            "start_date": start_date,
            "end_date": end_date,
        }

    # once / at
    allowed = {"once"} if kind == "once" else {"at"}
    unknown = set(raw) - allowed
    if unknown:
        raise ConfigError(f"schedule 含未知欄位：{', '.join(sorted(unknown))}")
    raw_once = raw[kind]
    if isinstance(raw_once, list):
        values = [parse_event_datetime(v) for v in raw_once]
    else:
        values = [parse_event_datetime(raw_once)]
    if not values:
        raise ConfigError("once 清單不能是空的")
    return {"type": "once", "times": sorted(set(values))}


def schedule_text(schedule: dict[str, Any]) -> str:
    """Human-readable compact description used by dry-run/status output."""
    if schedule["type"] == "once":
        return "一次：" + "、".join(t.strftime("%Y-%m-%d %H:%M") for t in schedule["times"])
    if schedule["type"] == "interval":
        return (
            f"每 {schedule['every_minutes']} 分鐘（"
            f"{schedule['active_start'] // 60:02d}:{schedule['active_start'] % 60:02d}"
            f"–{schedule['active_end'] // 60:02d}:{schedule['active_end'] % 60:02d}）"
        )
    times = "、".join(f"{m // 60:02d}:{m % 60:02d}" for m in schedule["times"])
    wd = ""
    if schedule["weekdays"] is not None:
        names = [next(k for k, v in WEEKDAY_NAMES.items() if v == i) for i in schedule["weekdays"]]
        wd = " 星期 " + ",".join(names)
    return f"每日 {times}{wd}"


def expand_occurrences(
    schedule: dict[str, Any],
    start_from: datetime,
    *,
    max_count: int | None = None,
    max_days: int = 366 * 100,
) -> Iterator[datetime]:
    """Yield naive datetimes in the schedule's timezone, >= start_from."""
    produced = 0
    kind = schedule["type"]

    if kind == "once":
        for dt in schedule["times"]:
            if dt >= start_from:
                yield dt
                produced += 1
                if max_count is not None and produced >= max_count:
                    return
        return

    start_date: date | None = schedule.get("start_date")
    end_date: date | None = schedule.get("end_date")
    first_day = max(start_from.date(), start_date) if start_date else start_from.date()
    last_day = end_date if end_date else first_day + timedelta(days=max_days)
    if last_day - first_day > timedelta(days=max_days):
        last_day = first_day + timedelta(days=max_days)
    if first_day > last_day:
        return

    day = first_day
    while day <= last_day:
        if kind == "times":
            weekdays = schedule["weekdays"]
            if weekdays is None or day.weekday() in weekdays:
                for minute in schedule["times"]:
                    dt = datetime.combine(day, time(hour=minute // 60, minute=minute % 60))
                    if dt >= start_from:
                        yield dt
                        produced += 1
                        if max_count is not None and produced >= max_count:
                            return
        else:  # interval
            step = schedule["every_minutes"]
            for minute in range(schedule["active_start"], schedule["active_end"], step):
                dt = datetime.combine(day, time(hour=minute // 60, minute=minute % 60))
                if dt >= start_from:
                    yield dt
                    produced += 1
                    if max_count is not None and produced >= max_count:
                        return
        day += timedelta(days=1)


def message_hash(message: str) -> str:
    return hashlib.sha256(message.encode("utf-8")).hexdigest()


def validate_message(message: str, where: str = "message") -> str:
    if not isinstance(message, str):
        raise ConfigError(f"{where} 必須是字串")
    if not message.strip():
        raise ConfigError(f"{where} 不能是空的")
    units = len(message.encode("utf-16-le")) // 2
    if units > MAX_MESSAGE_UNITS:
        raise ConfigError(f"{where} 太長（{units} UTF-16 單位，上限 {MAX_MESSAGE_UNITS}）")
    return message


def prepare_config(raw: Any, base_dir: Path | str = ".") -> dict[str, Any]:
    """Validate a decoded config dict and resolve messages/file paths.

    Returned config has normalised window/schedule/job fields plus ``_base_dir``.
    """
    if not isinstance(raw, dict):
        raise ConfigError("設定檔最外層必須是物件")
    unknown = set(raw) - TOP_LEVEL_KEYS
    if unknown:
        raise ConfigError(f"設定檔含未知欄位：{', '.join(sorted(unknown))}")
    base = Path(base_dir)

    tz_name = raw.get("timezone")
    if tz_name is not None:
        if not isinstance(tz_name, str) or not tz_name.strip():
            raise ConfigError("timezone 必須是 IANA 時區名稱，例如 Asia/Hong_Kong")
        try:
            ZoneInfo(tz_name)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ConfigError(f"找不到時區：{tz_name!r}") from exc

    w_raw = raw.get("window", {})
    if not isinstance(w_raw, dict):
        raise ConfigError("window 必須是物件")
    unknown = set(w_raw) - WINDOW_KEYS
    if unknown:
        raise ConfigError(f"window 含未知欄位：{', '.join(sorted(unknown))}")
    window = {
        "x": _require_int(w_raw.get("x", 100), "window.x", min_value=0),
        "y": _require_int(w_raw.get("y", 100), "window.y", min_value=0),
        "width": _require_int(w_raw.get("width", 1500), "window.width", min_value=1000, max_value=4000),
        "height": _require_int(w_raw.get("height", 1000), "window.height", min_value=700, max_value=2500),
        "restore": bool(w_raw.get("restore", True)),
    }
    if window["width"] < 1200 or window["height"] < 800:
        raise ConfigError("window 至少需要 1200x800（建議 1500x1000）")

    min_lead = _require_int(raw.get("min_lead_seconds", 120), "min_lead_seconds", min_value=0, max_value=86400)
    watch_interval = _require_int(
        raw.get("watch_interval_seconds", 300), "watch_interval_seconds", min_value=5, max_value=86400
    )
    state_file = raw.get("state_file", "state.json")
    log_dir = raw.get("log_dir", "logs")
    if not isinstance(state_file, str) or not state_file.strip():
        raise ConfigError("state_file 必須是非空路徑字串")
    if not isinstance(log_dir, str) or not log_dir.strip():
        raise ConfigError("log_dir 必須是非空路徑字串")

    jobs_raw = raw.get("jobs")
    if not isinstance(jobs_raw, list) or not jobs_raw:
        raise ConfigError("jobs 必須是非空清單")
    jobs: list[dict[str, Any]] = []
    for idx, job_raw in enumerate(jobs_raw):
        where = f"jobs[{idx}]"
        if not isinstance(job_raw, dict):
            raise ConfigError(f"{where} 必須是物件")
        unknown = set(job_raw) - JOB_KEYS
        if unknown:
            raise ConfigError(f"{where} 含未知欄位：{', '.join(sorted(unknown))}")
        chat = job_raw.get("chat")
        if not isinstance(chat, str) or not chat.strip():
            raise ConfigError(f"{where}.chat 必須是非空字串")
        chat_type = job_raw.get("chat_type", "any")
        if chat_type not in ALLOWED_CHAT_TYPES:
            raise ConfigError(f"{where}.chat_type 無效：{chat_type!r}")
        has_message = "message" in job_raw and job_raw["message"] is not None
        has_file = "message_file" in job_raw and job_raw["message_file"] is not None
        if has_message == has_file:
            raise ConfigError(f"{where} 必須且只能設定 message 或 message_file 其中一個")
        if has_message:
            message = validate_message(job_raw["message"], f"{where}.message")
        else:
            raw_path = job_raw["message_file"]
            if not isinstance(raw_path, str) or not raw_path.strip():
                raise ConfigError(f"{where}.message_file 必須是路徑字串")
            path = Path(raw_path)
            if not path.is_absolute():
                path = base / path
            try:
                text = path.read_text(encoding="utf-8-sig")
            except OSError as exc:
                raise ConfigError(f"讀取訊息檔失敗：{path}：{exc}") from exc
            message = text.replace("\r\n", "\n").replace("\r", "\n").rstrip("\n")
            validate_message(message, f"{where}.message_file")
        if "schedule" not in job_raw:
            raise ConfigError(f"{where} 缺少 schedule")
        schedule = parse_schedule(job_raw["schedule"])
        max_pending = _require_int(
            job_raw.get("max_pending", GLOBAL_SCHEDULED_LIMIT), f"{where}.max_pending", min_value=0, max_value=100
        )
        job = {
            "name": str(job_raw.get("name") or f"job-{idx + 1}"),
            "chat": chat.strip(),
            "chat_type": chat_type,
            "message": message,
            "message_sha256": message_hash(message),
            "schedule": schedule,
            "max_pending": max_pending,
        }
        jobs.append(job)

    return {
        "timezone": tz_name,
        "window": window,
        "min_lead_seconds": min_lead,
        "watch_interval_seconds": watch_interval,
        "state_file": state_file,
        "log_dir": log_dir,
        "jobs": jobs,
        "_base_dir": base,
    }


def load_config(path: Path | str) -> dict[str, Any]:
    p = Path(path)
    try:
        text = p.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise ConfigError(f"讀取設定檔失敗：{p}：{exc}") from exc
    try:
        raw = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ConfigError(f"設定檔 JSON 無效：{exc}") from exc
    cfg = prepare_config(raw, p.resolve().parent)
    return cfg


def resolve_path(base_dir: Path, value: str) -> Path:
    p = Path(value)
    return p if p.is_absolute() else base_dir / p


@dataclass
class PlannedEntry:
    job_index: int
    job_name: str
    chat: str
    chat_type: str
    message: str
    message_sha256: str
    occurrence_at: datetime
    scheduled_at_local: datetime
    key: str


class Ledger:
    """Atomic JSON ledger of occurrences already scheduled by this tool."""

    VERSION = 1

    def __init__(self, path: Path | str):
        self.path = Path(path)
        self.entries: dict[str, dict[str, Any]] = {}

    def load(self) -> "Ledger":
        if not self.path.exists():
            self.entries = {}
            return self
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ConfigError(f"讀取 ledger 失敗：{self.path}：{exc}") from exc
        if not isinstance(data, dict) or not isinstance(data.get("entries"), dict):
            raise ConfigError(f"ledger 格式無效：{self.path}")
        if data.get("version") != self.VERSION:
            raise ConfigError(f"不支援的 ledger 版本：{data.get('version')!r}")
        self.entries = dict(data["entries"])
        return self

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"version": self.VERSION, "entries": self.entries}
        text = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        fd, tmp_name = tempfile.mkstemp(dir=str(self.path.parent), prefix=".state-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(text)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp_name, self.path)
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise

    @staticmethod
    def entry_key(chat: str, scheduled_at_local: datetime, message_sha256: str) -> str:
        return f"{chat}\x1f{scheduled_at_local.strftime('%Y-%m-%dT%H:%M:%S')}\x1f{message_sha256[:16]}"

    def is_scheduled(self, key: str) -> bool:
        ent = self.entries.get(key)
        return isinstance(ent, dict) and ent.get("status") == "scheduled"

    def mark_scheduled(self, entry: PlannedEntry, *, verified: bool, tz_name: str | None) -> None:
        self.entries[entry.key] = {
            "job": entry.job_name,
            "chat": entry.chat,
            "chat_type": entry.chat_type,
            "message_sha256": entry.message_sha256,
            "occurrence_at": entry.occurrence_at.strftime("%Y-%m-%dT%H:%M:%S"),
            "scheduled_at_local": entry.scheduled_at_local.strftime("%Y-%m-%dT%H:%M:%S"),
            "timezone": tz_name,
            "status": "scheduled",
            "verified": bool(verified),
            "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        }
        self.save()

    def count_future_by_job(self, chat: str, job_name: str, now_local: datetime) -> int:
        count = 0
        for ent in self.entries.values():
            if not isinstance(ent, dict) or ent.get("status") != "scheduled":
                continue
            if ent.get("chat") != chat or ent.get("job") != job_name:
                continue
            try:
                when = datetime.fromisoformat(str(ent.get("scheduled_at_local")))
            except ValueError:
                continue
            if when > now_local:
                count += 1
        return count

    def future_entries(self, now_local: datetime) -> list[dict[str, Any]]:
        result = []
        for key, ent in self.entries.items():
            if not isinstance(ent, dict) or ent.get("status") != "scheduled":
                continue
            try:
                when = datetime.fromisoformat(str(ent.get("scheduled_at_local")))
            except ValueError:
                continue
            if when > now_local:
                row = dict(ent)
                row["key"] = key
                row["scheduled_dt"] = when
                result.append(row)
        result.sort(key=lambda r: r["scheduled_dt"])
        return result

    def prune(self, now_local: datetime, keep_days: int = 30) -> None:
        cutoff = now_local - timedelta(days=keep_days)
        removed = False
        for key in list(self.entries):
            ent = self.entries.get(key)
            try:
                when = datetime.fromisoformat(str(ent.get("scheduled_at_local"))) if isinstance(ent, dict) else None
            except ValueError:
                when = None
            if when is not None and when < cutoff:
                del self.entries[key]
                removed = True
        if removed:
            self.save()


def compute_time_context(cfg: dict[str, Any], now_utc: datetime | None = None) -> dict[str, Any]:
    """Return clock/conversion helpers derived from config and current UTC time."""
    now_utc = now_utc or datetime.now(timezone.utc)
    tz_name = cfg.get("timezone")
    lead = timedelta(seconds=int(cfg["min_lead_seconds"]))
    now_local = now_utc.astimezone().replace(tzinfo=None)
    if tz_name:
        tz = ZoneInfo(tz_name)
        now_in_zone = now_utc.astimezone(tz).replace(tzinfo=None)
        start_from = (now_utc + lead).astimezone(tz).replace(tzinfo=None)

        def to_local(occ: datetime) -> datetime:
            return occ.replace(tzinfo=tz).astimezone().replace(tzinfo=None)
    else:
        now_in_zone = now_local
        start_from = now_local + lead

        def to_local(occ: datetime) -> datetime:
            return occ

    return {
        "now_utc": now_utc,
        "now_local": now_local,
        "now_in_schedule_tz": now_in_zone,
        "start_from_occ": start_from,
        "to_local": to_local,
    }


def plan_entries(
    jobs: list[dict[str, Any]],
    ledger: Ledger,
    pending_by_chat: dict[str, int],
    *,
    now_local: datetime,
    start_from_occ: datetime,
    to_local: Callable[[datetime], datetime],
    force: bool = False,
    global_limit: int = GLOBAL_SCHEDULED_LIMIT,
) -> list[PlannedEntry]:
    """Choose future occurrences to create given the current pending counts."""
    candidates: list[PlannedEntry] = []
    for ji, job in enumerate(jobs):
        pending_job = 0 if force else ledger.count_future_by_job(job["chat"], job["name"], now_local)
        allowance = job["max_pending"] - pending_job
        if allowance <= 0:
            continue
        produced = 0
        for occ in expand_occurrences(job["schedule"], start_from_occ):
            local_dt = to_local(occ)
            if local_dt <= now_local:
                continue
            key = Ledger.entry_key(job["chat"], local_dt, job["message_sha256"])
            if not force and ledger.is_scheduled(key):
                continue
            candidates.append(
                PlannedEntry(
                    job_index=ji,
                    job_name=job["name"],
                    chat=job["chat"],
                    chat_type=job["chat_type"],
                    message=job["message"],
                    message_sha256=job["message_sha256"],
                    occurrence_at=occ,
                    scheduled_at_local=local_dt,
                    key=key,
                )
            )
            produced += 1
            if produced >= allowance:
                break

    candidates.sort(key=lambda e: (e.scheduled_at_local, e.job_index, e.occurrence_at))
    free: dict[str, int] = {}
    selected: list[PlannedEntry] = []
    seen: set[str] = set()
    for entry in candidates:
        if entry.key in seen:
            continue
        if entry.chat not in free:
            pending = pending_by_chat.get(entry.chat, 0)
            free[entry.chat] = max(0, int(global_limit) - int(pending))
        if free[entry.chat] <= 0:
            continue
        free[entry.chat] -= 1
        seen.add(entry.key)
        selected.append(entry)
    return selected


def preview_occurrences(
    job: dict[str, Any],
    *,
    start_from_occ: datetime,
    to_local: Callable[[datetime], datetime],
    ledger: Ledger | None = None,
    limit: int = 20,
) -> list[tuple[datetime, datetime, bool]]:
    """Next ``limit`` occurrences for dry-run, tagged as already in ledger."""
    result: list[tuple[datetime, datetime, bool]] = []
    for occ in expand_occurrences(job["schedule"], start_from_occ, max_count=None):
        local_dt = to_local(occ)
        key = Ledger.entry_key(job["chat"], local_dt, job["message_sha256"])
        in_ledger = bool(ledger and ledger.is_scheduled(key))
        result.append((occ, local_dt, in_ledger))
        if len(result) >= limit:
            break
    return result
