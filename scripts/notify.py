#!/usr/bin/env python3
"""讀今天的 deals.json，挑 5–8 則重點，用 Telegram 傳出去。

挑法：只挑今天能用的（已開始、沒過期），排序 = 今天截止 > 飲料店／餐廳 > 越快截止越前面。
需要環境變數 TG_TOKEN、TG_CHAT；DRY=1 只印不傳。
"""
import datetime as dt
import json
import os
import sys
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TZ = dt.timezone(dt.timedelta(hours=8))
SITE = os.environ.get("SITE_URL", "https://huang940818-art.github.io/daily-deals/")
FOOD = ("飲料店", "餐廳")


def pick(deals, today):
    live = []
    for d in deals:
        end = dt.date.fromisoformat(d["end"])
        if end < today or (d.get("start") and dt.date.fromisoformat(d["start"]) > today):
            continue
        left = (end - today).days
        live.append((0 if left == 0 else 1, 0 if d["category"] in FOOD else 1, left, d))
    live.sort(key=lambda x: x[:3])
    chosen = [x[3] for x in live[:8]]
    # 不到 5 則就有幾則給幾則，不硬湊
    return chosen, len(live)


def fmt(d, today):
    left = (dt.date.fromisoformat(d["end"]) - today).days
    when = "今天截止" if left == 0 else "明天截止" if left == 1 else f"{int(d['end'][5:7])}/{int(d['end'][8:10])} 截止"
    area = "全台" if "全台" in d["regions"] else (d.get("place") or "、".join(d["regions"]))
    line = f"【{d['tag']}】{d['merchant']}：{d['deal']}\n{when}・{area}"
    if d.get("code"):
        line += f"・碼 {d['code']}"
    return line


def main():
    data = json.load(open(os.path.join(ROOT, "docs", "data", "deals.json"), encoding="utf-8"))
    today = dt.datetime.now(TZ).date()
    chosen, total = pick(data["deals"], today)
    if not chosen:
        msg = f"今天沒有整理到可用的優惠。\n{SITE}"
    else:
        ending = sum(1 for d in data["deals"] if d["end"] == today.isoformat() and not (d.get("start") and d["start"] > today.isoformat()))
        head = f"今日優惠 {today.month}/{today.day}：共 {total} 個，{ending} 個今天截止\n挑 {len(chosen)} 則重點："
        msg = head + "\n\n" + "\n\n".join(fmt(d, today) for d in chosen) + f"\n\n全部看這裡 {SITE}"
    if os.environ.get("DRY"):
        print(msg)
        return
    token, chat = (os.environ.get("TG_TOKEN") or "").strip(), (os.environ.get("TG_CHAT") or "").strip()
    if not token or not chat:
        print("沒有 TG_TOKEN／TG_CHAT，不傳", file=sys.stderr)
        sys.exit(1)
    body = urllib.parse.urlencode({"chat_id": chat, "text": msg, "disable_web_page_preview": "true"}).encode()
    with urllib.request.urlopen(f"https://api.telegram.org/bot{token}/sendMessage", data=body, timeout=30) as r:
        ok = json.load(r).get("ok")
    print("已傳" if ok else "傳送失敗")
    if not ok:
        sys.exit(1)


if __name__ == "__main__":
    main()
