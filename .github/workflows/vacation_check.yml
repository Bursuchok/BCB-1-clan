name: Vacation Checker

on:
  schedule:
    - cron: "21 * * * *"
  workflow_dispatch:

concurrency:
  group: vacation-checker
  cancel-in-progress: false

permissions:
  contents: write

jobs:
  check-vacations:
    runs-on: ubuntu-latest
    steps:
      - name: Checkout repository
        uses: actions/checkout@v4

      - name: Wait for WG data update
        if: github.event_name == 'schedule'
        run: |
          python - <<'EOF'
          import json, subprocess, time

          def latest_stats_commit_epoch():
              try:
                  out = subprocess.check_output(
                      ["git", "log", "-n", "1", "--grep=Update clan stats", "--format=%ct", "--", "data.json"],
                      text=True,
                  ).strip()
                  return int(out) if out else 0
              except Exception:
                  return 0

          with open("data.json", encoding="utf-8") as f:
              before_data = json.load(f)
          before_updated = before_data.get("updated_at", "")
          before_commit = latest_stats_commit_epoch()

          deadline = time.time() + 600  # чекаємо до 10 хв на оновлення data.json
          while time.time() < deadline:
              subprocess.run(["git", "fetch", "origin", "main"], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
              try:
                  remote_json = subprocess.check_output(
                      ["git", "show", "origin/main:data.json"],
                      text=True,
                      encoding="utf-8",
                  )
                  remote_data = json.loads(remote_json)
                  remote_updated = remote_data.get("updated_at", "")
              except Exception:
                  remote_updated = before_updated

              remote_commit = 0
              try:
                  out = subprocess.check_output(
                      ["git", "log", "origin/main", "-n", "1", "--grep=Update clan stats", "--format=%ct", "--", "data.json"],
                      text=True,
                  ).strip()
                  remote_commit = int(out) if out else 0
              except Exception:
                  remote_commit = 0

              if remote_updated != before_updated or remote_commit > before_commit:
                  print(f"Отримано свіжі дані WG: {remote_updated}")
                  subprocess.run(["git", "pull", "--rebase", "--autostash", "origin", "main"], check=False)
                  break

              time.sleep(30)
          else:
              print("Таймаут очікування data.json — продовжуємо з поточною базою.")
          EOF

      - name: Set up Python
        uses: actions/setup-python@v5
        with:
          python-version: "3.11"

      - name: Run vacation check
        env:
          DISCORD_BOT_TOKEN: ${{ secrets.DISCORD_BOT_TOKEN }}
          DISCORD_GUILD_ID: ${{ secrets.DISCORD_GUILD_ID }}
          VACATION_CHANNEL_ID: ${{ secrets.VACATION_CHANNEL_ID }}
          VACATION_BOARD_CHANNEL_ID: ${{ secrets.VACATION_BOARD_CHANNEL_ID }}
          OFFICER_VACATION_WEBHOOK_URL: ${{ secrets.OFFICER_VACATION_WEBHOOK_URL }}
        run: python officer_vacation_check.py

      - name: Commit updated vacation state
        run: |
          git config user.name "github-actions[bot]"
          git config user.email "github-actions[bot]@users.noreply.github.com"
          git pull --rebase --autostash origin main || true
          git add vacation_state.json
          if ! git diff --quiet && ! git diff --staged --quiet; then
            git commit -m "Update vacation state"
            git push
          fi
