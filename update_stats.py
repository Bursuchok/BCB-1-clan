import json
import os
import urllib.request
from datetime import datetime, timezone

APP_ID = os.environ.get("WG_APP_ID", "")
CLAN_TAG = "BCB-1"
API_BASE = "https://api.wotblitz.eu/wotb"

def fetch_json(url):
    with urllib.request.urlopen(url) as resp:
        return json.loads(resp.read().decode("utf-8"))

def main():
    if not APP_ID:
        print("WG_APP_ID не задано. Пропускаємо оновлення.")
        return

    # 1. Знаходимо clan_id за тегом
    clan_search = fetch_json(f"{API_BASE}/clans/list/?application_id={APP_ID}&search={CLAN_TAG}")
    clans = clan_search.get("data", [])
    clan = next((c for c in clans if c.get("tag", "").upper() == CLAN_TAG.upper()), None)
    if not clan:
        raise ValueError(f"Клан [{CLAN_TAG}] не знайдено")
    clan_id = clan["clan_id"]

    # 2. Отримуємо список учасників клану
    clan_info = fetch_json(f"{API_BASE}/clans/info/?application_id={APP_ID}&clan_id={clan_id}&extra=members")
    members = clan_info["data"][str(clan_id)]["members"]
    member_ids = [str(m) for m in members.keys()]

    # 3. Завантажуємо попередні дані для розрахунку приросту
    prev_battles = {}
    if os.path.exists("data.json"):
        with open("data.json", "r", encoding="utf-8") as f:
            old = json.load(f)
            for p in old.get("players", []):
                prev_battles[p["nickname"]] = p["battles"]

    # 4. Отримуємо статистику гравців (пакетами по 100)
    players = []
    for i in range(0, len(member_ids), 100):
        batch = ",".join(member_ids[i:i+100])
        stats_data = fetch_json(f"{API_BASE}/account/info/?application_id={APP_ID}&account_id={batch}")
        for aid, info in stats_data.get("data", {}).items():
            if not info:
                continue
            nick = info["nickname"]
            role = members.get(aid, {}).get("role_i18n", "")
            all_stats = info.get("statistics", {}).get("all", {})
            battles = all_stats.get("battles", 0)
            wins = all_stats.get("wins", 0)
            dmg = all_stats.get("damage_dealt", 0)

            winrate = (wins / battles * 100) if battles > 0 else 0.0
            avg_dmg = round(dmg / battles) if battles > 0 else 0
            weekly_battles = max(0, battles - prev_battles.get(nick, battles))

            players.append({
                "nickname": nick,
                "role": role,
                "battles": battles,
                "weekly_battles": weekly_battles,
                "winrate": round(winrate, 2),
                "avg_dmg": avg_dmg
            })

    players.sort(key=lambda x: x["weekly_battles"], reverse=True)

    output = {
        "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "players": players
    }

    with open("data.json", "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)
    print(f"Оновлено статистику для {len(players)} гравців.")

if __name__ == "__main__":
    main()
