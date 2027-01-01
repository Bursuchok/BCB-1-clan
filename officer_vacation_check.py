import hashlib
import json
import os
import re
import sys
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

KYIV_TZ = timezone(timedelta(hours=2))
DISCORD_API = "https://discord.com/api/v10"
STATE_PATH = "vacation_state.json"

MSG_APPROVED = "Вашу заявку схвалено, гарного відпочинку!"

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


def discord_request(method: str, path: str, bot_token: str, payload: dict | None = None):
    url = f"{DISCORD_API}{path}"
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    headers = {
        "Authorization": f"Bot {bot_token}",
        "User-Agent": "BCB1-Duty-Badger/2.4",
    }
    if payload is not None:
        headers["Content-Type"] = "application/json"

    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=25) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw) if raw else None
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Discord API {method} {path} -> {e.code}: {body}") from e


def norm_nick(value: str) -> str:
    s = (value or "").strip().lower()
    s = re.sub(r"\[[^\]]+\]", "", s)
    s = re.sub(r"\([^)]*\)", "", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def extract_number_only(val: str) -> tuple[int | None, str]:
    """Повертає (число_1_365_або_None, причина_відмови_чи_порожній_рядок)."""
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

    # М'який fallback: якщо людина написала заявку без двокрапок у вільному форматі
    if not has_any_label and (text or "").strip():
        first_line = (text or "").splitlines()[0].strip()
        m_free_nick = re.search(r"[A-Za-z0-9_.-]{2,32}", first_line)
        if m_free_nick:
            nick = m_free_nick.group(0)
        m_free_days = re.search(r"(?<!\d)(\d+)(?!\d)", text or "")
        if m_free_days:
            term_field_found = True
            days, days_error = extract_number_only(m_free_days.group(1))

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
        f"Будь ласка, **створіть нове повідомлення-заявку** (не редагуйте старе), повторивши дані за шаблоном:\n"
        f"```text\n"
        f"Нік: {nick_val}\n"
        f"Термін: {days_val}\n"
        f"Причина: {reason_val}\n"
        f"```"
    )


def send_reply(channel_id: str, message_id: str, bot_token: str, text: str):
    payload = {
        "content": text,
        "message_reference": {
            "message_id": str(message_id),
            "channel_id": str(channel_id),
            "fail_if_not_exists": False,
        },
        "allowed_mentions": {"parse": []},
    }
    discord_request("POST", f"/channels/{channel_id}/messages", bot_token, payload)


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
    if not os.path.exists(path):
        return {"vacations": {}, "replied_messages": {}}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
            if isinstance(data, dict):
                data.setdefault("vacations", {})
                data.setdefault("replied_messages", {})
                return data
    except Exception:
        pass
    return {"vacations": {}, "replied_messages": {}}


def save_state(path: str, state: dict):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)


def send_webhook(webhook_url: str, embed: dict):
    req = urllib.request.Request(
        webhook_url,
        data=json.dumps({"embeds": [embed]}, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "User-Agent": "BCB1-Duty-Badger/2.4",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        resp.read()


def main():
    bot_token = os.environ.get("DISCORD_BOT_TOKEN", "").strip()
    guild_id = os.environ.get("DISCORD_GUILD_ID", "").strip()
    vac_channel_id = os.environ.get("VACATION_CHANNEL_ID", "").strip()
    webhook_url = os.environ.get("OFFICER_VACATION_WEBHOOK_URL", "").strip()

    if not bot_token or not vac_channel_id or not webhook_url:
        print("Не задано DISCORD_BOT_TOKEN / VACATION_CHANNEL_ID / OFFICER_VACATION_WEBHOOK_URL.")
        sys.exit(1)

    with open("data.json", "r", encoding="utf-8") as f:
        data = json.load(f)

    members = data.get("members") or []
    members_by_id = {str(m.get("account_id")): m for m in members if m.get("account_id") is not None}
    members_by_nick = {norm_nick(m.get("nickname", "")): m for m in members if m.get("nickname")}

    state = load_state(STATE_PATH)
    vacations: dict[str, dict] = state["vacations"]
    replied: dict[str, str] = state["replied_messages"]

    now_kyiv = datetime.now(KYIV_TZ)
    today_key = now_kyiv.strftime("%Y-%m-%d")

    messages = fetch_messages(vac_channel_id, bot_token, limit_pages=3)
    messages.sort(key=lambda m: m.get("id", "0"))

    invalid_reports = []

    for msg in messages:
        author = msg.get("author") or {}
        if author.get("bot"):
            continue

        content = (msg.get("content") or "").strip()
        if not content:
            continue

        parsed = parse_application(content)
        claimed_nick = parsed["nick"]
        days = parsed["days"]
        days_error = parsed["days_error"]
        reason = parsed["reason"]

        # Ігноруємо зовсім випадковий чат без ознак заявки
        if not parsed["has_any_label"] and not parsed["term_field_found"]:
            continue

        msg_id = str(msg.get("id", ""))
        content_hash = hashlib.sha256(content.encode("utf-8")).hexdigest()[:16]
        already_replied = replied.get(msg_id) == content_hash

        issues = []
        matched = members_by_nick.get(norm_nick(claimed_nick)) if claimed_nick else None

        if not claimed_nick:
            issues.append("Не вказано ігровий нік у полі `Нік:`.")
        elif not matched:
            issues.append(
                f"Нік `{claimed_nick}` написано невірно або гравець не є учасником `[BCB-1]`."
            )

        if days is None:
            if days_error == "too_small":
                issues.append("Кількість днів має бути не менше `1`.")
            elif days_error == "too_large":
                issues.append("Кількість днів має бути не більше `365`.")
            elif days_error == "no_digit":
                issues.append("У полі терміну немає цифри — вкажіть кількість днів саме цифрою (наприклад: `1` або `32`).")
            else:
                issues.append("Не вказано термін відпустки цифрою (наприклад: `Термін: 1` або `Термін: 32`).")

        if issues:
            invalid_reports.append(
                f"• `{claimed_nick or '—'}` — {'; '.join(issues)}"
            )
            if not already_replied:
                send_reply(vac_channel_id, msg_id, bot_token, build_retry_message(issues, parsed))
                replied[msg_id] = content_hash
            continue

        aid = str(matched.get("account_id"))
        battles_now = int(matched.get("battles", 0) or 0)
        last_battle_ts = int(matched.get("last_battle_time", 0) or 0)
        msg_ts = int(datetime.fromisoformat(msg["timestamp"].replace("Z", "+00:00")).timestamp())

        vacations[aid] = {
            "account_id": aid,
            "nickname": matched.get("nickname"),
            "start_day_key": today_key,
            "last_tick_day_key": today_key,
            "remaining_days": days,
            "initial_days": days,
            "reason": reason,
            "start_battles": battles_now,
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

        if not already_replied:
            send_reply(vac_channel_id, msg_id, bot_token, MSG_APPROVED)
            replied[msg_id] = content_hash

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

        if vac.get("last_tick_day_key") != today_key:
            vac["remaining_days"] = max(0, int(vac.get("remaining_days", 0)) - 1)
            vac["last_tick_day_key"] = today_key

        battles_now = int(mem.get("battles", 0) or 0)
        last_battle_ts = int(mem.get("last_battle_time", 0) or 0)
        start_battles = int(vac.get("start_battles", battles_now) or 0)
        start_ts = int(vac.get("start_ts", 0) or 0)

        played_battle = (battles_now > start_battles) or (start_ts > 0 and last_battle_ts > start_ts + 60)
        if played_battle:
            vac["status"] = "cancelled_by_battle"
            vac["cancelled_at"] = today_key
            cancelled_lines.append(
                f"• **{mem.get('nickname', aid)}** — зіграв бій (залишок було `{vac.get('remaining_days', 0)}` дн.)"
            )
            continue

        rem = int(vac.get("remaining_days", 0) or 0)
        if rem <= 0:
            vac["status"] = "expired"
            vac["expired_at"] = today_key
            expired_lines.append(f"• **{mem.get('nickname', aid)}** — термін вийшов (0 дн.)")
            continue

        active_vacation_ids.add(aid)
        line = f"• **{mem.get('nickname', aid)}** — залишилось `{rem}` дн."
        if vac.get("reason"):
            line += f" *({vac['reason'][:35]})*"
        if vac.get("message_url"):
            line += f" ([лінк]({vac['message_url']}))"
        active_vac_lines.append(line)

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

    kick_lines = [
        f"• **{nick}** — АФК за тиждень: `{w}` дн. (загалом: `{t}`)"
        for nick, w, t in kick_candidates[:15]
    ]

    if len(replied) > 1000:
        keys = sorted(replied.keys())[-1000:]
        replied = {k: replied[k] for k in keys}
        state["replied_messages"] = replied

    save_state(STATE_PATH, state)

    embed = {
        "title": f"🦡 Діжурний Бурсук — звіт [BCB-1] ({data.get('current_week', {}).get('period', '—')})",
        "color": 0xE74C3C if kick_candidates else 0x38BDF8,
        "fields": [
            {
                "name": f"🚨 Кандидати на кік (АФК ≥ 3 дн., без відпустки: {len(kick_candidates)})",
                "value": ("\n".join(kick_lines) or "Немає.")[:1024],
                "inline": False,
            },
            {
                "name": f"🏖️ У відпустці ({len(active_vac_lines)})",
                "value": ("\n".join(active_vac_lines) or "Немає.")[:1024],
                "inline": False,
            },
            {
                "name": f"⚔️ Анульовано через бій ({len(cancelled_lines)})",
                "value": ("\n".join(cancelled_lines) or "Немає.")[:1024],
                "inline": False,
            },
            {
                "name": f"⏳ Вийшли з відпустки (0 дн., {len(expired_lines)})",
                "value": ("\n".join(expired_lines) or "Немає.")[:1024],
                "inline": False,
            },
            {
                "name": f"⚠️ Помилкові / неповні заявки ({len(invalid_reports)})",
                "value": ("\n".join(invalid_reports[:10]) or "Немає.")[:1024],
                "inline": False,
            },
        ],
        "footer": {"text": f"Дані з data.json: {data.get('updated_at', '—')}"},
    }

    send_webhook(webhook_url, embed)
    print(
        f"Готово. У відпустці: {len(active_vac_lines)}, "
        f"кандидатів на кік: {len(kick_candidates)}, анульовано: {len(cancelled_lines)}, "
        f"помилкових заявок: {len(invalid_reports)}."
    )


if __name__ == "__main__":
    main()
