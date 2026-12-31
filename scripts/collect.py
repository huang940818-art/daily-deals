#!/usr/bin/env python3
"""每天收集台灣優惠：抓 PTT 省錢板，請模型把文章整理成欄位，再用原文逐項核對，對不上就丟掉。

只用標準函式庫，GitHub Actions 和本機都能直接跑。
輸出：docs/data/deals.json（網頁讀的）、data/cache.json（每篇文章只整理一次）。
"""
import datetime as dt
import html
import json
import os
import re
import sys
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE_PATH = os.path.join(ROOT, "data", "cache.json")
OUT_PATH = os.path.join(ROOT, "docs", "data", "deals.json")
TZ = dt.timezone(dt.timedelta(hours=8))
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131 Safari/537.36"
LOOKBACK_DAYS = int(os.environ.get("LOOKBACK_DAYS", "10"))
MAX_EXTRACT = int(os.environ.get("MAX_EXTRACT", "400"))  # 一次最多整理幾篇，防止模型卡住跑太久

CATEGORIES = ["飲料店", "餐廳", "超商", "網購", "信用卡支付", "量販百貨", "生活旅遊"]
REGIONS = ["北部", "中部", "南部", "東部", "離島"]
DEAD_WORDS = ["額滿", "已結束", "結束", "售完", "完售", "搶完", "已截止", "領完", "兌換完", "停止", "取消"]
WEEK = "一二三四五六日"


def now():
    return dt.datetime.now(TZ)


def get(url, tries=3):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Cookie": "over18=1"})
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.read().decode("utf-8", "replace")
        except Exception as e:
            if i == tries - 1:
                print("抓不到", url, e, file=sys.stderr)
                return None
            time.sleep(2 + i * 3)


# ---------- PTT ----------
PTT = "https://www.ptt.cc"


def list_ptt_posts():
    """回傳 [{url,title,ts}]，往前翻到 LOOKBACK_DAYS 天前為止。"""
    posts, url = [], PTT + "/bbs/Lifeismoney/index.html"
    cutoff = now().timestamp() - LOOKBACK_DAYS * 86400
    for _ in range(40):
        page = get(url)
        if not page:
            break
        # 置底文在 r-list-sep 之後，跳過
        body = page.split('<div class="r-list-sep"></div>')[0]
        oldest = None
        for m in re.finditer(r'<div class="title">\s*<a href="(/bbs/Lifeismoney/M\.(\d+)\.A\.[0-9A-F]+\.html)">([^<]+)</a>', body):
            ts = int(m.group(2))
            oldest = ts if oldest is None else min(oldest, ts)
            if ts >= cutoff:
                posts.append({"url": PTT + m.group(1), "title": html.unescape(m.group(3)).strip(), "ts": ts})
        prev = re.search(r'href="(/bbs/Lifeismoney/index\d+\.html)">&lsaquo;', page)
        if not prev or (oldest is not None and oldest < cutoff):
            break
        url = PTT + prev.group(1)
        time.sleep(0.6)
    return posts


def wanted_title(t):
    if not t.startswith("[情報]"):
        return False  # Re:、Fw:、公告、集中文、問題都不要
    return not any(w in t for w in DEAD_WORDS)


def ptt_text(page):
    m = re.search(r'<div id="main-content" class="bbs-screen bbs-content">(.*?)<span class="f2">※ 發信站', page, re.S)
    if not m:
        return None
    raw = m.group(1)
    raw = re.sub(r'<div class="article-metaline.*?</div>\s*</div>', "", raw, flags=re.S)
    raw = re.sub(r'<div class="article-metaline-right.*?</div>\s*</div>', "", raw, flags=re.S)
    links = re.findall(r'<a href="(https?://[^"]+)"', raw)
    text = html.unescape(re.sub(r"<[^>]+>", "", raw))
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    pushes = [html.unescape(p).lstrip(": ").strip() for p in re.findall(r'push-content">([^<]*)', page)]
    return text[:3500], links, pushes


# ---------- 模型 ----------
def llm_backends():
    b = [("https://api.apisfreellm.com/v1", "free", "free-ai")]
    if os.environ.get("GEMINI_KEY"):
        b.append(("https://generativelanguage.googleapis.com/v1beta/openai", os.environ["GEMINI_KEY"].strip(), "gemini-3.8-flash"))
    if os.environ.get("NUMES_KEY"):
        for m in ["z-ai/glm-5.3:free", "deepseek/deepseek-v4.1-flash:free", "z-ai/glm-5.3-flash:free"]:
            b.append(("https://api.numes.ai/api/v1", os.environ["NUMES_KEY"].strip(), m))
    return b


def _call(base, key, model, prompt):
    body = json.dumps({"model": model, "temperature": 0, "max_tokens": 1500,
                       "messages": [{"role": "user", "content": prompt}]}).encode()
    req = urllib.request.Request(base + "/chat/completions", data=body, headers={
        "Authorization": "Bearer " + key, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=100) as r:
        out = json.load(r)["choices"][0]["message"]["content"] or ""
    m = re.search(r"\{.*\}", out, re.S)
    if not m:
        raise ValueError("沒有 JSON")
    return json.loads(m.group(0))


def ask(prompt):
    """依序試每個免費模型；全部滿載就等一下再輪，最多四輪。"""
    for wait in (0, 20, 60, 120):
        time.sleep(wait)
        for base, key, model in llm_backends():
            try:
                return _call(base, key, model, prompt), model
            except Exception as e:
                print(f"  {model} 失敗：{e}", file=sys.stderr)
    return None, None


def calendar_hint(day):
    lines = []
    for i in range(-7, 22):
        d = day + dt.timedelta(days=i)
        lines.append(f"{d:%Y-%m-%d}(週{WEEK[d.weekday()]})")
    return "、".join(lines)


PROMPT = """你是優惠資料整理員。下面是一篇 PTT 省錢板文章，發文時間 {posted}（週{wd}）。
日曆對照：{cal}

請找出文章裡「一般人可以去用的優惠」，整理成 JSON。規則：
- 抽獎、集點換贈品、徵求、心得、新聞評論、油價調整公告、只限特定公司員工的，不算優惠，回 {{"deals": []}}。
- 每個欄位都只能用文章裡寫的東西，文章沒寫就填空字串，不准猜、不准補。
- end 是優惠最後一天（YYYY-MM-DD）。文章寫「今天」「本週五」「月底」這種相對日期，用發文日和日曆換算。完全沒寫截止日就填空字串。
- end_evidence：從文章原文「一字不差」複製出能看出截止日的那一小段（10~40 字）。沒有就空字串。
- start 是開始日，沒寫就填空字串（代表已經開始）。
- merchant：商家或品牌名稱，要跟文章寫的一樣（例：星巴克、7-11、蝦皮、全聯）。
- deal：優惠內容，30 字內，用文章的說法，數字照抄。
- tag：大號折扣標籤，8 字內，只放折扣本身（不要放「輸入」「特賣會」這種字），例「買一送一」「第二杯半價」「5折」「$9」「免費」「折$100」「回饋10%」，數字照抄。
- category 從這幾個選一個：飲料店（手搖飲、咖啡連鎖）、餐廳（速食、連鎖餐廳、外送平台）、超商、網購（蝦皮、momo、PChome 等電商）、信用卡支付（信用卡、行動支付、點數）、量販百貨（全聯、家樂福、好市多、百貨、藥妝）、生活旅遊（交通、景點、住宿、娛樂、App 服務、其他）。
- region：全台通用或線上就填 "全台"；只限某些地方就從 北部、中部、南部、東部、離島 選（北部=基隆台北新北桃園新竹，中部=苗栗台中彰化南投雲林，南部=嘉義台南高雄屏東，東部=宜蘭花蓮台東，離島=澎湖金門馬祖綠島蘭嶼小琉球），可以多個，用陣列。
- place：文章寫的地點（例「高雄」「台北捷運」），全台就空字串。
- code：優惠碼／折扣碼原文，沒有就空字串。
- link：文章裡的活動官方網址（不要圖片網址），沒有就空字串。
一篇文章可以有好幾個優惠。

只回 JSON，格式：
{{"deals":[{{"merchant":"","deal":"","tag":"","category":"","start":"","end":"","end_evidence":"","region":["全台"],"place":"","code":"","link":""}}]}}

標題：{title}
內文：
{text}
"""


def norm(s):
    return re.sub(r"\s+", "", s or "").lower()


def nums(s):
    return re.findall(r"\d+(?:\.\d+)?", s or "")


DEADLINE_WORDS = re.compile(r"\d{1,4}\s*[/月.\-]\s*\d{1,2}|\d{1,2}\s*[日號]|今[天日晚]|明[天日]|本[週周]|[週周禮拜][一二三四五六日末天]|月底|年底|截止|為止|期限|到期|止|當天|當日|限時|只到")
CAT_HINTS = [  # 名稱看得出分類的，直接校正模型的分類
    ("生活旅遊", r"Apple ?(Music|TV|Arcade)|Spotify|KKBOX|YouTube|Netflix|Disney\+|HBO|friDay影音|Steam"),
    ("飲料店", r"星巴克|路易莎|cama|85度C|50嵐|清心|迷客夏|可不可|CoCo|都可|麻古|大苑子|五桐號|得正|再睡5分鐘|鶴茶樓|萬波|龜記|茶湯會|春水堂|一沐日|珍煮丹|老賴|八曜|(?<![a-z])TEA(?![a-z])|手搖|咖啡"),
    ("餐廳", r"foodpanda|熊貓|Uber ?Eats|麥當勞|肯德基|摩斯|漢堡王|必勝客|達美樂|拿坡里|頂呱呱|吉野家|Subway|丹丹|爭鮮|藏壽司|壽司郎|王品|瓦城|鼎泰豐|福勝亭|八方雲集|四海遊龍"),
    ("超商", r"^(7-11|7-ELEVEN|統一超商|全家|萊爾富|OK超商|OKmart)"),
    ("網購", r"蝦皮|momo|PChome|酷澎|Coupang|Yahoo購物|博客來|露天"),
    ("量販百貨", r"全聯|家樂福|好市多|Costco|大全聯|愛買|IKEA|寶雅|屈臣氏|康是美|百貨|SOGO|新光三越|遠百|大買家"),
]


TAG_OK = re.compile(r"\d|送|折|免費|半價|特價|回饋|抵|現賺|加碼|優惠|元|\$|起")
TAG_PATTERNS = [r"買\d*送\d*|買一送一", r"第二(杯|件|份)\S{0,3}(半價|\d+元)", r"\d+(\.\d+)?折",
                r"(折|現折|折抵)\$?\d+", r"\$\d+", r"\d+元", r"回饋\d+%?", r"免費"]


def clean_tag(tag, ctx, deal=""):
    tag = re.sub(r"[，。、！!？?：:；;「」（）()\s]+$", "", tag.strip())[:10]
    if tag and TAG_OK.search(tag) and "輸入" not in tag:
        return tag
    for pat in TAG_PATTERNS:
        m = re.search(pat, ctx)
        if m:
            return m.group(0)[:10]
    short = tag or deal
    if short and len(short) <= 6 and "輸入" not in short:
        return short  # 例「康康五」「限時殺」：活動名本身就是招牌
    return "優惠"


def validate(d, title, text, links, posted):
    """逐項對原文。回傳 (乾淨的優惠, 被丟的理由)。"""
    src = norm(title + "\n" + text)
    raw = title + "\n" + text
    merchant = (d.get("merchant") or "").strip()
    if not merchant or norm(merchant) not in src:
        return None, f"商家不在原文：{merchant}"
    end = (d.get("end") or "").strip()
    try:
        end_d = dt.date.fromisoformat(end)
    except ValueError:
        return None, "沒有截止日"
    ev = (d.get("end_evidence") or "").strip()
    if not ev or norm(ev) not in src:
        return None, f"截止日證據對不上：{ev}"
    if not DEADLINE_WORDS.search(ev):
        return None, f"證據裡看不出日期：{ev}"
    start = (d.get("start") or "").strip()
    start_d = None
    if start:
        try:
            start_d = dt.date.fromisoformat(start)
        except ValueError:
            start = ""
    pd = posted.date()
    if end_d < pd - dt.timedelta(days=1) or end_d > pd + dt.timedelta(days=200):
        return None, f"截止日不合理：{end}"
    if start_d and start_d > end_d:
        return None, "開始比截止晚"
    deal = (d.get("deal") or "").strip()[:40]
    tag = clean_tag(d.get("tag") or "", deal + " " + title, deal)
    for n in nums(deal) + nums(tag):
        if n not in raw and n.lstrip("0") not in raw:
            return None, f"數字 {n} 不在原文"
    if not deal:
        return None, "沒有優惠內容"
    code = (d.get("code") or "").strip()
    if code and code not in raw:
        code = ""
    link = (d.get("link") or "").strip()
    if link and link not in links and link not in raw:
        link = ""
    if link and not re.match(r"(https?://)?[\w.-]+\.[a-z]{2,}(/|$)", link, re.I):
        link = ""
    if re.search(r"\.(jpe?g|png|gif|webp)(\?|$)", link, re.I) or re.search(r"imgur|mopix|verb\.tw|ibb\.co|ppt\.cc/.+@", link):
        link = ""
    cat = d.get("category") or ""
    cat = next((c for c in CATEGORIES if c in cat), "生活旅遊")
    for c, pat in CAT_HINTS:
        if re.search(pat, merchant, re.I):
            cat = c
            break
    if link and not link.startswith("http"):
        link = "https://" + link
    reg = d.get("region") or ["全台"]
    if isinstance(reg, str):
        reg = [reg]
    reg = [r for r in reg if r in REGIONS]
    return {
        "merchant": merchant[:20], "deal": deal, "tag": tag, "category": cat, "end_evidence": ev,
        "start": start if start_d and start_d > pd else "", "end": end,
        "regions": reg or ["全台"], "place": (d.get("place") or "").strip()[:16] if reg else "",
        "code": code[:40], "link": link,
    }, None


def extract(post, cache):
    page = get(post["url"])
    if not page:
        return None
    got = ptt_text(page)
    if not got:
        return None
    text, links, pushes = got
    posted = dt.datetime.fromtimestamp(post["ts"], TZ)
    prompt = PROMPT.format(posted=f"{posted:%Y-%m-%d %H:%M}", wd=WEEK[posted.weekday()],
                           cal=calendar_hint(posted.date()), title=post["title"], text=text)
    data, model = ask(prompt)
    if data is None:
        return None
    raw_deals = [d for d in (data.get("deals") or [])[:6] if isinstance(d, dict)]
    good, dropped = check_all(raw_deals, post["title"], text, links, post["ts"])
    # 推文裡有人說沒了／結束，就整篇不要
    tail = " ".join(pushes[-15:])
    dead_push = sum(tail.count(w) for w in ["沒了", "結束了", "額滿", "領完", "已截止", "搶完"]) >= 2
    return {"title": post["title"], "ts": post["ts"], "model": model, "raw": raw_deals,
            "text": text, "links": links, "deals": good, "dropped": dropped,
            "dead_push": dead_push, "checked": int(time.time())}


def check_all(raw_deals, title, text, links, ts):
    posted = dt.datetime.fromtimestamp(ts, TZ)
    good, dropped = [], []
    for d in raw_deals:
        v, why = validate(d, title, text, links, posted)
        (good.append(v) if v else dropped.append(why))
    return good, dropped


def main():
    cache = {}
    if os.path.exists(CACHE_PATH):
        cache = json.load(open(CACHE_PATH, encoding="utf-8"))
    posts = list_ptt_posts()
    print(f"省錢板近 {LOOKBACK_DAYS} 天文章：{len(posts)} 篇")
    todo = []
    for p in posts:
        if not wanted_title(p["title"]):
            continue
        c = cache.get(p["url"])
        if c and c.get("title") == p["title"] and "raw" in c:
            continue
        todo.append(p)
    print(f"要整理：{len(todo)} 篇")
    done = 0
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(int(os.environ.get("WORKERS", "2"))) as ex:
        for p, r in zip(todo[:MAX_EXTRACT], ex.map(lambda p: extract(p, cache), todo[:MAX_EXTRACT])):
            if r is None:
                print("  跳過（之後再試）", p["title"])
                continue
            cache[p["url"]] = r
            done += 1
            print(f"  [{r['model']}] {p['title']} → {len(r['deals'])} 則" + (f"（丟 {len(r['dropped'])}）" if r["dropped"] else ""))
            if done % 10 == 0:
                save(cache)

    # 清掉太舊的快取
    old = now().timestamp() - 60 * 86400
    cache = {k: v for k, v in cache.items() if v.get("ts", 0) >= old}
    save(cache)
    build(cache, {p["url"]: p["title"] for p in posts})


def save(cache):
    os.makedirs(os.path.dirname(CACHE_PATH), exist_ok=True)
    with open(CACHE_PATH, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False, indent=0, sort_keys=True)


def build(cache, live_titles):
    today = now().date()
    out, seen = [], set()
    for url, c in cache.items():
        title = live_titles.get(url, c["title"])
        if not wanted_title(title) or c.get("dead_push"):
            continue
        if "raw" in c:
            c["deals"], c["dropped"] = check_all(c["raw"], c["title"], c["text"], c["links"], c["ts"])
        for i, d in enumerate(c["deals"]):
            if dt.date.fromisoformat(d["end"]) < today:
                continue
            key = (norm(d["merchant"]), norm(d["deal"]), d["end"])
            if key in seen:
                continue
            seen.add(key)
            d = {k: v for k, v in d.items() if k != "end_evidence"}
            out.append(dict(d, id=f"{url.rsplit('/', 1)[1][2:12]}-{i}", source=url,
                            source_name="PTT 省錢板", source_title=title, posted=c["ts"]))
    out.sort(key=lambda d: (d["end"], CATEGORIES.index(d["category"])))
    os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)
    with open(OUT_PATH, "w", encoding="utf-8") as f:
        json.dump({"updated": now().isoformat(timespec="minutes"), "count": len(out), "deals": out},
                  f, ensure_ascii=False, indent=1)
    print(f"輸出 {len(out)} 則優惠 → {OUT_PATH}")


if __name__ == "__main__":
    main()
