#!/usr/bin/env python3
"""telegram-scheduler command line entry point.

Uses Telegram Desktop's native "schedule message" UI to create scheduled
messages. Telegram only supports one-shot scheduled messages, so recurring
rules are expanded by this script and the next occurrences are scheduled up to
the per-chat capacity of 100 messages. ``watch`` (or a Windows Scheduled Task)
keeps refilling the future queue as slots free up.
"""
from __future__ import annotations

import argparse
import logging
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from tg_schedule_core import (
    ConfigError,
    Ledger,
    compute_time_context,
    expand_occurrences,
    load_config,
    plan_entries,
    preview_occurrences,
    resolve_path,
    schedule_text,
)
from tg_paths import app_dir, ensure_default_config, resource_dir


SCRIPT_DIR = app_dir()
RESOURCE_DIR = resource_dir()
LOGGER_NAME = "telegram_scheduler"
PAUSE_FLAG_ENV = "TG_SCHED_PAUSE_FLAG"


def _setup_logging(log_dir: Path) -> logging.Logger:
    log_dir.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger(LOGGER_NAME)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        try:
            handler.close()
        except Exception:
            pass
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s", "%Y-%m-%d %H:%M:%S")
    file_handler = logging.FileHandler(log_dir / "tg_sched.log", encoding="utf-8")
    file_handler.setFormatter(fmt)
    logger.addHandler(file_handler)
    stream_handler = logging.StreamHandler(sys.stdout)
    stream_handler.setFormatter(fmt)
    logger.addHandler(stream_handler)
    return logger


def _teardown_logging(logger: logging.Logger) -> None:
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        try:
            handler.close()
        except Exception:
            pass


def _format_local(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%d %H:%M")


def _pause_flag_path() -> Path | None:
    raw = os.environ.get(PAUSE_FLAG_ENV, "").strip()
    return Path(raw) if raw else None


def _wait_while_paused(logger: logging.Logger | None = None) -> bool:
    """Block while the GUI asks us to pause (mouse inside the app window)."""
    flag = _pause_flag_path()
    if flag is None or not flag.exists():
        return False
    if logger is not None:
        logger.info("已暫停：滑鼠位於程式視窗，移開後自動繼續")
    try:
        while flag.exists():
            time.sleep(0.2)
    except KeyboardInterrupt:
        raise
    if logger is not None:
        logger.info("滑鼠已移開，繼續執行")
    return True


def job_skip_reason(
    job: dict[str, Any],
    ledger: Ledger,
    *,
    now_local: datetime,
    start_from_occ: datetime,
    to_local,
    force: bool = False,
) -> str | None:
    """Return a human-readable reason why a job cannot produce any entries."""
    pending_job = 0 if force else ledger.count_future_by_job(
        job["chat"], job["name"], now_local
    )
    allowance = int(job["max_pending"]) - pending_job
    if allowance <= 0:
        return (
            f"已達此工作的上限（已記錄 {pending_job}／上限 {job['max_pending']} 則）"
        )
    has_future_slot = False
    for occ in expand_occurrences(job["schedule"], start_from_occ):
        local_dt = to_local(occ)
        if local_dt <= now_local:
            continue
        has_future_slot = True
        key = Ledger.entry_key(job["chat"], local_dt, job["message_sha256"])
        if force or not ledger.is_scheduled(key):
            return None
    if not has_future_slot:
        return "排程規則沒有未來的時段（例如一次性時間已過）"
    return "所有未來時段都已記錄，沒有需要補排的項目"


def run_cycle(cfg: dict[str, Any], *, force: bool = False) -> int:
    """One planning + scheduling pass. Returns 0 on success, 1 on GUI failure."""
    base_dir: Path = cfg["_base_dir"]
    log_dir = resolve_path(base_dir, cfg["log_dir"])
    logger = _setup_logging(log_dir)
    ui = None
    exit_code = 0
    try:
        _wait_while_paused(logger)
        ledger = Ledger(resolve_path(base_dir, cfg["state_file"])).load()
        ctx = compute_time_context(cfg)
        now_local = ctx["now_local"]
        ledger.prune(now_local)
        logger.info(
            "開始執行：本機時間 %s；最小提前量 %s 秒；時區 %s",
            now_local.strftime("%Y-%m-%d %H:%M:%S"),
            cfg["min_lead_seconds"],
            cfg["timezone"] or "（系統時區）",
        )
        active_jobs: list[dict[str, Any]] = []
        for job in cfg["jobs"]:
            reason = job_skip_reason(
                job,
                ledger,
                now_local=now_local,
                start_from_occ=ctx["start_from_occ"],
                to_local=ctx["to_local"],
                force=force,
            )
            if reason:
                logger.info("工作「%s」：%s，已跳過", job["name"], reason)
            else:
                active_jobs.append(job)
        if not active_jobs:
            logger.info("目前沒有可執行的排程工作。")
            return 0

        from tg_ui import TelegramUI  # imported lazily so dry-run/status work on non-GUI machines

        ui = TelegramUI(cfg["window"], logger, log_dir, script_dir=RESOURCE_DIR)
        try:
            window_title = ui.title()
            logger.info("已連接 Telegram 視窗：%s", window_title.replace("\u200e", ""))
        except Exception:
            pass

        # Process one chat at a time: count its pending schedules, then immediately
        # create the planned entries for that chat before moving to the next chat.
        # This avoids entering chat A for counting, switching to chat B for counting,
        # and only afterwards returning to chat A to create (which looked like the
        # first job was skipped). Multiple jobs targeting the same chat are planned
        # together so they still share the chat's 100-schedule capacity.
        groups: list[tuple[str, str, list[dict[str, Any]]]] = []
        for job in active_jobs:
            for g_chat, g_type, g_jobs in groups:
                if g_chat == job["chat"]:
                    g_jobs.append(job)
                    break
            else:
                groups.append((job["chat"], job["chat_type"], [job]))

        logger.info("先檢查各對話目前的排程數量（只讀取，不會建立排程訊息）")
        created = 0
        planned_total = 0
        for chat, chat_type, group_jobs in groups:
            _wait_while_paused(logger)
            ui.select_chat(chat, chat_type)
            count = ui.count_pending()
            logger.info("對話「%s」目前已有 %d 則排程", chat, count)
            group_plan = plan_entries(
                group_jobs,
                ledger,
                {chat: count},
                now_local=now_local,
                start_from_occ=ctx["start_from_occ"],
                to_local=ctx["to_local"],
                force=force,
            )
            if not group_plan:
                logger.info("對話「%s」：目前沒有需要補排的項目。", chat)
                continue
            planned_total += len(group_plan)
            logger.info(
                "對話「%s」：本輪規劃建立 %d 則排程%s",
                chat,
                len(group_plan),
                "（--force：忽略已記錄項目）" if force else "",
            )
            pending_count = count
            for index, entry in enumerate(group_plan, 1):
                _wait_while_paused(logger)
                logger.info(
                    "[%d/%d] 建立：%s @ %s（規則：%s）",
                    index,
                    len(group_plan),
                    entry.chat,
                    _format_local(entry.scheduled_at_local),
                    entry.job_name,
                )
                ui.select_chat(entry.chat, entry.chat_type)
                expected = pending_count
                try:
                    result = ui.create_scheduled(
                        entry.message,
                        entry.scheduled_at_local,
                        expected_pending=expected,
                    )
                except Exception as exc:
                    logger.error("建立失敗：%s @ %s（%s）", entry.chat, _format_local(entry.scheduled_at_local), exc)
                    logger.exception("詳細錯誤")
                    try:
                        ui.save_failure_screenshot("create_error")
                    except Exception:
                        pass
                    exit_code = 1
                    break
                after = result.get("pending_after")
                if after is None:
                    after = expected + 1
                pending_count = int(after)
                verified = bool(result.get("verified"))
                ledger.mark_scheduled(entry, verified=verified, tz_name=cfg["timezone"])
                created += 1
                if verified:
                    logger.info("已建立並核對：目前該對話排程數 %d", after)
                else:
                    logger.warning(
                        "已提交但數量核對不符（目前 %d，預期 %d）；已記錄以避免重複，請稍後檢查 Telegram",
                        after,
                        expected + 1,
                    )
                time.sleep(1.2)
            if exit_code:
                break

        if planned_total == 0:
            logger.info("目前沒有需要補排的項目。")
            return 0
        logger.info("本輪結束：新增 %d 則，未完成 %d 則", created, planned_total - created)
        return exit_code
    except Exception as exc:
        logger.error("執行失敗：%s", exc)
        logger.exception("詳細錯誤")
        return 1
    finally:
        if ui is not None:
            try:
                ui.ensure_chat_view()
            except Exception:
                pass
            try:
                ui.close()
            except Exception:
                pass
        _teardown_logging(logger)


def cmd_dry_run(cfg: dict[str, Any], *, force: bool = False) -> int:
    base_dir: Path = cfg["_base_dir"]
    state_path = resolve_path(base_dir, cfg["state_file"])
    ledger = Ledger(state_path).load()
    ctx = compute_time_context(cfg)
    now_local = ctx["now_local"]
    tz_suffix = f"（規則時區 {cfg['timezone']}）" if cfg["timezone"] else "（系統時區）"
    print(f"現在本機時間：{now_local.strftime('%Y-%m-%d %H:%M:%S')}{tz_suffix}")
    print(f"最小提前量：{cfg['min_lead_seconds']} 秒；已記錄 ledger：{state_path}")
    if force:
        print("模式：--force（會忽略 ledger 中已記錄的項目）")
    print("（dry-run 不會操作 Telegram、也不會寫入 state.json）")
    for job in cfg["jobs"]:
        print()
        print(
            f"[{job['name']}] 對話：{job['chat']}（類型 {job['chat_type']}）；"
            f"最多保留 {job['max_pending']} 則；規則：{schedule_text(job['schedule'])}"
        )
        print(
            f"  訊息：{len(job['message'].encode('utf-16-le')) // 2} UTF-16 單位，"
            f"sha256 {job['message_sha256'][:12]}…"
        )
        rows = preview_occurrences(
            job,
            start_from_occ=ctx["start_from_occ"],
            to_local=ctx["to_local"],
            ledger=None if force else ledger,
            limit=10,
        )
        if not rows:
            print("  （找不到未來的時段）")
            continue
        for _occ, local_dt, in_ledger in rows:
            tag = "已記錄" if in_ledger else "待建立"
            print(f"  {_format_local(local_dt)}  {tag}")
        print("  （以上為接下來最多 10 個時段；實際補排數量依 Telegram 目前 100 則名額而定）")
    return 0


def cmd_status(cfg: dict[str, Any], config_path: Path) -> int:
    base_dir: Path = cfg["_base_dir"]
    state_path = resolve_path(base_dir, cfg["state_file"])
    ledger = Ledger(state_path).load()
    ctx = compute_time_context(cfg)
    now_local = ctx["now_local"]
    print(f"設定檔：{config_path.resolve()}")
    print(f"Ledger：{state_path}")
    print(f"現在本機時間：{now_local.strftime('%Y-%m-%d %H:%M:%S')}")
    future = ledger.future_entries(now_local)
    print(f"本工具記錄且尚未到時間的排程：共 {len(future)} 則")
    for job in cfg["jobs"]:
        count = ledger.count_future_by_job(job["chat"], job["name"], now_local)
        print()
        print(
            f"[{job['name']}] 對話：{job['chat']}（{job['chat_type']}）；"
            f"規則：{schedule_text(job['schedule'])}；上限 {job['max_pending']}；已記錄未來 {count} 則"
        )
    if future:
        print()
        print("接下來已記錄的排程：")
        for row in future[:12]:
            verified = "已核對" if row.get("verified") else "未核對"
            print(
                f"  {row['scheduled_dt'].strftime('%Y-%m-%d %H:%M')}  {row.get('chat', '')}  "
                f"[{row.get('job', '')}]  {verified}"
            )
        if len(future) > 12:
            print(f"  …其餘 {len(future) - 12} 則")
    return 0


def cmd_watch(config_path: Path, *, force: bool = False) -> int:
    cfg = load_config(config_path)  # invalid config fails once with exit code 2
    print("已啟動 watch：每輪會重新讀取設定檔並補排空缺；按 Ctrl+C 停止。", flush=True)
    try:
        while True:
            try:
                cfg = load_config(config_path)
                interval = int(cfg["watch_interval_seconds"])
            except ConfigError as exc:
                print(f"[設定錯誤] {exc}", flush=True)
                interval = 300
            else:
                run_cycle(cfg, force=force)
            stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            print(f"[{stamp}] 下一次檢查：{interval} 秒後", flush=True)
            deadline = time.monotonic() + interval
            while time.monotonic() < deadline:
                _wait_while_paused()
                time.sleep(0.2)
    except KeyboardInterrupt:
        print("已停止 watch。", flush=True)
        return 0


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--config", default=argparse.SUPPRESS, help="設定檔路徑（預設：腳本旁的 config.json）")

    parser = argparse.ArgumentParser(
        prog="tg_sched.py",
        description="用 Telegram Desktop 原生排程訊息補排固定／重複訊息的自動腳本",
        parents=[common],
    )
    sub = parser.add_subparsers(dest="command", required=True)

    run_p = sub.add_parser("run", parents=[common], help="執行一次：檢查名額並補排訊息")
    run_p.add_argument("--force", action="store_true", help="忽略 state.json 中已記錄的項目（可能造成重複排程）")
    dry_p = sub.add_parser("dry-run", parents=[common], help="只預覽接下來時段，不操作 Telegram、不寫入 ledger")
    dry_p.add_argument("--force", action="store_true", help="預覽時假裝 ledger 為空")
    watch_p = sub.add_parser("watch", parents=[common], help="持續執行，定時檢查並補排")
    watch_p.add_argument("--force", action="store_true", help="每輪忽略 state.json 中已記錄的項目（不建議）")
    sub.add_parser("status", parents=[common], help="顯示設定與 ledger 中已記錄的未來排程")
    return parser


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if stream is None:
            continue
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    parser = build_parser()
    args = parser.parse_args(argv)
    config_value = getattr(args, "config", None)
    config_path = Path(config_value) if config_value else SCRIPT_DIR / "config.json"
    if not config_path.is_absolute():
        config_path = Path.cwd() / config_path
    if not config_value and not config_path.exists():
        ensure_default_config(config_path, RESOURCE_DIR)
    try:
        cfg = load_config(config_path)
    except ConfigError as exc:
        print(f"[設定錯誤] {exc}", file=sys.stderr)
        return 2
    try:
        if args.command == "dry-run":
            return cmd_dry_run(cfg, force=bool(getattr(args, "force", False)))
        if args.command == "status":
            return cmd_status(cfg, config_path)
        if args.command == "run":
            return run_cycle(cfg, force=bool(getattr(args, "force", False)))
        if args.command == "watch":
            return cmd_watch(config_path, force=bool(getattr(args, "force", False)))
    except KeyboardInterrupt:
        print("已中斷。", file=sys.stderr)
        return 130
    except Exception as exc:
        print(f"[錯誤] {exc}", file=sys.stderr)
        return 1
    parser.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
