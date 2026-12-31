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
            echo "changed=false" >> "$GITHUB_OUTPUT"
          else
            git commit -m "Update clan stats"
            git push
            echo "changed=true" >> "$GITHUB_OUTPUT"
          fi

      - name: Notify Discord & Telegram on change
        if: steps.check_diff.outputs.changed == 'true'
        env:
          DISCORD_WEBHOOK_URL: ${{ secrets.DISCORD_WEBHOOK_URL }}
          TG_BOT_TOKEN: ${{ secrets.TG_BOT_TOKEN }}
          TG_CHAT_ID: ${{ secrets.TG_CHAT_ID }}
        run: |
          python - <<'EOF'
          import json, os, urllib.request

          with open("data.json", encoding="utf-8") as f:
              data = json.load(f)

          top = (data.get("current_week", {}).get("players") or [{}])[0]
          best = data.get("best_week") or {}
          text = (
              f"[BCB-1] Оновлено статистику ({data.get('updated_at', '')})\n"
              f"Лідер тижня: {top.get('nickname', '—')} (+{top.get('weekly_battles', 0)} боїв)\n"
              f"Найкращий тиждень: {best.get('nickname', '—')} — +{best.get('weekly_battles', 0)} боїв ({best.get('period', '—')})"
          )

          wh = os.environ.get("DISCORD_WEBHOOK_URL")
          if wh:
              req = urllib.request.Request(
                  wh,
                  data=json.dumps({"content": text}).encode("utf-8"),
                  headers={"Content-Type": "application/json"},
              )
              urllib.request.urlopen(req, timeout=15)

          tg_token, tg_chat = os.environ.get("TG_BOT_TOKEN"), os.environ.get("TG_CHAT_ID")
          if tg_token and tg_chat:
              url = f"https://api.telegram.org/bot{tg_token}/sendMessage"
              req = urllib.request.Request(
                  url,
                  data=json.dumps({"chat_id": tg_chat, "text": text}).encode("utf-8"),
                  headers={"Content-Type": "application/json"},
              )
              urllib.request.urlopen(req, timeout=15)
          EOF
