#!/bin/zsh
# GitHub Actions 還沒開通前的替代：每天 08:05 在 Mac 上更新優惠、推上 Pages，8:30 用小飛機傳重點。
# Actions 開通後要卸掉：launchctl bootout gui/$(id -u)/com.lily.daily-deals
set -e
export PATH=/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin
cd ~/專案/每日優惠
LOG=~/專案/每日優惠/ops/本機更新.log
exec >> $LOG 2>&1
echo "==== $(date '+%F %T')"
export GEMINI_KEY=$(cat ~/.config/gemini-free/key) NUMES_KEY=$(cat ~/.config/numes.key) PYTHONUNBUFFERED=1
git pull -q --rebase || true
python3 scripts/collect.py || echo "收集失敗，用舊資料"
git add data docs/data
git diff --cached --quiet || git commit -q -m "更新優惠 $(date '+%m/%d %H:%M')"
git push -q || echo "推送失敗"
target=$(date -j -f '%H:%M' 08:30 +%s); now=$(date +%s)
[ $now -lt $target ] && sleep $((target-now))
# 超過 11 點才醒來就不補傳，免得半天後才收到「今日重點」
[ $(date +%H) -ge 11 ] && { echo "太晚了不傳"; exit 0; }
sleep 60  # 等 Pages 生效
export TG_TOKEN=$(cat ~/.claude-pet/telegram_token) TG_CHAT=$(python3 -c "import json;print(json.load(open('$HOME/.claude-pet/config.json'))['telegram']['chatId'])")
python3 scripts/notify.py
