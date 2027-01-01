import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

try:
    from zoneinfo import ZoneInfo
    KYIV_TZ = ZoneInfo("Europe/Kyiv")
except Exception:
    KYIV_TZ = timezone(timedelta(hours=2))

DISCORD_API = "https://discord.com/api/v10"
STATE_PATH = "vacation_state.json"
BOARD_JSON_PATH = "vacation_board.json"
DEFAULT_DASHBOARD_URL = "https://bursuchok.github.io/BCB-1-clan/"

MSG_APPROVED_TEMP = "Вашу заявку схвалено, гарного відпочинку! Заявку буде видалено автоматично."
DUPLICATE_DELETE_DELAY_SECONDS = 60

TERM_LABEL_PATTERN = (
    r"(?:"
    r"терм[іиі]?н\w*(?:\s+в[іиі]?дпуст\w*)?"
    r"|тр[ииі]?вал[іиі]?ст\w*"
    r"|в[іиі]?дпуст\w*(?:\s+на)?"
    r"|на\s+ск[іиі]?льк\w*"
    r"|к[іиі]?льк[іиі]?ст\w*\s+дн\w*"
    r"|дн[іиі]?в|дн[іиі]?|д[іиі]?б|доб\w*"
    r"|дат\w*\s+поверн\w*(?:\s+у\s+гр\w*)?"
    r"|поверн\w*"
    r"|на"
    r")"
)


def atomic_write_json(path: str, payload: dict):
    tmp_path = f"{path}.tmp.{os.getpid()}"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    os.replace(tmp_path, path)


def has_note_skip_marker(text: str) -> bool:
    if not text:
        return False
    return bool(re.search(r"(?im)(?:^|[\s`*_>#\-•])note\s*:", text))


def discord_request(
    method: str,
    path: str,
    bot_token: str,
    payload: dict | None = None,
    allow_not_found: bool = False,
):
    url = f"{DISCORD_API}{path}"
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    headers = {
        "Authorization": f"Bot {bot_token}",
        "User-Agent": "BCB1-Duty-Badger/3.9",
    }
    if payload is not None:
        headers["Content-Type"] = "application/json"

    for _ in range(3):
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=25) as resp:
                raw = resp.read().decode("utf-8")
                return json.loads(raw) if raw else None
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", errors="replace")
            if e.code == 429:
                retry_after = 1.5
                try:
                    retry_after = float(json.loads(body).get("retry_after", 1.5))
                except Exception:
                    pass
                time.sleep(min(retry_after, 10.0))
                continue
            if allow_not_found and e.code in (403, 404):
                print(f"[WARN] Discord {method} {path} -> {e.code} (пропущено)")
                return None
            raise RuntimeError(f"Discord API {method} {path} -> {e.code}: {body}") from e
    return None


def norm_nick(value: str) -> str:
    s = (value or "").strip().lower()
    s = re.sub(r"\[[^\]]+\]", "", s)
    s = re.sub(r"\([^)]*\)", "", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def find_active_vacation(vacations: dict, aid: str, claimed_nick: str) -> tuple[str | None, dict | None]:
    existing = vacations.get(aid)
    if isinstance(existing, dict) and existing.get("status") == "active":
        return aid, existing

    target = norm_nick(claimed_nick)
    if not target:
        return None, None

    for k, v in vacations.items():
        if not isinstance(v, dict) or v.get("status") != "active":
            continue
        if norm_nick(v.get("nickname", "")) == target:
            return str(k), v
    return None, None


def extract_number_only(val: str) -> tuple[int | None, str]:
    text = (val or "").strip()
    if not text:
        return None, "empty"
    m_num = re.search(r"(?<!\d)(\d+)(?!\d)", text)
    if not m_num:
        return None, "no_digit"
    parsed = int(m_num.group(1))
    if parsed < 1:
        return None, "too_small"
    if parsed > 365:
        return None, "too_large"
    return parsed, ""


def parse_application(text: str) -> dict:
    nick = ""
    days: int | None = None
    days_error = ""
    term_field_found = False
    reason = ""
    has_any_label = False

    for raw_line in (text or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        line = re.sub(r"^(?:[>\-*•]+|\d+[.)])\s*", "", line)

        m_nick = re.match(r"^(?:н[іиі]?к\w*(?:\s*нейм)?|nick)\s*[:\-–—=]\s*(.*)$", line, re.I)
        if m_nick:
            has_any_label = True
            nick = m_nick.group(1).strip().strip("`*_")
            continue

        m_days = re.match(
            rf"^{TERM_LABEL_PATTERN}(?:\s*\([^)]*\))?\s*[:\-–—=]\s*(.*)$",
            line,
            re.I,
        )
        if m_days:
            has_any_label = True
            term_field_found = True
            days, days_error = extract_number_only(m_days.group(1))
            continue

        m_reason = re.match(r"^(?:прич\w*|reason)\s*[:\-–—=]\s*(.*)$", line, re.I)
        if m_reason:
            has_any_label = True
            reason = m_reason.group(1).strip().strip("`*_")
            continue

    return {
        "nick": nick,
        "days": days,
        "days_error": days_error,
        "term_field_found": term_field_found,
        "reason": reason,
        "has_any_label": has_any_label,
    }


def build_retry_message(issues: list[str], parsed: dict) -> str:
    nick_val = parsed.get("nick") or "ВАШ_НІК"
    days_val = str(parsed["days"]) if parsed.get("days") is not None else "ЦИФРА (наприклад: 1 або 32)"
    reason_val = parsed.get("reason") or "Причина (необов'язково)"
    bullets = "\n".join(f"• {item}" for item in issues)
    return (
        f"❌ **Заявку на відпустку не зараховано.**\n"
        f"{bullets}\n\n"
        f"Будь ласка, **створіть нове повідомлення-заявку** (не редагуйте старе):\n"
        f"```text\n"
        f"Нік: {nick_val}\n"
        f"Термін: {days_val}\n"
        f"Причина: {reason_val}\n"
        f"```"
    )


def send_reply(channel_id: str, message_id: str, bot_token: str, text: str) -> str | None:
    payload = {
        "content": text,
        "message_reference": {
            "message_id": str(message_id),
            "channel_id": str(channel_id),
            "fail_if_not_exists": False,
        },
        "allowed_mentions": {"parse": []},
    }
    res = discord_request("POST", f"/channels/{channel_id}/messages", bot_token, payload)
    return str(res["id"]) if isinstance(res, dict) and res.get("id") else None


def delete_message(channel_id: str, message_id: str, bot_token: str):
    if not channel_id or not message_id:
        return
    discord_request(
        "DELETE",
        f"/channels/{channel_id}/messages/{message_id}",
        bot_token,
        allow_not_found=True,
    )


def fetch_messages(channel_id: str, bot_token: str, limit_pages: int = 3) -> list[dict]:
    all_msgs: list[dict] = []
    before_id: str | None = None
    for _ in range(limit_pages):
        query = f"/channels/{channel_id}/messages?limit=100"
        if before_id:
            query += f"&before={before_id}"
        batch = discord_request("GET", query, bot_token) or []
        if not batch:
            break
        all_msgs.extend(batch)
        before_id = batch[-1]["id"]
        if len(batch) < 100:
            break
    return all_msgs


def load_state(path: str) -> dict:
    default_state = {
        "vacations": {},
        "replied_messages": {},
        "processed_messages": {},
        "board_message_id": None,
        "completed_notices": {},
    }
    if not os.path.exists(path):
        return default_state
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
            if isinstance(data, dict):
                data.setdefault("vacations", {})
                data.setdefault("replied_messages", {})
                data.setdefault("processed_messages", {})
                data.setdefault("board_message_id", None)
                data.setdefault("completed_notices", {})
                return data
    except Exception:
        pass
    return default_state


def load_board_json(path: str) -> dict:
    if not os.path.exists(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_public_vacation_board(
    path: str,
    active_entries: list[dict],
    completed_entries: list[dict],
    updated_at_str: str,
):
    payload = {
        "updated_at": updated_at_str,
        "active_count": len(active_entries),
        "completed_count": len(completed_entries),
        "active": [
            {
                "account_id": str(item.get("account_id", "")),
                "nickname": item.get("nickname", "—"),
                "remaining_days": int(item.get("remaining_days", 0) or 0),
                "initial_days": int(item.get("initial_days", item.get("remaining_days", 0)) or 0),
                "reason": (item.get("reason") or "").strip(),
            }
            for item in active_entries
        ],
        "completed": [
            {
                "account_id": str(item.get("account_id", "")),
                "nickname": item.get("nickname", "—"),
                "status": "completed",
                "message": "Ваша відпустка офіційно завершена.",
            }
            for item in completed_entries
        ],
    }
    atomic_write_json(path, payload)


def send_webhook(webhook_url: str, embed: dict):
    req = urllib.request.Request(
        webhook_url,
        data=json.dumps({"embeds": [embed]}, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "User-Agent": "BCB1-Duty-Badger/3.9",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        resp.read()


def refresh_vacation_board(
    board_channel_id: str,
    bot_token: str,
    state: dict,
    active_entries: list[dict],
    completed_entries: list[dict],
    updated_at_str: str,
):
    if not board_channel_id:
        return

    sections = []
    if active_entries:
        lines = []
        for idx, item in enumerate(active_entries, start=1):
            rem = int(item.get("remaining_days", 0) or 0)
            nick = item.get("nickname", "—")
            reason = (item.get("reason") or "").strip()
            line = f"{idx}. **{nick}** — залишилось `{rem}` дн."
            if reason:
                line += f" *({reason[:40]})*"
            lines.append(line)
        sections.append("\n".join(lines))

    if completed_entries:
        done_lines = [
            f"• **{item.get('nickname', '—')}** — Ваша відпустка офіційно завершена."
            for item in completed_entries
        ]
        sections.append("**Завершили відпустку (до 1 доби):**\n" + "\n".join(done_lines))

    body = "\n\n".join(sections)[:1900] if sections else "Наразі гравців у відпустці немає."
    embed = {
        "title": f"🏖️ У відпустці [BCB-1] ({len(active_entries)})",
        "description": body,
        "color": 0x38BDF8,
        "footer": {"text": f"Оновлено: {updated_at_str} · Авто-зняття при активності або 0 дн."},
    }

    try:
        created = discord_request(
            "POST",
            f"/channels/{board_channel_id}/messages",
            bot_token,
            {"embeds": [embed]},
        )
    except RuntimeError as e:
        print(f"[WARN] Не вдалося оновити борд у каналі {board_channel_id}: {e}")
        return

    new_id = str(created["id"]) if isinstance(created, dict) and created.get("id") else None
    old_board_id = state.get("board_message_id")
    if new_id:
        state["board_message_id"] = new_id
        if old_board_id and str(old_board_id) != new_id:
            time.sleep(0.3)
            delete_message(board_channel_id, str(old_board_id), bot_token)


def extract_player_metrics(mem: dict) -> tuple[int, int, float, int]:
    battles = int(mem.get("battles", 0) or 0)
    winrate = float(mem.get("winrate", 0.0) or 0.0)
    avg_dmg = float(mem.get("avg_dmg", 0.0) or 0.0)
    last_battle_ts = int(mem.get("last_battle_time", 0) or 0)
    if "damage_dealt" in mem and mem.get("damage_dealt") is not None:
        dmg_total = int(mem.get("damage_dealt", 0) or 0)
    else:
        dmg_total = int(round(avg_dmg * battles))
    return battles, dmg_total, winrate, last_battle_ts


def build_officer_embed(
    data: dict,
    kick_lines: list[str],
    kick_count: int,
    active_vac_lines: list[str],
    cancelled_lines: list[str],
    expired_lines: list[str],
    duplicate_reports: list[str],
    invalid_reports: list[str],
    approved_count: int,
    dashboard_url: str,
    note_suffix: str = "",
) -> dict:
    footer_text = f"Дані з data.json: {data.get('updated_at', '—')} · Схвалено: {approved_count}"
    if note_suffix:
        footer_text += f" · {note_suffix}"

    return {
        "title": f"🦡 Діжурний Бурсук — звіт [BCB-1] ({data.get('current_week', {}).get('period', '—')})",
        "description": f"🌐 Дашборд клану: <{dashboard_url}>",
        "color": 0xE74C3C if kick_count else 0x38BDF8,
        "fields": [
            {"name": f"🚨 Кандидати на кік (АФК ≥ 3 дн., без відпустки: {kick_count})", "value": ("\n".join(kick_lines) or "Немає.")[:1024], "inline": False},
            {"name": f"🏖️ У відпустці ({len(active_vac_lines)})", "value": ("\n".join(active_vac_lines) or "Немає.")[:1024], "inline": False},
            {"name": f"⚔️ Анульовано через активність ({len(cancelled_lines)})", "value": ("\n".join(cancelled_lines) or "Немає.")[:1024], "inline": False},
            {"name": f"⏳ Вийшли з відпустки (0 дн., {len(expired_lines)})", "value": ("\n".join(expired_lines) or "Немає.")[:1024], "inline": False},
            {"name": f"🔁 Повторні заявки під час відпустки ({len(duplicate_reports)})", "value": ("\n".join(duplicate_reports[:10]) or "Немає.")[:1024], "inline": False},
            {"name": f"⚠️ Помилкові / неповні заявки ({len(invalid_reports)})", "value": ("\n".join(invalid_reports[:10]) or "Немає.")[:1024], "inline": False},
        ],
        "footer": {"text": footer_text[:2048]},
    }


def compute_kick_candidates(members: list[dict], active_vacation_ids: set[str]) -> list[tuple[str, int, int]]:
    kick_candidates = []
    for m in members:
        aid = str(m.get("account_id"))
        if aid in active_vacation_ids:
            continue
        w_afk = int(m.get("week_afk_days", 0) or 0)
        t_afk = int(m.get("total_afk_days", 0) or 0)
        if w_afk >= 3:
            kick_candidates.append((m.get("nickname", aid), w_afk, t_afk))
    kick_candidates.sort(key=lambda x: (-x[1], -x[2], x[0]))
    return kick_candidates


def run_webhook_only(data: dict, webhook_url: str, dashboard_url: str):
    if not webhook_url:
        print("Не задано OFFICER_VACATION_WEBHOOK_URL — пропускаємо відправку звіту.")
        return

    members = data.get("members") or []
    board = load_board_json(BOARD_JSON_PATH)
    state = load_state(STATE_PATH)
    vacations: dict[str, dict] = state.get("vacations") or {}

    now_kyiv = datetime.now(KYIV_TZ)
    today_key = now_kyiv.strftime("%Y-%m-%d")

    active_board = board.get("active") if isinstance(board.get("active"), list) else []
    completed_board = board.get("completed") if isinstance(board.get("completed"), list) else []

    active_vacation_ids = {
        str(item.get("account_id"))
        for item in active_board
        if item.get("account_id") is not None
    }
    if not active_vacation_ids:
        active_vacation_ids = {
            str(aid) for aid, v in vacations.items() if isinstance(v, dict) and v.get("status") == "active"
        }

    active_vac_lines = []
    for item in active_board:
        nick = item.get("nickname", "—")
        rem = int(item.get("remaining_days", 0) or 0)
        reason = (item.get("reason") or "").strip()
        line = f"• **{nick}** — залишилось `{rem}` дн."
        if reason:
            line += f" *({reason[:35]})*"
        active_vac_lines.append(line)

    expired_lines = [
        f"• **{item.get('nickname', '—')}** — Ваша відпустка офіційно завершена."
        for item in completed_board
    ]

    cancelled_lines = []
    for aid, v in vacations.items():
        if not isinstance(v, dict):
            continue
        if v.get("status") == "cancelled_by_battle" and v.get("cancelled_at") == today_key:
            cancelled_lines.append(
                f"• **{v.get('nickname', aid)}** — анульовано через активність (залишок було `{v.get('remaining_days', 0)}` дн.)"
            )

    kick_candidates = compute_kick_candidates(members, active_vacation_ids)
    kick_lines = [
        f"• **{nick}** — АФК за тиждень: `{w}` дн. (загалом: `{t}`)"
        for nick, w, t in kick_candidates[:15]
    ]

    embed = build_officer_embed(
        data=data,
        kick_lines=kick_lines,
        kick_count=len(kick_candidates),
        active_vac_lines=active_vac_lines,
        cancelled_lines=cancelled_lines,
        expired_lines=expired_lines,
        duplicate_reports=[],
        invalid_reports=[],
        approved_count=0,
        dashboard_url=dashboard_url,
        note_suffix="Звіт після деплою",
    )
    send_webhook(webhook_url, embed)
    print("Фінальний звіт офіцерів відправлено (--webhook-only).")


def main():
    args = set(sys.argv[1:])
    webhook_only = "--webhook-only" in args
    skip_webhook = (
        "--skip-webhook" in args
        or os.environ.get("SKIP_OFFICER_WEBHOOK", "").strip().lower() in ("1", "true", "yes")
    )

    bot_token = os.environ.get("DISCORD_BOT_TOKEN", "").strip()
    guild_id = os.environ.get("DISCORD_GUILD_ID", "").strip()
    vac_channel_id = os.environ.get("VACATION_CHANNEL_ID", "").strip()
    board_channel_id = os.environ.get("VACATION_BOARD_CHANNEL_ID", "").strip()
    webhook_url = os.environ.get("OFFICER_VACATION_WEBHOOK_URL", "").strip()
    dashboard_url = (os.environ.get("CLAN_DASHBOARD_URL") or DEFAULT_DASHBOARD_URL).strip()

    with open("data.json", "r", encoding="utf-8") as f:
        data = json.load(f)

    if webhook_only:
        run_webhook_only(data, webhook_url, dashboard_url)
        return

    if not bot_token or not vac_channel_id:
        print("Не задано DISCORD_BOT_TOKEN / VACATION_CHANNEL_ID.")
        sys.exit(1)
    if not skip_webhook and not webhook_url:
        print("Не задано OFFICER_VACATION_WEBHOOK_URL (або використайте --skip-webhook).")
        sys.exit(1)

    members = data.get("members") or []
    members_by_id = {str(m.get("account_id")): m for m in members if m.get("account_id") is not None}
    members_by_nick = {norm_nick(m.get("nickname", "")): m for m in members if m.get("nickname")}

    state = load_state(STATE_PATH)
    vacations: dict[str, dict] = state["vacations"]
    replied: dict[str, str] = state["replied_messages"]
    processed: dict[str, str] = state["processed_messages"]
    completed_notices: dict[str, dict] = state["completed_notices"]

    now_kyiv = datetime.now(KYIV_TZ)
    today_key = now_kyiv.strftime("%Y-%m-%d")
    expire_notice_day_key = (now_kyiv + timedelta(days=1)).strftime("%Y-%m-%d")

    messages = fetch_messages(vac_channel_id, bot_token, limit_pages=3)
    messages.sort(key=lambda m: int(m.get("id", "0") or 0))

    invalid_reports = []
    duplicate_reports = []
    approved_count = 0

    for msg in messages:
        author = msg.get("author") or {}
        if author.get("bot"):
            continue

        content = (msg.get("content") or "").strip()
        if not content or has_note_skip_marker(content):
            continue

        parsed = parse_application(content)
        if not parsed["has_any_label"] and not parsed["term_field_found"]:
            continue

        msg_id = str(msg.get("id", ""))
        content_hash = hashlib.sha256(content.encode("utf-8")).hexdigest()[:16]
        if processed.get(msg_id) == content_hash:
            continue

        claimed_nick = parsed["nick"]
        days = parsed["days"]
        days_error = parsed["days_error"]
        reason = parsed["reason"]
        already_replied = replied.get(msg_id) == content_hash

        issues = []
        matched = members_by_nick.get(norm_nick(claimed_nick)) if claimed_nick else None

        if not claimed_nick:
            issues.append("Не вказано ігровий нік у полі `Нік:`.")
        elif not matched:
            issues.append(f"Нік `{claimed_nick}` написано невірно або гравець не є учасником `[BCB-1]`.")

        if days is None:
            if days_error == "too_small":
                issues.append("Кількість днів має бути не менше `1`.")
            elif days_error == "too_large":
                issues.append("Кількість днів має бути не більше `365`.")
            elif days_error == "no_digit":
                issues.append("У полі терміну немає цифри — вкажіть кількість днів саме цифрою.")
            else:
                issues.append("Не вказано термін відпустки цифрою.")

        if issues:
            invalid_reports.append(f"• `{claimed_nick or '—'}` — {'; '.join(issues)}")
            if not already_replied:
                send_reply(vac_channel_id, msg_id, bot_token, build_retry_message(issues, parsed))
                replied[msg_id] = content_hash
                time.sleep(0.4)
            continue

        aid = str(matched.get("account_id"))
        actual_nick = matched.get("nickname") or claimed_nick
        _, existing = find_active_vacation(vacations, aid, actual_nick)
        if existing is not None and str(existing.get("message_id")) != msg_id:
            rem_days = int(existing.get("remaining_days", 0) or 0)
            dup_key = f"{content_hash}:{rem_days}"
            duplicate_reports.append(
                f"• **{actual_nick}** — повторна заявка під час активної відпустки (`{rem_days}` дн.)"
            )
            if replied.get(msg_id) != dup_key:
                dup_text = (
                    f"ℹ️ У гравця **{actual_nick}** уже є активна відпустка "
                    f"(залишилось `{rem_days}` дн.). Нову заявку не накладено — термін виходу можна "
                    f"переглянути на сайті у вкладці **🏖️ У відпустці**: <{dashboard_url}>.\n"
                    f"*Повторну заявку та це повідомлення буде видалено за 1 хвилину.*"
                )
                reply_id = send_reply(vac_channel_id, msg_id, bot_token, dup_text)
                if reply_id:
                    replied[msg_id] = dup_key
                    time.sleep(DUPLICATE_DELETE_DELAY_SECONDS)
                    delete_message(vac_channel_id, reply_id, bot_token)
                    delete_message(vac_channel_id, msg_id, bot_token)
                    processed[msg_id] = content_hash
                    replied.pop(msg_id, None)
            continue

        battles_now, dmg_now, winrate_now, last_battle_ts = extract_player_metrics(matched)
        msg_ts = int(datetime.fromisoformat(msg["timestamp"].replace("Z", "+00:00")).timestamp())

        vacations[aid] = {
            "account_id": aid,
            "nickname": actual_nick,
            "start_day_key": today_key,
            "last_tick_day_key": today_key,
            "remaining_days": days,
            "initial_days": days,
            "reason": reason,
            "start_battles": battles_now,
            "start_damage_dealt": dmg_now,
            "start_winrate": winrate_now,
            "start_ts": msg_ts,
            "last_battle_ts_seen": last_battle_ts,
            "message_id": msg_id,
            "message_url": (
                f"https://discord.com/channels/{guild_id}/{vac_channel_id}/{msg_id}"
                if guild_id else ""
            ),
            "status": "active",
            "term_field_found": parsed["term_field_found"],
        }
        completed_notices.pop(aid, None)
        processed[msg_id] = content_hash
        replied.pop(msg_id, None)

        notice_id = send_reply(vac_channel_id, msg_id, bot_token, MSG_APPROVED_TEMP)
        if notice_id:
            delete_message(vac_channel_id, notice_id, bot_token)
        delete_message(vac_channel_id, msg_id, bot_token)
        approved_count += 1

    active_vac_entries = []
    active_vac_lines = []
    cancelled_lines = []
    expired_lines = []
    active_vacation_ids = set()

    for aid, vac in list(vacations.items()):
        if vac.get("status") != "active":
            continue

        mem = members_by_id.get(aid)
        if not mem:
            vac["status"] = "left_clan"
            continue

        battles_now, dmg_now, winrate_now, last_battle_ts = extract_player_metrics(mem)
        start_battles = int(vac.get("start_battles", battles_now) or 0)
        start_dmg = int(vac.get("start_damage_dealt", dmg_now) or 0)
        start_winrate = float(vac.get("start_winrate", winrate_now) or 0.0)
        prev_battle_ts = int(vac.get("last_battle_ts_seen", last_battle_ts) or 0)

        reasons = []
        if battles_now > start_battles:
            reasons.append(f"боїв {start_battles} -> {battles_now}")
        if dmg_now >= start_dmg + 1:
            reasons.append(f"урон +{dmg_now - start_dmg}")
        if abs(winrate_now - start_winrate) > 1e-9:
            reasons.append(f"% перемог {start_winrate:.2f}% -> {winrate_now:.2f}%")
        if not reasons and prev_battle_ts > 0 and last_battle_ts > prev_battle_ts:
            reasons.append("новий last_battle_time")

        vac["last_battle_ts_seen"] = max(prev_battle_ts, last_battle_ts)

        if reasons:
            vac["status"] = "cancelled_by_battle"
            vac["cancelled_at"] = today_key
            reason_txt = ", ".join(reasons)
            cancelled_lines.append(
                f"• **{mem.get('nickname', aid)}** — зсув статистики ({reason_txt}); залишок було `{vac.get('remaining_days', 0)}` дн."
            )
            continue

        if vac.get("last_tick_day_key") != today_key:
            vac["remaining_days"] = max(0, int(vac.get("remaining_days", 0)) - 1)
            vac["last_tick_day_key"] = today_key

        rem = int(vac.get("remaining_days", 0) or 0)
        if rem <= 0:
            vac["status"] = "expired"
            vac["expired_at"] = today_key
            nick_done = mem.get("nickname", aid)
            completed_notices[aid] = {
                "account_id": aid,
                "nickname": nick_done,
                "expires_on_day_key": expire_notice_day_key,
            }
            expired_lines.append(f"• **{nick_done}** — Ваша відпустка офіційно завершена.")
            continue

        active_vacation_ids.add(aid)
        nick_actual = mem.get("nickname", aid)
        vac["nickname"] = nick_actual
        init_days = int(vac.get("initial_days", rem) or rem)
        active_vac_entries.append({
            "account_id": aid,
            "nickname": nick_actual,
            "remaining_days": rem,
            "initial_days": init_days,
            "reason": vac.get("reason", ""),
        })
        line = f"• **{nick_actual}** — залишилось `{rem}` дн."
        if vac.get("reason"):
            line += f" *({vac['reason'][:35]})*"
        active_vac_lines.append(line)

    completed_entries = []
    for aid, info in list(completed_notices.items()):
        if aid in active_vacation_ids or str(info.get("expires_on_day_key", "")) <= today_key:
            completed_notices.pop(aid, None)
            continue
        completed_entries.append(info)

    active_vac_entries.sort(key=lambda x: (-x["remaining_days"], x["nickname"].lower()))
    completed_entries.sort(key=lambda x: (x.get("nickname") or "").lower())

    refresh_vacation_board(
        board_channel_id=board_channel_id,
        bot_token=bot_token,
        state=state,
        active_entries=active_vac_entries,
        completed_entries=completed_entries,
        updated_at_str=data.get("updated_at", now_kyiv.strftime("%Y-%m-%d %H:%M (Kyiv)")),
    )

    kick_candidates = compute_kick_candidates(members, active_vacation_ids)
    kick_lines = [
        f"• **{nick}** — АФК за тиждень: `{w}` дн. (загалом: `{t}`)"
        for nick, w, t in kick_candidates[:15]
    ]

    if len(replied) > 1000:
        state["replied_messages"] = {k: replied[k] for k in sorted(replied.keys())[-1000:]}
    if len(processed) > 2000:
        state["processed_messages"] = {k: processed[k] for k in sorted(processed.keys())[-2000:]}

    atomic_write_json(STATE_PATH, state)
    save_public_vacation_board(
        BOARD_JSON_PATH,
        active_vac_entries,
        completed_entries,
        data.get("updated_at", now_kyiv.strftime("%Y-%m-%d %H:%M (Kyiv)")),
    )

    if skip_webhook:
        print("Вебхук офіцерів пропущено (--skip-webhook / SKIP_OFFICER_WEBHOOK).")
        return

    embed = build_officer_embed(
        data=data,
        kick_lines=kick_lines,
        kick_count=len(kick_candidates),
        active_vac_lines=active_vac_lines,
        cancelled_lines=cancelled_lines,
        expired_lines=expired_lines,
        duplicate_reports=duplicate_reports,
        invalid_reports=invalid_reports,
        approved_count=approved_count,
        dashboard_url=dashboard_url,
    )
    send_webhook(webhook_url, embed)


if __name__ == "__main__":
    main()
