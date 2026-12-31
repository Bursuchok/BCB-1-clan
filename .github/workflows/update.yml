name: Update Clan Stats

on:
  schedule:
    - cron: '1 22,1,4,7,10,13,16,19 * * *'
  workflow_dispatch:

permissions:
  contents: write

jobs:
  update:
    runs-on: ubuntu-latest
    steps:
      - name: Checkout repository
        uses: actions/checkout@v4

      - name: Set up Python
        uses: actions/setup-python@v5
        with:
          python-version: '3.11'

      - name: Run update script
        env:
          WG_APP_ID: ${{ secrets.WG_APP_ID }}
        run: python update_stats.py

      - name: Commit and push updated data
        id: check_diff
        run: |
          git config user.name "github-actions[bot]"
          git config user.email "github-actions[bot]@users.noreply.github.com"
          git add data.json
          if git diff --quiet && git diff --staged --quiet; then
            echo "data_changed=false" >> "$GITHUB_OUTPUT"
          else
            git commit -m "Update clan stats"
            git push
            echo "data_changed=true" >> "$GITHUB_OUTPUT"
          fi

      - name: Check if week summary changed
        id: week_check
        if: steps.check_diff.outputs.data_changed == 'true'
        run: |
          python - <<'EOF'
          import hashlib, json, os, subprocess

          def last_week_sig(path):
              try:
                  with open(path, encoding="utf-8") as f:
                      d = json.load(f)
              except Exception:
                  return ""
              payload = {
                  "last_week": d.get("last_week"),
                  "last_week_winner": d.get("last_week_winner"),
              }
              return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()

          new_sig = last_week_sig("data.json")
          old_sig = ""
          try:
              prev_json = subprocess.check_output(["git", "show", "HEAD~1:data.json"], text=True, encoding="utf-8")
              prev_data = json.loads(prev_json)
              payload = {
                  "last_week": prev_data.get("last_week"),
                  "last_week_winner": prev_data.get("last_week_winner"),
              }
              old_sig = hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
          except Exception:
              old_sig = ""

          week_changed = bool(new_sig and new_sig != old_sig)
          with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
              out.write(f"week_changed={'true' if week_changed else 'false'}\n")
          EOF

      - name: Send weekly summary to Discord
        if: steps.week_check.outputs.week_changed == 'true' && secrets.DISCORD_WEBHOOK_URL != ''
        env:
          DISCORD_WEBHOOK_URL: ${{ secrets.DISCORD_WEBHOOK_URL }}
          SITE_URL: "https://bursuchok.github.io/BCB-1-clan/"
        run: |
          python - <<'EOF'
          import json, os, urllib.request

          with open("data.json", encoding="utf-8") as f:
              data = json.load(f)

          lw = data.get("last_week") or {}
          period = lw.get("period") or "Минулий тиждень"
          players = lw.get("players") or []
          winner = data.get("last_week_winner") or {}
          best = data.get("best_week") or {}
          site_url = os.environ.get("SITE_URL", "").strip()

          sorted_players = sorted(players, key=lambda x: x.get("weekly_battles", 0), reverse=True)
          lines = []
          for idx, p in enumerate(sorted_players[:10], start=1):
              nick = p.get("nickname", "—")
              wb = int(p.get("weekly_battles", 0) or 0)
              wd = int(p.get("weekly_dmg", 0) or 0)
              ww = int(p.get("weekly_wins", 0) or 0)
              afk_w = int(p.get("week_afk_days", 0) or 0)
              afk_t = int(p.get("total_afk_days", 0) or 0)
              lines.append(
                  f"**{idx}. {nick}** — `+{wb}` боїв | `{wd:+,}` урону | `+{ww}` перем. | АФК: `{afk_w}`/`{afk_t}`"
              )

          winner_nick = winner.get("nickname") or (sorted_players[0].get("nickname") if sorted_players else "—")
          winner_battles = winner.get("weekly_battles", sorted_players[0].get("weekly_battles", 0) if sorted_players else 0)
          is_record = bool(best.get("period") == period and best.get("nickname") == winner_nick)

          description = (
              f"🏆 **Титул найкращого тижня:** **{winner_nick}** (`+{winner_battles}` боїв)"
              + (" *(новий рекорд клану!)*" if is_record else "")
          )
          if site_url:
              description += f"\n🔗 [Більше інформації на сайті]({site_url})"

          embed = {
              "title": f"[BCB-1] Підсумки тижня ({period})",
              "description": description,
              "color": 0xF39C12,
              "fields": [
                  {
                      "name": "Результати тижня",
                      "value": ("\n".join(lines)[:1024] if lines else "Немає даних"),
                      "inline": False,
                  }
              ],
              "footer": {"text": f"Оновлено: {data.get('updated_at', '—')}"},
          }

          req = urllib.request.Request(
              os.environ["DISCORD_WEBHOOK_URL"],
              data=json.dumps({"embeds": [embed]}).encode("utf-8"),
              headers={"Content-Type": "application/json", "User-Agent": "BCB1-Tracker/1.0"},
          )
          urllib.request.urlopen(req, timeout=15)
          EOF
