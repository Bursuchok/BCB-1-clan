import json
import os
import urllib.request
from datetime import datetime, timedelta, timezone

try:
    from zoneinfo import ZoneInfo
    KYIV_TZ = ZoneInfo("Europe/Kyiv")
except Exception:
    KYIV_TZ = timezone(timedelta(hours=2))

APP_ID = os.environ.get("WG_APP_ID", "")
REALM = (os.environ.get("WG_API_REALM") or "eu").strip().lower()
CLAN_TAG = "BCB-1"
API_BASE = f"https://api.wotblitz.{REALM}/wotb"


def atomic_write_json(path: str, payload: dict):
    tmp_path = f"{path}.tmp.{os.getpid()}"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    os.replace(tmp_path, path)


def fetch_json(url):
    with urllib.request.urlopen(url, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def get_monday_window(now_local):
    monday = (now_local - timedelta(days=now_local.weekday())).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    next_monday = monday + timedelta(days=7)
    key = monday.strftime("%Y-%m-%d")
    period = f"{monday.strftime('%d.%m')} – {next_monday.strftime('%d.%m.%Y')}"
    return key, period


def award_title_once_per_week(leaders_map, title_cycle, week_key, player, awarded_date_str):
    aid = str(player["account_id"])
    nick = player["nickname"]

    if title_cycle.get("week_key") != week_key:
        title_cycle["week_key"] = week_key
        title_cycle["awarded_ids"] = []

    awarded_ids = set(str(x) for x in title_cycle.get("awarded_ids", []))
    entry = leaders_map.get(aid, {"nickname": nick, "count": 0, "awarded_at": ""})
    entry["nickname"] = nick

    if aid not in awarded_ids:
        entry["count"] = int(entry.get("count", 0)) + 1
        entry["awarded_at"] = awarded_date_str
        awarded_ids.add(aid)
        title_cycle["awarded_ids"] = sorted(awarded_ids)
    elif not entry.get("awarded_at"):
        entry["awarded_at"] = awarded_date_str

    leaders_map[aid] = entry
    return entry


def build_clan_week_record(period, players):
    active_players = [p for p in players if int(p.get("weekly_battles", 0) or 0) > 0]
    total_battles = 0
    total_score = 0

    for p in active_players:
        wb = int(p.get("weekly_battles", 0) or 0)
        wd = int(p.get("weekly_dmg", 0) or 0)
        ww = int(p.get("weekly_wins", 0) or 0)
        total_battles += wb
        total_score += wb + wd + ww

    top_player = (
        max(active_players, key=lambda x: int(x.get("weekly_battles", 0) or 0))
        if active_players
        else None
    )

    return {
        "period": period or "—",
        "players_count": len(active_players),
        "total_score": total_score,
        "weekly_battles": total_battles,
        "best_player": top_player.get("nickname", "—") if top_player else "—",
    }


def main():
    if not APP_ID:
        print("WG_APP_ID не задано. Пропускаємо оновлення.")
        return

    now_local = datetime.now(KYIV_TZ)
    today_key = now_local.strftime("%Y-%m-%d")
    monday_key, period = get_monday_window(now_local)

    old_data = {}
    if os.path.exists("data.json"):
        with open("data.json", "r", encoding="utf-8") as f:
            old_data = json.load(f)

    custom_roles = old_data.get("custom_roles", {})
    afk_tracker = old_data.get("afk_tracker", {})
    baseline = old_data.get("week_baseline", {"monday_key": "", "snapshots": {}})
    prev_monday_key = baseline.get("monday_key", "")
    prev_snapshots = baseline.get("snapshots", {})
    last_check_battles = old_data.get("last_check_battles", {})
    last_week = old_data.get("last_week", {"period": "", "players": []})
    last_week_winner = old_data.get("last_week_winner", None)
    leaders_map = old_data.get("leaders", {})
    best_week = old_data.get("best_week", None)
    title_cycle = old_data.get("title_cycle", {"week_key": monday_key, "awarded_ids": []})
    title_meta = old_data.get("title_meta") or {"holder_id": "", "holder_nick": "", "awarded_at": ""}

    clan_search = fetch_json(f"{API_BASE}/clans/list/?application_id={APP_ID}&search={CLAN_TAG}")
    clan = next(
        (c for c in clan_search.get("data", []) if c.get("tag", "").upper() == CLAN_TAG.upper()),
        None,
    )
    if not clan:
        raise ValueError(f"Клан [{CLAN_TAG}] не знайдено")
    clan_id = clan["clan_id"]

    clan_info = fetch_json(
        f"{API_BASE}/clans/info/?application_id={APP_ID}&clan_id={clan_id}&extra=members"
    )
    members_raw = clan_info["data"][str(clan_id)]["members"]
    member_ids = [str(mid) for mid in members_raw.keys()]

    stats_map = {}
    for i in range(0, len(member_ids), 100):
        batch = ",".join(member_ids[i : i + 100])
        res = fetch_json(f"{API_BASE}/account/info/?application_id={APP_ID}&account_id={batch}")
        for aid, info in res.get("data", {}).items():
            if info:
                stats_map[str(aid)] = info

    is_new_week = bool(prev_monday_key and prev_monday_key != monday_key)

    if is_new_week:
        prev_current = old_data.get("current_week", {})
        prev_players = prev_current.get("players", [])
        if prev_players:
            prev_period = prev_current.get("period", prev_monday_key)
            last_week = {"period": prev_period, "players": prev_players}
            top_player = max(prev_players, key=lambda x: x.get("weekly_battles", 0))
            if top_player.get("weekly_battles", 0) > 0:
                entry = award_title_once_per_week(
                    leaders_map, title_cycle, prev_monday_key, top_player, today_key
                )
                last_week_winner = {
                    "account_id": str(top_player["account_id"]),
                    "nickname": top_player["nickname"],
                    "weekly_battles": top_player.get("weekly_battles", 0),
                    "awarded_at": entry["awarded_at"],
                }
                title_meta = {
                    "holder_id": str(top_player["account_id"]),
                    "holder_nick": top_player["nickname"],
                    "awarded_at": entry["awarded_at"],
                }

            candidate = build_clan_week_record(prev_period, prev_players)
            if candidate["total_score"] > 0 and (
                not best_week
                or int(candidate.get("total_score", 0)) > int(best_week.get("total_score", 0))
            ):
                best_week = candidate

        prev_snapshots = {}
        for _, tr in afk_tracker.items():
            tr["week_afk_days"] = 0

    for aid in member_ids:
        if aid not in prev_snapshots:
            info = stats_map.get(aid)
            if not info:
                continue
            all_s = info.get("statistics", {}).get("all", {})
            prev_snapshots[aid] = {
                "battles": all_s.get("battles", 0),
                "wins": all_s.get("wins", 0),
                "damage_dealt": all_s.get("damage_dealt", 0),
            }

    current_players = []
    members_list = []
    next_check_battles = {}

    for aid in member_ids:
        info = stats_map.get(aid)
        if not info:
            continue
        meta = members_raw.get(aid, {})
        all_s = info.get("statistics", {}).get("all", {})

        battles = int(all_s.get("battles", 0) or 0)
        wins = int(all_s.get("wins", 0) or 0)
        dmg = int(all_s.get("damage_dealt", 0) or 0)
        survived = int(all_s.get("survived_battles", 0) or 0)
        nick = info.get("nickname", aid)

        prev_seen = last_check_battles.get(aid)
        check_delta = max(0, battles - int(prev_seen)) if prev_seen is not None else 0
        next_check_battles[aid] = battles

        raw_role = (meta.get("role") or "").lower()
        api_role = meta.get("role_i18n") or meta.get("role", "")
        custom_role = custom_roles.get(aid, "").strip()
        role = custom_role or api_role
        role_key = custom_role.lower() if custom_role else raw_role

        if aid in leaders_map:
            leaders_map[aid]["nickname"] = nick

        tr = afk_tracker.get(aid)
        if not tr:
            tr = {
                "last_day_key": today_key,
                "last_battles_seen": battles,
                "week_afk_days": 0,
                "total_afk_days": 0,
            }
        elif tr.get("last_day_key") != today_key:
            if battles <= tr.get("last_battles_seen", battles):
                tr["week_afk_days"] = tr.get("week_afk_days", 0) + 1
                tr["total_afk_days"] = tr.get("total_afk_days", 0) + 1
            tr["last_battles_seen"] = battles
            tr["last_day_key"] = today_key
        afk_tracker[aid] = tr

        base = prev_snapshots.get(aid, {"battles": battles, "wins": wins, "damage_dealt": dmg})
        w_battles = max(0, battles - int(base.get("battles", battles)))
        w_wins = max(0, wins - int(base.get("wins", wins)))
        w_dmg = dmg - int(base.get("damage_dealt", dmg))

        week_afk = tr.get("week_afk_days", 0)
        total_afk = tr.get("total_afk_days", 0)

        current_players.append({
            "account_id": aid,
            "nickname": nick,
            "role": role,
            "role_key": role_key,
            "battles": battles,
            "wins": wins,
            "damage_dealt": dmg,
            "check_delta_battles": check_delta,
            "weekly_battles": w_battles,
            "weekly_wins": w_wins,
            "weekly_dmg": w_dmg,
            "week_afk_days": week_afk,
            "total_afk_days": total_afk,
        })

        members_list.append({
            "account_id": aid,
            "nickname": nick,
            "role": role,
            "role_key": role_key,
            "battles": battles,
            "wins": wins,
            "damage_dealt": dmg,
            "check_delta_battles": check_delta,
            "winrate": round((wins / battles * 100) if battles > 0 else 0.0, 2),
            "avg_dmg": round(dmg / battles) if battles > 0 else 0,
            "survival_rate": round((survived / battles * 100) if battles > 0 else 0.0, 1),
            "joined_at": meta.get("joined_at", 0),
            "last_battle_time": info.get("last_battle_time", 0),
            "leader_wins": int(leaders_map.get(aid, {}).get("count", 0) or 0),
            "week_afk_days": week_afk,
            "total_afk_days": total_afk,
        })

    current_players.sort(key=lambda x: x["weekly_battles"], reverse=True)
    members_list.sort(key=lambda x: x["battles"], reverse=True)

    if current_players and current_players[0].get("weekly_battles", 0) > 0:
        cur_top = current_players[0]
        cur_id = str(cur_top["account_id"])
        if title_meta.get("holder_id") != cur_id:
            entry = award_title_once_per_week(
                leaders_map, title_cycle, monday_key, cur_top, today_key
            )
            title_meta = {
                "holder_id": cur_id,
                "holder_nick": cur_top["nickname"],
                "awarded_at": entry["awarded_at"],
            }
            for m in members_list:
                if str(m["account_id"]) == cur_id:
                    m["leader_wins"] = int(entry.get("count", 0) or 0)

    live_record = build_clan_week_record(period, current_players)
    if live_record["total_score"] > 0 and (
        not best_week
        or int(live_record.get("total_score", 0)) > int(best_week.get("total_score", 0))
    ):
        best_week = live_record

    output = {
        "updated_at": now_local.strftime("%Y-%m-%d %H:%M (Kyiv)"),
        "update_interval_hours": 1,
        "custom_roles": custom_roles,
        "last_check_battles": next_check_battles,
        "afk_tracker": afk_tracker,
        "week_baseline": {
            "monday_key": monday_key,
            "snapshots": prev_snapshots,
        },
        "current_week": {
            "period": period,
            "players": current_players,
        },
        "last_week": last_week,
        "last_week_winner": last_week_winner,
        "best_week": best_week,
        "title_cycle": title_cycle,
        "title_meta": title_meta,
        "leaders": leaders_map,
        "members": members_list,
    }

    atomic_write_json("data.json", output)
    print(f"Оновлено {len(members_list)} учасників. Період: {period}")


if __name__ == "__main__":
    main()
