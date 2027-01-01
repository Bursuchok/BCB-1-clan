import json
import os
import re
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

KYIV_TZ = timezone(timedelta(hours=2))
DISCORD_API = "https://discord.com/api/v10"


def discord_request(method: str, path: str, bot_token: str, payload: dict | None = None):
    url = f"{DISCORD_API}{path}"
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    headers = {
        "Authorization": f"Bot {bot_token}",
        "User-Agent": "BCB1-OfficerBot/1.0",
    }
    if payload is not None:
        headers["Content-Type"] = "application/json"

    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=20) as resp:
        raw = resp.read().decode("utf-8")
        return json.loads(raw) if raw else {}


def norm_nick(value: str) -> str:
    s = (value or "").strip().lower()
    # Прибираємо типові теги на кшталт [BCB-1] або дужки, якщо раптом хтось дописав
    s = re.sub(r"\[[^\]]+\]", "", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def extract_claimed_nick(text: str) -> str:
    cleaned = (text or "").strip()
    if not cleaned:
        return ""
    # Якщо є формат "Нік: X" або "Ігровий нік - X"
    m = re.search(r"(?:ігровий\s*)?н[іi]к(?:\s*в\s*гр[іi])?\s*[:\-–—]\s*([^\n\r,;]+)", cleaned, re.I)
    if m:
        return m.group(1).strip()
    # Інакше беремо перший рядок / токен, схожий на нікнейм
    first_line = cleaned.splitlines()[0].strip()
    m_tok = re.search(r"[A-Za-z0-9_.-]{2,32}", first_line)
    return m_tok.group(0).strip() if m_tok else ""


def get_guild_member_nick(guild_id: str, user_id: str, author: dict, bot_token: str, cache: dict) -> str:
    if user_id in cache:
        return cache[user_id]

    server_nick = ""
    if guild_id:
        try:
            member = discord_request("GET", f"/guilds/{guild_id}/members/{user_id}", bot_token)
            server_nick = (member.get("nick") or "").strip()
        except urllib.error.HTTPError:
            server_nick = ""

    fallback = (author.get("global_name") or author.get("username") or "").strip()
    final_nick = server_nick or fallback
    cache[user_id] = final_nick
    return final_nick


def send_mismatch_reply(channel_id: str, message_id: str, server_nick: str, claimed_nick: str, bot_token: str):
    content = (
        f"⚠️ Розбіжність у заявці на відпустку: серверний нік **`{server_nick}`**, "
        f"а в повідомленні вказано **`{claimed_nick or '—'}`**. "
        f"Відпустку не зараховано — виправте нік у повідомленні або зверніться до керівництва."
    )
    payload = {
        "content": content,
        "message_reference": {"message_id": str(message_id), "fail_if_not_exists": False},
        "allowed_mentions": {"replied_user": True},
    }
    discord_request("POST", f"/channels/{channel_id}/messages", bot_token, payload)


def collect_vacations(channel_id: str, guild_id: str, bot_token: str, state_path: str = "vacation_bot_state.json", days_back: int = 45):
    messages = discord_request("GET", f"/channels/{channel_id}/messages?limit=100", bot_token)
    if not isinstance(messages, list):
        messages = []

    bot_state = {"warned_ids": []}
    if os.path.exists(state_path):
        try:
            with open(state_path, encoding="utf-8") as f:
                bot_state = json.load(f)
        except Exception:
            bot_state = {"warned_ids": []}

    warned_ids = set(str(x) for x in bot_state.get("warned_ids", []))
    now = datetime.now(KYIV_TZ)
    cutoff = now - timedelta(days=days_back)

    nick_cache = {}
    verified_nicks = set()
    mismatches = []

    # Йдемо від старіших до новіших, щоб свіжіша заявка оновлювала статус
    for msg in reversed(messages):
        author = msg.get("author") or {}
        if author.get("bot"):
            continue

        msg_id = str(msg.get("id", ""))
        user_id = str(author.get("id", ""))
        if not user_id:
            continue

        try:
            ts = datetime.fromisoformat(msg["timestamp"].replace("Z", "+00:00")).astimezone(KYIV_TZ)
        except Exception:
            continue
        if ts < cutoff:
            continue

        text = (msg.get("content") or "").strip()
        if not text:
            continue

        server_nick = get_guild_member_nick(guild_id, user_id, author, bot_token, nick_cache)
        claimed_nick = extract_claimed_nick(text)

        if claimed_nick and norm_nick(server_nick) == norm_nick(claimed_nick):
            verified_nicks.add(norm_nick(server_nick))
            # Якщо людина пізніше виправила повідомлення — знімаємо з розбіжностей
            mismatches = [m for m in mismatches if m["message_id"] != msg_id]
        else:
            mismatches.append({
                "message_id": msg_id,
                "server_nick": server_nick,
                "claimed_nick": claimed_nick,
            })
            if msg_id and msg_id not in warned_ids:
                try:
                    send_mismatch_reply(channel_id, msg_id, server_nick, claimed_nick, bot_token)
                    warned_ids.add(msg_id)
                except Exception as e:
                    print(f"Не вдалося відповісти на повідомлення {msg_id}: {e}")

    bot_state["warned_ids"] = sorted(warned_ids)[-500:]
    with open(state_path, "w", encoding="utf-8") as f:
        json.dump(bot_state, f, ensure_ascii=False, indent=2)

    return verified_nicks, mismatches


def main():
    webhook_url = os.environ.get("DISCORD_OFFICER_WEBHOOK_URL", "").strip()
    bot_token = os.environ.get("DISCORD_BOT_TOKEN", "").strip()
    vac_channel_id = os.environ.get("DISCORD_VACATION_CHANNEL_ID", "").strip()
    guild_id = os.environ.get("DISCORD_GUILD_ID", "").strip()

    with open("data.json", encoding="utf-8") as f:
        data = json.load(f)

    week_map = {
        str(p.get("account_id")): p
        for p in (data.get("current_week") or {}).get("players") or []
    }
    members = data.get("members") or []

    candidates = []
    for m in members:
        aid = str(m.get("account_id"))
        w = week_map.get(aid, {})
        wb = int(w.get("weekly_battles", m.get("weekly_battles", 0)) or 0)
        w_afk = int(m.get("week_afk_days", 0) or 0)
        t_afk = int(m.get("total_afk_days", 0) or 0)
        reasons = []
        if wb == 0:
            reasons.append("0 боїв/тиж")
        if w_afk >= 3:
            reasons.append(f"АФК тиж {w_afk}д")
        if t_afk >= 14:
            reasons.append(f"АФК заг {t_afk}д")
        if reasons:
            candidates.append((m.get("nickname", aid), wb, w_afk, t_afk, ", ".join(reasons)))

    verified_vacations = set()
    mismatches = []
    if bot_token and vac_channel_id:
        verified_vacations, mismatches = collect_vacations(vac_channel_id, guild_id, bot_token)

    actionable = []
    on_vacation = []
    for nick, wb, w_afk, t_afk, reason in candidates:
        if norm_nick(nick) in verified_vacations:
            on_vacation.append((nick, reason))
        else:
            actionable.append((nick, wb, w_afk, t_afk, reason))

    if not actionable and not on_vacation and not mismatches:
        print("Немає кандидатів або розбіжностей.")
        return

    lines_act = [
        f"• **{n}** — `{r}` (боїв: `{wb}`, АФК: `{wa}`/`{ta}`)"
        for n, wb, wa, ta, r in actionable
    ] or ["Немає"]
    lines_vac = [f"• {n} *({r})*" for n, r in on_vacation] or ["Немає"]
    lines_mis = [
        f"• сервер: **{x['server_nick']}** | текст: **{x['claimed_nick'] or '—'}**"
        for x in mismatches
    ] or ["Немає"]

    embed = {
        "title": f"[BCB-1] Відсіювання неактивних ({data.get('current_week', {}).get('period', '—')})",
        "color": 0xE74C3C if actionable else 0xF39C12,
        "fields": [
            {"name": f"Без відпустки ({len(actionable)})", "value": "\n".join(lines_act)[:1024], "inline": False},
            {"name": f"Підтверджена відпустка ({len(on_vacation)})", "value": "\n".join(lines_vac)[:1024], "inline": False},
            {"name": f"Розбіжність ніків — НЕ зараховано ({len(mismatches)})", "value": "\n".join(lines_mis)[:1024], "inline": False},
        ],
        "footer": {"text": f"Оновлено: {data.get('updated_at', '—')}"},
    }

    if webhook_url:
        req = urllib.request.Request(
            webhook_url,
            data=json.dumps({"embeds": [embed]}).encode("utf-8"),
            headers={"Content-Type": "application/json", "User-Agent": "BCB1-OfficerBot/1.0"},
        )
        urllib.request.urlopen(req, timeout=15)
        print("Звіт відправлено в офіцерський канал.")
    else:
        print(json.dumps(embed, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
