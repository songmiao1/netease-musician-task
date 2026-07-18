"""GitHub Actions 一次性任务入口：Cookie 注入、任务选择和轻量状态持久化。"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any


ALLOWED_TASKS = {"checkin", "auto", "publish", "vip"}


def normalize_cookie(cookie_header: str, music_u: str) -> str:
    """优先使用完整 Cookie；也接受只有 MUSIC_U 值的 Secret。"""
    raw = (cookie_header or music_u or "").strip()
    if not raw:
        raise ValueError("缺少 NETEASE_COOKIE 或 MUSIC_U GitHub Secret")
    if raw.lower().startswith("cookie:"):
        raw = raw.split(":", 1)[1].strip()
    if "=" not in raw:
        return f"MUSIC_U={raw}"
    return raw


def parse_tasks(raw: str) -> set[str]:
    tasks = {item.strip().lower() for item in (raw or "checkin,auto").split(",") if item.strip()}
    unknown = tasks - ALLOWED_TASKS
    if unknown:
        raise ValueError(f"不支持的任务：{', '.join(sorted(unknown))}")
    if not tasks:
        raise ValueError("至少需要选择一个任务")
    return tasks


def load_state(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def save_state(path: Path, state: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def positive_int(value: str | None, default: int) -> int:
    try:
        parsed = int(value or "")
    except ValueError:
        return default
    return parsed if parsed > 0 else default


def normalize_month_state(state: dict[str, Any], now: datetime) -> dict[str, Any]:
    month_tag = now.strftime("%Y-%m")
    if state.get("month_tag") != month_tag:
        state["month_tag"] = month_tag
        state["monthly_sends"] = 0
    return state


def decide_auto_interval(
    state: dict[str, Any],
    now: datetime,
    *,
    interval_days: int,
    max_monthly_sends: int,
) -> tuple[str | None, str]:
    """复用 Web 版逻辑：VIP 到期优先，否则按间隔和月上限发布动态。"""
    normalize_month_state(state, now)

    further_vip_get_time = state.get("further_vip_get_time")
    try:
        vip_due = bool(further_vip_get_time) and int(now.timestamp() * 1000) >= int(further_vip_get_time)
    except (TypeError, ValueError):
        vip_due = False
    if vip_due:
        return "vip", "VIP 已到可领取时间"

    last_publish = state.get("last_publish_date")
    if last_publish:
        try:
            last_date = datetime.strptime(str(last_publish), "%Y-%m-%d")
            if (now - last_date).days < interval_days:
                return None, f"距上次发布不足 {interval_days} 天"
        except ValueError:
            pass

    try:
        monthly_sends = int(state.get("monthly_sends") or 0)
    except (TypeError, ValueError):
        monthly_sends = 0
    if monthly_sends >= max_monthly_sends:
        return None, f"本月已达到发布上限 {max_monthly_sends} 次"
    return "publish", "达到动态发布间隔"


def resolve_interval(
    tasks: set[str],
    state: dict[str, Any],
    now: datetime,
    *,
    interval_days: int,
    max_monthly_sends: int,
) -> tuple[str | None, str]:
    if "vip" in tasks:
        return "vip", "手动指定 VIP"
    if "publish" in tasks:
        return "publish", "手动指定发布动态"
    if "auto" in tasks:
        return decide_auto_interval(
            state,
            now,
            interval_days=interval_days,
            max_monthly_sends=max_monthly_sends,
        )
    return None, "未选择间隔任务"


def update_state_after_interval(
    state: dict[str, Any],
    now: datetime,
    interval_kind: str,
    result: dict[str, Any],
) -> None:
    normalize_month_state(state, now)
    if interval_kind == "publish":
        state["last_publish_date"] = now.strftime("%Y-%m-%d")
        state["monthly_sends"] = int(state.get("monthly_sends") or 0) + 1
    elif interval_kind == "vip" and result.get("further_vip_get_time"):
        state["further_vip_get_time"] = int(result["further_vip_get_time"])
    state["updated_at"] = now.isoformat(timespec="seconds")


def main() -> int:
    try:
        cookie_header = normalize_cookie(
            os.getenv("NETEASE_COOKIE", ""),
            os.getenv("MUSIC_U", ""),
        )
        tasks = parse_tasks(os.getenv("NETEASE_ACTION_TASKS", "checkin,auto"))
    except ValueError as exc:
        print(f"::error::{exc}", file=sys.stderr)
        return 2

    state_path = Path(os.getenv("NETEASE_ACTION_STATE_PATH", ".action-state/state.json"))
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state = load_state(state_path)
    now = datetime.now()
    interval_days = positive_int(os.getenv("NETEASE_ACTION_INTERVAL_DAYS"), 3)
    max_monthly_sends = positive_int(os.getenv("NETEASE_ACTION_MAX_MONTHLY_SENDS"), 4)
    interval_kind, reason = resolve_interval(
        tasks,
        state,
        now,
        interval_days=interval_days,
        max_monthly_sends=max_monthly_sends,
    )

    run_checkin = "checkin" in tasks
    print(f"任务计划：签到={'是' if run_checkin else '否'}，间隔任务={interval_kind or '跳过'}（{reason}）")

    profile_dir = os.getenv("NETEASE_ACTION_PROFILE_DIR")
    if not profile_dir:
        profile_dir = tempfile.mkdtemp(prefix="netease-action-profile-")

    publish_message = os.getenv("NETEASE_PUBLISH_MESSAGE", "").strip()
    if not publish_message:
        publish_message = f"{now.strftime('%Y年%m月%d日 %H:%M')} 分享音乐"

    from app.browser.tasks import do_daily_run

    result = do_daily_run(
        profile_dir,
        None,
        run_checkin=run_checkin,
        run_interval=interval_kind is not None,
        interval_kind=interval_kind or "publish",
        publish_msg=publish_message,
        search_keyword=os.getenv("NETEASE_SEARCH_KEYWORD", "你好"),
        cookie_header=cookie_header,
    )

    if result.get("auth_valid") is False:
        print("::error::Cookie 已失效或无法通过服务端登录态校验", file=sys.stderr)
        return 1

    failures = []
    if run_checkin and not (result.get("checkin") or {}).get("ok"):
        failures.append("签到")

    interval_result = result.get("interval") or {}
    if interval_kind:
        if interval_result.get("ok"):
            update_state_after_interval(state, now, interval_kind, interval_result)
        else:
            failures.append("VIP 领取" if interval_kind == "vip" else "发布动态")

    save_state(state_path, state)
    if failures:
        print(f"::error::任务未完成：{', '.join(failures)}", file=sys.stderr)
        return 1

    print("GitHub Actions 任务执行完成")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
