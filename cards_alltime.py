#!/usr/bin/env python3
"""
Разовый поиск: самые просматриваемые Shorts в формате «только текст на ровном фоне»
за последние годы, БЕЗ привязки к теме и без поисковых слов. Только европейские языки.

Как работает (в три шага):
  1. РАЗВЕДКА. YouTube отдаёт самые просматриваемые короткие ролики за каждый период и страну
     (пустой запрос, тематика не задаётся) плюс то, что сейчас в трендах. Эти ролики проверяются
     на «карточность»: фон один и тот же на разных кадрах, остальные цвета сводятся к цвету текста.
  2. КАНАЛЫ. Каналы, у которых нашлись карточки, обходятся целиком: весь список их загрузок читается
     почти бесплатно (около 1 единицы лимита за 50 роликов).
  3. РЕЙТИНГ. Все ролики этих каналов проверяются на карточность, и лучшие по просмотрам уходят
     в Telegram и в report-alltime.html.

Важно: YouTube не умеет искать «по формату», поэтому результат это выборка. Канал попадёт в неё,
если хотя бы одна его карточка оказалась среди самых просматриваемых в каком-то периоде и стране.

Переменные окружения (всё, кроме YT_API_KEY, необязательно):
  YT_API_KEY      ключ YouTube Data API
  YEARS           сколько лет назад заглядывать (5)
  SLICES          периодов в году (2 = полугодия)
  REGIONS         страны через запятую (US,DE,ES,PL,UA)
  PAGES           страниц по 50 на период и страну (1)
  QUERY           необязательно: своя фраза (иначе запрос пустой)
  MAX_DUR         макс. длина ролика, сек (25)
  MIN_VIEWS       мин. просмотров для итогового рейтинга (1000000)
  SEED_VIEWS      мин. просмотров ролика для разведки (200000)
  CARD_FLAT       порог «карточности» 0..1 (0.58)
  TOP             сколько роликов показать (10)
  MAX_CHANNELS    сколько каналов обходить (40)
  CRAWL_PAGES     страниц по 50 роликов на канал (10)
  MAX_CHECK       сколько роликов итогового рейтинга проверять (300)
  MAX_SEED_CHECK  сколько роликов разведки проверять (800)
  MAX_PER_CHANNEL не больше стольких роликов с одного канала в топе (2)
  MAX_CYR         не больше стольких роликов на кириллице в топе (5), чтобы показать и другие языки
  DISCOVERY       true/false: false = без поисков, только каналы из SEED_VIDEOS (почти бесплатно)
  SEED_VIDEOS     ссылки или id роликов, которые точно карточки: их каналы обходятся первыми
  MAX_UNITS       предохранитель по лимиту YouTube (7500)
  TG_TOKEN, TG_CHAT_ID   для отправки в Telegram
"""
import html
from concurrent.futures import ThreadPoolExecutor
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
SLICES = int(os.environ.get("SLICES", "2"))
REGIONS = [r.strip().upper() for r in os.environ.get("REGIONS", "US,DE,ES,PL,UA").split(",") if r.strip()]
PAGES = int(os.environ.get("PAGES", "1"))
_Q = os.environ.get("QUERY", "").strip()
QUERIES = [("" if q.strip() == "*" else q.strip()) for q in _Q.split("|")] if _Q else [""]
MAX_DUR = int(os.environ.get("MAX_DUR", "25"))
MIN_VIEWS = int(os.environ.get("MIN_VIEWS", "1000000"))
SEED_VIEWS = int(os.environ.get("SEED_VIEWS", "200000"))
CARD_FLAT = float(os.environ.get("CARD_FLAT", "0.65"))
TOP = int(os.environ.get("TOP", "10"))
MAX_CHANNELS = int(os.environ.get("MAX_CHANNELS", "40"))
CRAWL_PAGES = int(os.environ.get("CRAWL_PAGES", "10"))
MAX_CHECK = int(os.environ.get("MAX_CHECK", "300"))
MAX_SEED_CHECK = int(os.environ.get("MAX_SEED_CHECK", "800"))   # сколько роликов разведки проверять
SEED_VIDEOS = os.environ.get("SEED_VIDEOS", "")                 # известные карточки: ссылки или id через запятую
DISCOVERY = os.environ.get("DISCOVERY", "true").strip().lower() not in ("0", "false", "no", "нет")
NEAR = int(os.environ.get("NEAR", "12"))
MAX_PER_CHANNEL = int(os.environ.get("MAX_PER_CHANNEL", "2"))   # не больше стольких роликов с одного канала в топе
MAX_CYR = int(os.environ.get("MAX_CYR", "5"))                   # не больше стольких кириллических роликов в топе
CYR_RE = re.compile(r"[а-яА-ЯёЁіІїЇєЄґҐ]")                        # сколько «ближайших к порогу» показать
MAX_UNITS = int(os.environ.get("MAX_UNITS", "7500"))
TREND_CATS = ["", "22", "23", "24", "26", "27"]   # «в трендах сейчас»: все + несколько категорий (1 единица за вызов)

LANG_BY_REGION = {"US": "en", "GB": "en", "DE": "de", "FR": "fr", "ES": "es", "IT": "it", "PL": "pl",
                  "UA": "uk", "PT": "pt", "CZ": "cs", "SK": "sk", "RO": "ro", "BG": "bg", "RS": "sr",
                  "HR": "hr", "GR": "el", "NL": "nl", "SE": "sv", "BR": "pt", "MX": "es", "AR": "es"}
BLOCKED = re.compile(
    "[\u0590-\u05FF\u0600-\u06FF\u0750-\u077F\uFB1D-\uFDFF\uFE70-\uFEFF"
    "\u0900-\u0DFF\u0E00-\u0EFF\u0F00-\u109F\u1780-\u17FF"
    "\u3040-\u30FF\u3400-\u4DBF\u4E00-\u9FFF\uAC00-\uD7AF]")
BLOCK_LANGS = set("ar,fa,ur,he,hi,bn,ta,te,ml,kn,mr,gu,pa,ne,si,th,lo,my,km,vi,id,ms,tl,fil,zh,ja,ko,tr,az,uz,kk".split(","))
API = "https://www.googleapis.com/youtube/v3/"
FRAME_URL = os.environ.get("FRAME_URL", "https://i.ytimg.com/vi/{id}/{n}.jpg")
UNITS = {"n": 0}


def call(endpoint, _soft=False, _cost=1, **params):
    params = {k: v for k, v in params.items() if v not in ("", None)}
    params["key"] = API_KEY
    url = API + endpoint + "?" + urlencode(params)
    UNITS["n"] += _cost
    try:
        with urlopen(url, timeout=30) as r:
            return json.load(r)
    except HTTPError as e:
        body = e.read().decode("utf-8", "ignore")[:400]
        if _soft and e.code != 429 and "quota" not in body.lower():
            return None
        sys.exit(f"Ошибка YouTube API {e.code}: {body}")


def iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def seconds(d):
    m = re.fullmatch(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", d or "")
    if not m:
        return 10**6
    h, mi, s = (int(x or 0) for x in m.groups())
    return h * 3600 + mi * 60 + s


def _load_img(url):
    from PIL import Image
    try:
        with urlopen(url, timeout=20) as r:
            return Image.open(io.BytesIO(r.read())).convert("RGB")
    except Exception:
        return None


def _pix(im):
    return list(im.get_flattened_data()) if hasattr(im, "get_flattened_data") else list(im.getdata())


def _gray_crop(im, size):
    w, h = im.size
    return im.crop((int(w * 0.32), int(h * 0.10), int(w * 0.68), int(h * 0.90))).convert("L").resize(size)


def _text_density(im):
    """Доля «резких» пикселей в центре кадра: у текстовой карточки текста много."""
    g = _gray_crop(im, (130, 216))
    px = g.load()
    w, h = g.size
    n = 0
    for y in range(h - 1):
        for x in range(w - 1):
            if abs(px[x, y] - px[x + 1, y]) + abs(px[x, y] - px[x, y + 1]) > 60:
                n += 1
    return n / ((w - 1) * (h - 1))


def _clamp(x):
    return max(0.0, min(1.0, x))


def _frame_metrics(im):
    """(цвет фона, доля фона, доля «не фона», сосредоточенность остальных цветов)"""
    w, h = im.size
    im = im.crop((int(w * 0.32), int(h * 0.08), int(w * 0.68), int(h * 0.92))).resize((48, 80))
    px = _pix(im)
    med = tuple(sorted(p[c] for p in px)[len(px) // 2] for c in range(3))
    bg_n, rest = 0, {}
    for p in px:
        if max(abs(p[0] - med[0]), abs(p[1] - med[1]), abs(p[2] - med[2])) <= 40:
            bg_n += 1
        else:
            k = (p[0] // 64, p[1] // 64, p[2] // 64)
            rest[k] = rest.get(k, 0) + 1
    rest_total = sum(rest.values())
    top3 = sum(sorted(rest.values(), reverse=True)[:3])
    conc = top3 / rest_total if rest_total else 1.0
    return med, bg_n / len(px), rest_total / len(px), conc


def _flat_factor(frames):
    """Для карточек с короткой крупной надписью: однотонный фон на всех кадрах, остальные цвета = цвет текста."""
    ms = [_frame_metrics(f) for f in frames]
    bg_share = min(m[1] for m in ms)
    if len(ms) >= 3:
        same_bg = all(max(abs(a - b) for a, b in zip(ms[0][0], m[0])) <= 40 for m in ms)
        cons = 1.0 if same_bg else 0.5
    else:
        cons = 0.8
    conc_f = _clamp(min(m[3] for m in ms) / 0.6)
    text = max(m[2] for m in ms)
    text_f = 1.0 if text >= 0.02 else text / 0.02
    return bg_share * cons * conc_f * text_f


PARTS = {}


def card_parts(url, vid):
    """Признаки текстовой карточки: много текста в кадре и почти нет движения между кадрами ролика."""
    if vid in PARTS:
        return PARTS[vid]
    try:
        import PIL  # noqa: F401
    except ImportError:
        sys.exit("Нужен Pillow: pip install pillow")
    hq = _load_img(url)
    if hq is None:
        PARTS[vid] = None
        return None
    fr = [f for f in (_load_img(FRAME_URL.format(id=vid, n=n)) for n in (1, 2, 3)) if f is not None]
    dens = _text_density(hq)
    text_f = _clamp((dens - 0.12) / 0.08)
    motion = None
    if len(fr) >= 2:
        small = [_pix(_gray_crop(f, (60, 100))) for f in fr]
        diffs = [sum(abs(a - b) for a, b in zip(small[i], small[j])) / 6000
                 for i in range(len(small)) for j in range(i + 1, len(small))]
        motion = min(diffs)          # два кадра из трёх почти одинаковы = зацикленная карточка
        static_f = _clamp((25 - motion) / 19)
    else:
        static_f = 0.5
    flat_f = _flat_factor([hq] + fr)
    PARTS[vid] = {"dens": dens, "motion": motion, "text_f": text_f, "static_f": static_f, "flat_f": flat_f,
                  "score": static_f * max(text_f, 0.9 * flat_f)}
    return PARTS[vid]


def card_score(url, vid):
    p = card_parts(url, vid)
    return None if p is None else p["score"]


def windows(now):
    n = YEARS * SLICES
    step = timedelta(days=365 / SLICES)
    return [(now - step * (i + 1), now - step * i) for i in range(n)]


def n_fmt(x):
    return f"{x:,}".replace(",", " ")


def details(ids, now):
    """Подробности по роликам; отбрасывает всё, что заведомо не подходит."""
    out = {}
    oldest = now - timedelta(days=365 * YEARS + 5)
    ids = list(ids)
    for i in range(0, len(ids), 50):
        data = call("videos", part="snippet,statistics,contentDetails", id=",".join(ids[i:i + 50]))
        for v in data.get("items", []):
            sn, st = v["snippet"], v.get("statistics", {})
            dur = seconds(v["contentDetails"].get("duration"))
            if dur > MAX_DUR:
                continue
            if BLOCKED.search(sn["title"] + sn.get("description", "") + sn.get("channelTitle", "")):
                continue
            lang = (sn.get("defaultAudioLanguage") or sn.get("defaultLanguage") or "").lower()
            if lang.split("-")[0] in BLOCK_LANGS:
                continue
            pub = datetime.fromisoformat(sn["publishedAt"].replace("Z", "+00:00"))
            if pub < oldest:
                continue
            th = sn["thumbnails"]
            out[v["id"]] = {
                "id": v["id"], "title": sn["title"], "channel": sn["channelTitle"],
                "channel_id": sn.get("channelId", ""), "date": sn["publishedAt"][:10], "dur": dur,
                "cyr": bool(CYR_RE.search(sn["title"] + sn.get("description", "") + sn.get("channelTitle", ""))),
                "views": int(st.get("viewCount", 0)), "likes": int(st.get("likeCount", 0)),
                "comments": int(st.get("commentCount", 0)),
                "thumb": (th.get("high") or th.get("medium") or th["default"])["url"],
            }
    return out


def parse_ids(text):
    out = []
    for x in re.split(r"[,\s]+", text or ""):
        x = x.strip()
        if not x:
            continue
        m = re.search(r"(?:shorts/|v=|youtu\.be/)([\w-]{11})", x)
        if m:
            out.append(m.group(1))
        elif re.fullmatch(r"[\w-]{11}", x):
            out.append(x)
    return out


def score_all(items):
    """Параллельно считает оценку карточности; возвращает [(ролик, оценка)]."""
    def one(v):
        return v, card_score(v["thumb"], v["id"])
    with ThreadPoolExecutor(max_workers=12) as ex:
        return list(ex.map(one, items))


def pick(cards, top):
    """Топ по просмотрам, но не больше MAX_PER_CHANNEL с канала и не больше MAX_CYR на кириллице."""
    chosen, per, cyr = [], {}, 0
    for relax in (False, True):
        for c in cards:
            if c in chosen:
                continue
            if per.get(c["channel_id"], 0) >= MAX_PER_CHANNEL:
                continue
            if c["cyr"] and cyr >= MAX_CYR and not relax:
                continue
            chosen.append(c)
            per[c["channel_id"]] = per.get(c["channel_id"], 0) + 1
            cyr += 1 if c["cyr"] else 0
            if len(chosen) >= top:
                return chosen
    return chosen


def summary(cards):
    years = {}
    for c in cards:
        years[c["date"][:4]] = years.get(c["date"][:4], 0) + 1
    cy = sum(1 for c in cards if c["cyr"])
    chn = len({c["channel_id"] for c in cards})
    ys = ", ".join(f"{y}: {n}" for y, n in sorted(years.items(), reverse=True))
    return (f"Найдено карточек: {len(cards)} на {chn} каналах. По годам: {ys}. "
            f"Кириллица: {cy}, латиница: {len(cards) - cy}.")


def build_html(cards, near, top=None):
    def block(c, i):
        parts = PARTS.get(c["id"]) or {}
        extra = ""
        if parts:
            mot = "-" if parts.get("motion") is None else f"{parts['motion']:.0f}"
            extra = f" · текст {parts['dens']:.2f}, движение {mot}"
        return (f"<div style='display:inline-block;vertical-align:top;width:200px;margin:6px;font:12px Arial'>"
                f"<a href='https://www.youtube.com/shorts/{c['id']}'><img src='{c['thumb']}' width='200' height='300' "
                f"style='object-fit:cover;border-radius:8px'></a><div><b>{i}. {html.escape(c['title'][:70])}</b></div>"
                f"<div>{html.escape(c['channel'])} · {c['date']} · {c['dur']} с</div>"
                f"<div>👁 {n_fmt(c['views'])} · 👍 {n_fmt(c['likes'])} · 💬 {n_fmt(c['comments'])}</div>"
                f"<div>🎴 оценка {c['flat']:.2f}{extra}</div></div>")
    body = f"<p style='font-family:Arial'>{html.escape(summary(cards))}</p>"
    if top:
        body += "<h2 style='font-family:Arial'>Топ (с разнообразием по каналам и языкам)</h2>" + "".join(block(c, i + 1) for i, c in enumerate(top))
    byyear = {}
    for c in cards:
        byyear.setdefault(c["date"][:4], []).append(c)
    for y in sorted(byyear, reverse=True):
        body += f"<h2 style='font-family:Arial'>{y}</h2>" + "".join(block(c, i + 1) for i, c in enumerate(byyear[y][:6]))
    body += "<h2 style='font-family:Arial'>Все карточки, прошедшие порог</h2>" + "".join(block(c, i + 1) for i, c in enumerate(cards))
    body += "<h2 style='font-family:Arial'>Ближайшие к порогу (не прошли)</h2>" + "".join(block(c, i + 1) for i, c in enumerate(near))
    with open("report-alltime.html", "w", encoding="utf-8") as f:
        f.write(f"<html><body><h1 style='font-family:Arial'>Текстовые карточки Shorts за {YEARS} лет</h1>{body}</body></html>")


def main():
    if not API_KEY:
        sys.exit("Задай переменную YT_API_KEY")
    now = datetime.now(timezone.utc)
    wins = windows(now)
    searches = len(wins) * PAGES * len(REGIONS) * len(QUERIES) if DISCOVERY else 0
    est = searches * 100 + (len(REGIONS) * len(TREND_CATS) if DISCOVERY else 0) + MAX_CHANNELS * CRAWL_PAGES * 2 + 40
    print(f"Периодов {len(wins)}, стран {len(REGIONS)}, поисков {searches}; "
          f"оценка расхода лимита ~{est} единиц", flush=True)
    if est > MAX_UNITS:
        sys.exit(f"Слишком дорого ({est} > {MAX_UNITS}). Уменьши REGIONS, YEARS, SLICES, PAGES или MAX_CHANNELS, "
                 f"либо подними MAX_UNITS.")

    # ---------- 1. разведка ----------
    ids = set()
    for (start, end) in (wins if DISCOVERY else []):
        for region in REGIONS:
            for q in QUERIES:
                token = None
                for _ in range(PAGES):
                    data = call("search", _cost=100, part="id", q=q, type="video", videoDuration="short",
                                order="viewCount", publishedAfter=iso(start), publishedBefore=iso(end),
                                regionCode=region, relevanceLanguage=LANG_BY_REGION.get(region, ""),
                                maxResults=50, pageToken=token)
                    for it in data.get("items", []):
                        ids.add(it["id"]["videoId"])
                    token = data.get("nextPageToken")
                    if not token:
                        break
    for region in (REGIONS if DISCOVERY else []):
        for cat in TREND_CATS:
            data = call("videos", _soft=True, part="id", chart="mostPopular", regionCode=region,
                        videoCategoryId=cat, maxResults=50)
            for it in (data or {}).get("items", []):
                ids.add(it["id"])
    print("Разведка: роликов-кандидатов", len(ids), flush=True)

    info = details(ids, now)
    seeds = sorted((v for v in info.values() if v["views"] >= SEED_VIEWS), key=lambda x: x["views"], reverse=True)
    seeds = seeds[:MAX_SEED_CHECK]
    print(f"Разведка: после фильтров длины/языка и {SEED_VIEWS}+ просмотров: {len(seeds)}; проверяю на карточность...", flush=True)
    scored = score_all(seeds)
    nones = sum(1 for _, sc in scored if sc is None)
    channels = {}
    for v, sc in scored:
        if sc is not None and sc >= CARD_FLAT and v["channel_id"]:
            channels.setdefault(v["channel_id"], v["views"])
    print(f"Разведка: карточек {sum(1 for _, sc in scored if sc is not None and sc >= CARD_FLAT)}, "
          f"не скачалось превью {nones}, каналов с карточками {len(channels)}", flush=True)

    # затравка: известные карточки пользователя
    known = parse_ids(SEED_VIDEOS)
    if known:
        for i in range(0, len(known), 50):
            data = call("videos", part="snippet", id=",".join(known[i:i + 50]))
            for it in data.get("items", []):
                ch = it["snippet"].get("channelId")
                if ch:
                    channels[ch] = 10**12      # самые первые в очереди
        print(f"Затравка: роликов {len(known)}, каналов в очереди теперь {len(channels)}", flush=True)
    seed_ch = sorted(channels, key=channels.get, reverse=True)[:MAX_CHANNELS]

    # ---------- 2. обход каналов ----------
    crawl_ids = set()
    for ch in seed_ch:
        playlist = "UU" + ch[2:] if ch.startswith("UC") else ""
        if not playlist:
            continue
        token = None
        for _ in range(CRAWL_PAGES):
            data = call("playlistItems", _soft=True, part="contentDetails", playlistId=playlist,
                        maxResults=50, pageToken=token)
            if not data:
                break
            for it in data.get("items", []):
                crawl_ids.add(it["contentDetails"]["videoId"])
            token = data.get("nextPageToken")
            if not token:
                break
    new_ids = [i for i in crawl_ids if i not in info]
    info.update(details(new_ids, now))
    print(f"Обход: каналов {len(seed_ch)}, роликов на них {len(crawl_ids)}", flush=True)

    # ---------- 3. рейтинг ----------
    pool = sorted((v for v in info.values() if v["views"] >= MIN_VIEWS), key=lambda x: x["views"], reverse=True)
    final = score_all(pool[:MAX_CHECK])
    allscored = {v["id"]: (v, sc) for v, sc in scored}
    allscored.update({v["id"]: (v, sc) for v, sc in final})
    cards, others = [], []
    for v, sc in allscored.values():
        if sc is None:
            continue
        v["flat"] = sc
        (cards if (sc >= CARD_FLAT and v["views"] >= MIN_VIEWS) else others).append(v)
    cards.sort(key=lambda x: x["views"], reverse=True)
    near = sorted(others, key=lambda x: (x["flat"], x["views"]), reverse=True)[:NEAR]
    print(f"С {MIN_VIEWS}+ просмотров и нужной длиной: {len(pool)}; карточек (оценка >= {CARD_FLAT}): {len(cards)}", flush=True)
    print("Ближайшие к порогу (оценка, плотность текста, движение, просмотры, ссылка):", flush=True)
    for v in near[:10]:
        p = PARTS.get(v["id"]) or {}
        mot = "-" if p.get("motion") is None else f"{p['motion']:.0f}"
        print(f"  {v['flat']:.2f} | текст {p.get('dens', 0):.2f} | движение {mot} | {n_fmt(v['views'])} | "
              f"https://www.youtube.com/shorts/{v['id']}", flush=True)
    best = pick(cards, TOP)
    print(summary(cards), flush=True)
    build_html(cards[:80], near, best)
    print(f"Готово: report-alltime.html. Потрачено единиц лимита: ~{UNITS['n']}", flush=True)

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

    def send(items, title):
        tg("sendMessage", chat_id=chat, text=title)
        for i, c in enumerate(items, 1):
            cap = (f"<b>{i}. {html.escape(c['title'][:100])}</b>\n{html.escape(c['channel'])} · {c['date']} · {c['dur']} с\n"
                   f"👁 {n_fmt(c['views'])} · 👍 {n_fmt(c['likes'])} · 💬 {n_fmt(c['comments'])}\n"
                   f"🎴 оценка {c['flat']:.2f} · {'кириллица' if c['cyr'] else 'латиница'}\nhttps://www.youtube.com/shorts/{c['id']}")
            tg("sendPhoto", chat_id=chat, photo=c["thumb"], caption=cap, parse_mode="HTML")
            time.sleep(1.2)

    if cards:
        tg("sendMessage", chat_id=chat, text="📊 " + summary(cards))
    if best:
        send(best, f"🏆 Топ-{len(best)} текстовых карточек Shorts за {YEARS} лет (любая тема, европейские языки)")
    else:
        send(near[:6], "⚠️ Карточек выше порога не нашлось. Вот 6 ближайших по оценке: посмотри, есть ли среди них карточки")
    print("Отправлено в Telegram")


if __name__ == "__main__":
    main()
