#!/usr/bin/env python3
"""
Разовый поиск: самые просматриваемые Shorts в формате «только текст на ровном фоне»
за последние несколько лет, без привязки к теме, только европейские языки.

Как работает:
  1. За каждый период (по умолчанию каждый из 5 последних лет) и каждую страну YouTube отдаёт
     самые просматриваемые короткие ролики по запросу (по умолчанию «#shorts»).
  2. Остаются ролики до MAX_DUR секунд, без арабской, индийской и азиатской письменности и языков.
  3. По превью проверяется, что фон ровный (признак текстовой карточки).
  4. Топ по просмотрам уходит в Telegram и в report-alltime.html.

Важно: YouTube не умеет искать «по формату», поэтому это выборка. Она показывает самые
просматриваемые карточки среди найденных, а не все карточки на свете.

Переменные окружения (всё, кроме YT_API_KEY, необязательно):
  YT_API_KEY     ключ YouTube Data API
  YEARS          сколько лет назад заглядывать (5)
  SLICES         на сколько периодов делить год (1; 2 = полугодия, дороже и подробнее)
  REGIONS        страны через запятую (US,GB,DE,FR,ES,IT,PL,UA)
  PAGES          сколько страниц (по 50) брать на период и страну (1)
  QUERY          поисковая фраза или несколько через | («#shorts»); «*» = пустой запрос
  MAX_DUR        макс. длина ролика, сек (25)
  MIN_VIEWS      мин. просмотров (300000)
  CARD_FLAT      порог ровности фона 0..1 (0.70)
  TOP            сколько роликов показать (10)
  MAX_UNITS      предохранитель по лимиту YouTube (6000)
  TG_TOKEN, TG_CHAT_ID  для отправки в Telegram
"""
import html
import io
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

API_KEY = os.environ.get("YT_API_KEY", "")
YEARS = int(os.environ.get("YEARS", "5"))
SLICES = int(os.environ.get("SLICES", "1"))
REGIONS = [r.strip().upper() for r in os.environ.get("REGIONS", "US,GB,DE,FR,ES,IT,PL,UA").split(",") if r.strip()]
PAGES = int(os.environ.get("PAGES", "1"))
QUERIES = [("" if q.strip() == "*" else q.strip()) for q in os.environ.get("QUERY", "#shorts").split("|")]
MAX_DUR = int(os.environ.get("MAX_DUR", "25"))
MIN_VIEWS = int(os.environ.get("MIN_VIEWS", "300000"))
CARD_FLAT = float(os.environ.get("CARD_FLAT", "0.70"))
TOP = int(os.environ.get("TOP", "10"))
MAX_UNITS = int(os.environ.get("MAX_UNITS", "6000"))

LANG_BY_REGION = {"US": "en", "GB": "en", "DE": "de", "FR": "fr", "ES": "es", "IT": "it", "PL": "pl",
                  "UA": "uk", "PT": "pt", "CZ": "cs", "SK": "sk", "RO": "ro", "BG": "bg", "RS": "sr",
                  "HR": "hr", "GR": "el", "NL": "nl", "SE": "sv", "BR": "pt", "MX": "es", "AR": "es"}
BLOCKED = re.compile(
    "[\u0590-\u05FF\u0600-\u06FF\u0750-\u077F\uFB1D-\uFDFF\uFE70-\uFEFF"
    "\u0900-\u0DFF\u0E00-\u0EFF\u0F00-\u109F\u1780-\u17FF"
    "\u3040-\u30FF\u3400-\u4DBF\u4E00-\u9FFF\uAC00-\uD7AF]")
BLOCK_LANGS = set("ar,fa,ur,he,hi,bn,ta,te,ml,kn,mr,gu,pa,ne,si,th,lo,my,km,vi,id,ms,tl,fil,zh,ja,ko,tr,az,uz,kk".split(","))
API = "https://www.googleapis.com/youtube/v3/"


def call(endpoint, **params):
    params = {k: v for k, v in params.items() if v not in ("", None)}
    params["key"] = API_KEY
    url = API + endpoint + "?" + urlencode(params)
    try:
        with urlopen(url, timeout=30) as r:
            return json.load(r)
    except HTTPError as e:
        sys.exit(f"Ошибка YouTube API {e.code}: {e.read().decode('utf-8', 'ignore')[:400]}")


def iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def seconds(d):
    m = re.fullmatch(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", d or "")
    if not m:
        return 10**6
    h, mi, s = (int(x or 0) for x in m.groups())
    return h * 3600 + mi * 60 + s


def flatness(url):
    try:
        from PIL import Image
    except ImportError:
        sys.exit("Нужен Pillow: pip install pillow")
    try:
        with urlopen(url, timeout=20) as r:
            im = Image.open(io.BytesIO(r.read())).convert("RGB")
    except Exception:
        return None
    w, h = im.size
    im = im.crop((int(w * 0.30), int(h * 0.08), int(w * 0.70), int(h * 0.92))).resize((60, 100))
    counts = {}
    for r_, g_, b_ in im.getdata():
        k = (r_ * 3 // 256, g_ * 3 // 256, b_ * 3 // 256)
        counts[k] = counts.get(k, 0) + 1
    return sum(sorted(counts.values(), reverse=True)[:2]) / (60 * 100)


def windows(now):
    n = YEARS * SLICES
    step = timedelta(days=365 / SLICES)
    out = []
    for i in range(n):
        end = now - step * i
        out.append((end - step, end))
    return out


def n_fmt(x):
    return f"{x:,}".replace(",", " ")


def main():
    if not API_KEY:
        sys.exit("Задай переменную YT_API_KEY")
    now = datetime.now(timezone.utc)
    wins = windows(now)
    searches = len(wins) * len(REGIONS) * PAGES * len(QUERIES)
    units = searches * 100
    print(f"Периодов {len(wins)}, стран {len(REGIONS)}, страниц {PAGES}, запросов {len(QUERIES)}: "
          f"поисков {searches}, примерно {units} единиц лимита", flush=True)
    if units > MAX_UNITS:
        sys.exit(f"Слишком дорого ({units} > {MAX_UNITS}). Уменьши REGIONS, YEARS или PAGES, "
                 f"либо подними MAX_UNITS.")

    ids = {}
    for (start, end) in wins:
        for region in REGIONS:
            for q in QUERIES:
                token = None
                for _ in range(PAGES):
                    data = call("search", part="id", q=q, type="video", videoDuration="short",
                                order="viewCount", publishedAfter=iso(start), publishedBefore=iso(end),
                                regionCode=region, relevanceLanguage=LANG_BY_REGION.get(region, ""),
                                maxResults=50, pageToken=token)
                    for it in data.get("items", []):
                        ids[it["id"]["videoId"]] = region
                    token = data.get("nextPageToken")
                    if not token:
                        break
    print("Найдено кандидатов:", len(ids), flush=True)

    cands = []
    idl = list(ids)
    for i in range(0, len(idl), 50):
        data = call("videos", part="snippet,statistics,contentDetails", id=",".join(idl[i:i + 50]))
        for v in data.get("items", []):
            sn, st = v["snippet"], v.get("statistics", {})
            dur = seconds(v["contentDetails"].get("duration"))
            if dur > MAX_DUR:
                continue
            text = sn["title"] + sn.get("description", "") + sn.get("channelTitle", "")
            if BLOCKED.search(text):
                continue
            lang = (sn.get("defaultAudioLanguage") or sn.get("defaultLanguage") or "").lower()
            if lang.split("-")[0] in BLOCK_LANGS:
                continue
            views = int(st.get("viewCount", 0))
            if views < MIN_VIEWS:
                continue
            th = sn["thumbnails"]
            cands.append({
                "id": v["id"], "title": sn["title"], "channel": sn["channelTitle"],
                "date": sn["publishedAt"][:10], "dur": dur, "views": views,
                "likes": int(st.get("likeCount", 0)), "comments": int(st.get("commentCount", 0)),
                "thumb": (th.get("high") or th.get("medium") or th["default"])["url"],
                "region": ids.get(v["id"], ""),
            })
    cands.sort(key=lambda x: x["views"], reverse=True)
    print("После фильтров длины, языка и просмотров:", len(cands), flush=True)

    cards = []
    for c in cands:
        f = flatness(c["thumb"])
        if f is not None and f >= CARD_FLAT:
            c["flat"] = f
            cards.append(c)
            if len(cards) >= TOP * 3:
                break
    print("Похожи на текстовые карточки:", len(cards), flush=True)
    if not cards:
        sys.exit("Карточек не найдено. Попробуй снизить MIN_VIEWS или CARD_FLAT, либо добавить PAGES.")
    best = cards[:TOP]

    # HTML-отчёт
    rows = "".join(
        f"<div style='display:inline-block;vertical-align:top;width:200px;margin:6px;font:12px Arial'>"
        f"<a href='https://www.youtube.com/shorts/{c['id']}'><img src='{c['thumb']}' width='200' height='300' "
        f"style='object-fit:cover;border-radius:8px'></a><div><b>{i + 1}. {html.escape(c['title'][:70])}</b></div>"
        f"<div>{html.escape(c['channel'])} · {c['date']} · {c['dur']} с</div>"
        f"<div>👁 {n_fmt(c['views'])} · 👍 {n_fmt(c['likes'])} · 💬 {n_fmt(c['comments'])}</div>"
        f"<div>🎴 {c['flat']:.2f}</div></div>" for i, c in enumerate(cards))
    with open("report-alltime.html", "w", encoding="utf-8") as f:
        f.write(f"<html><body><h1 style='font-family:Arial'>Текстовые карточки Shorts: топ по просмотрам "
                f"за {YEARS} лет</h1>{rows}</body></html>")
    print("Готово: report-alltime.html", flush=True)

    # Telegram
    token, chat = os.environ.get("TG_TOKEN", "").strip(), os.environ.get("TG_CHAT_ID", "").strip()
    if not (token and chat):
        print("TG_* не заданы, в Telegram не отправляется")
        return

    def tg(method, **data):
        req = Request(f"https://api.telegram.org/bot{token}/{method}", data=json.dumps(data).encode(),
                      headers={"Content-Type": "application/json"})
        try:
            with urlopen(req, timeout=30) as r:
                return json.load(r)
        except HTTPError as err:
            print("Ошибка Telegram", err.code, err.read().decode("utf-8", "ignore")[:300])

    tg("sendMessage", chat_id=chat,
       text=f"🏆 Топ-{len(best)} текстовых карточек Shorts за {YEARS} лет (без привязки к теме, европейские языки)")
    for i, c in enumerate(best, 1):
        cap = (f"<b>{i}. {html.escape(c['title'][:100])}</b>\n{html.escape(c['channel'])} · {c['date']} · {c['dur']} с\n"
               f"👁 {n_fmt(c['views'])} · 👍 {n_fmt(c['likes'])} · 💬 {n_fmt(c['comments'])}\n"
               f"🎴 ровность фона {c['flat']:.2f}\nhttps://www.youtube.com/shorts/{c['id']}")
        tg("sendPhoto", chat_id=chat, photo=c["thumb"], caption=cap, parse_mode="HTML")
        time.sleep(1.2)
    print("Отправлено в Telegram")


if __name__ == "__main__":
    main()
