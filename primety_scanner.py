#!/usr/bin/env python3
"""
Суточный сканер Shorts-карточек (приметы, запреты, поверья) для TikTok.
Гарантирует 2-3 карточки на русском/украинском даже при меньших просмотрах,
остальные отбирает по славянским и христианским языкам.
Только стандартная библиотека Python 3.8+.
"""
import html
import json
import os
import re
import smtplib
import ssl
import sys
import time
from datetime import datetime, timedelta, timezone
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

API_KEY = os.environ.get("YT_API_KEY", "").strip()
DAYS = int(os.environ.get("DAYS", "6"))
TOP = int(os.environ.get("TOP", "10"))
MAX_SEC = int(os.environ.get("MAX_SEC", "60"))
RU_UK_QUOTA_TG = int(os.environ.get("RU_UK_TG_COUNT", "3"))
REPORT_FILE = os.environ.get("REPORT_FILE", "report-daily.html")
LABEL = os.environ.get("LABEL", "🌍 Карточки · Приметы и запреты · ")
API = "https://www.googleapis.com/youtube/v3/"

# Регионы и языки: славянские (включая RU и UA) + христианские страны Европы/мира
DEFAULT_REGIONS_CONFIG = (
    "RU:ru:приметы карточки,что нельзя делать приметы|"
    "UA:uk:народні прикмети,що не можна робити прикмети|"
    "PL:pl:przesądy zabobony tekst,czego nie wolno robić przesądy|"
    "CZ:cs:pověry text,co nikdy nedělat pověry|"
    "RS:sr:sujeverje tekst,šta ne smete raditi|"
    "BG:bg:суеверия текст,какво не бива да правим|"
    "US:en:superstitions text never ignore,bad luck signs superstition|"
    "GB:en:folk beliefs taboos text,things you must never do superstition|"
    "DE:de:aberglaube text verbot,was man niemals tun sollte|"
    "ES:es:supersticiones texto mala suerte,cosas que nunca debes hacer|"
    "IT:it:superstizioni testo sfortuna,cose da non fare mai|"
    "FR:fr:superstitions texte malchance,ce qu il ne faut jamais faire|"
    "PT:pt:supersticoes texto azar,coisas que nunca se deve fazer"
)

# Признаки текстового / карточного / тезисного формата
CARD_FORMAT_WORDS = [
    # RU / UK
    "карточ", "текст", "цитат", "слов", "правил", "список", "часть", "частина", "знак", "порад",
    # EN
    "text", "pov", "part 1", "part 2", "rule", "rules", "sign", "signs",
    "quote", "quotes", "words", "list", "card", "cards",
    # Славянские (PL / CS / SR / BG)
    "tekst", "zasady", "znaki", "część", "pravidla", "znamení", "část",
    "pravila", "znakovi", "deo", "знаци", "част",
    # Европейские
    "regeln", "zeichen", "karten", "texto", "reglas", "señales", "cartas",
    "testo", "regole", "segni", "carte", "texte", "règles", "signes", "cartes", "regras", "sinais",
]

# Тема примет, запретов, поверий и оберегов
OMEN_TABOO_WORDS = [
    # RU / UK
    "примет", "забобон", "нельзя", "не можна", "ніколи", "запрет", "заборон",
    "поверь", "повір", "сглаз", "вроки", "оберег", "оберіг", "удача", "щастя", "беда", "біда",
    # EN
    "superstition", "superstitions", "taboo", "taboos", "never", "don't",
    "do not", "must not", "bad luck", "good luck", "omen", "omens",
    "folk", "belief", "beliefs", "curse", "cursed", "blessing", "warning", "forbidden",
    # Славянские
    "przesąd", "przesądy", "zabobon", "zabobony", "nie wolno", "nigdy", "pech", "szczęście", "zakaz",
    "pověra", "pověry", "nikdy", "nesmíš", "zákaz", "smůla",
    "sujeverje", "praznovjerje", "nikad", "ne smete", "zabrana", "nesreća", "urok",
    "суеверие", "суеверия", "поверие", "поверия", "не бива", "никога", "забрана", "късмет",
    # Европейские
    "aberglaube", "tabu", "niemals", "pech", "glück", "verbot", "fluch",
    "superstición", "tabú", "nunca", "mala suerte", "buena suerte", "presagio", "maldición",
    "superstizione", "tabù", "mai", "sfortuna", "fortuna", "presagio", "maledizione",
    "superstition", "tabou", "jamais", "malchance", "chance", "présage", "malédiction",
    "superstição", "azar", "sorte", "presságio", "maldição",
]

NON_CARD_PENALTY_WORDS = [
    "gameplay", "walkthrough", "speedrun", "lyrics", "official video",
    "merch", "discount code", "affiliate", "subscribe to my",
]

BLOCKED_SCRIPT_RE = re.compile(
    r"[\u0900-\u0dff\u0e00-\u0e7f\u1000-\u109f\u3040-\u30ff\u4e00-\u9fff\uac00-\ud7af\u0600-\u06ff]"
)
ALLOWED_SCRIPT_RE = re.compile(r"[A-Za-zÀ-žА-Яа-яЁёІіЇїЄєҐґ]")
RU_UK_RE = re.compile(r"[А-Яа-яЁёІіЇїЄєҐґ]")


def parse_regions_config():
    raw = os.environ.get("REGIONS_CONFIG", "").strip() or DEFAULT_REGIONS_CONFIG
    targets = []
    for block in raw.split("|"):
        parts = [p.strip() for p in block.split(":")]
        if len(parts) < 3:
            continue
        region, lang, queries_csv = parts[0], parts[1], ":".join(parts[2:])
        queries = [q.strip() for q in queries_csv.split(",") if q.strip()]
        if queries:
            targets.append((region, lang, queries))
    return targets


def call(endpoint, **params):
    clean = {k: v for k, v in params.items() if v not in ("", None)}
    clean["key"] = API_KEY
    url = API + endpoint + "?" + urlencode(clean)
    try:
        with urlopen(url, timeout=30) as r:
            return json.load(r)
    except HTTPError as e:
        sys.exit(f"Ошибка YouTube API {e.code}: {e.read().decode('utf-8', 'ignore')[:400]}")
    except URLError as e:
        sys.exit(f"Сетевая ошибка при обращении к YouTube API: {e.reason}")


def iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def seconds(d):
    m = re.fullmatch(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", d or "")
    if not m:
        return 10**6
    h, mi, s = (int(x or 0) for x in m.groups())
    return h * 3600 + mi * 60 + s


def is_ru_uk(title, desc, region_tag):
    text = f"{title or ''} {desc or ''}"
    if RU_UK_RE.search(text):
        return True
    return region_tag.startswith("RU/") or region_tag.startswith("UA/")


def is_card_candidate(title, desc):
    if os.environ.get("TEXT_CARD_FILTER", "1") == "0":
        return True

    t = title or ""
    d = desc or ""
    combined_raw = f"{t} {d}"

    if BLOCKED_SCRIPT_RE.search(combined_raw):
        return False
    if not ALLOWED_SCRIPT_RE.search(combined_raw):
        return False

    low = combined_raw.lower()
    if any(w in low for w in NON_CARD_PENALTY_WORDS):
        return False

    has_omen = any(w in low for w in OMEN_TABOO_WORDS)
    has_card = any(w in low for w in CARD_FORMAT_WORDS)
    return has_omen and has_card


def collect_ids_and_regions(now, targets):
    since = iso(now - timedelta(days=DAYS))
    video_region_map = {}
    search_calls = 0

    for region, lang, queries in targets:
        for q in queries:
            params = {
                "part": "id",
                "q": q,
                "type": "video",
                "videoDuration": "short",
                "order": "viewCount",
                "publishedAfter": since,
                "maxResults": 30,
            }
            if lang:
                params["relevanceLanguage"] = lang
            if region:
                params["regionCode"] = region

            data = call("search", **params)
            search_calls += 1
            for it in data.get("items", []):
                vid = it.get("id", {}).get("videoId")
                if vid and vid not in video_region_map:
                    video_region_map[vid] = f"{region}/{lang}".strip("/")

    print(f"Выполнено search-запросов: {search_calls} (~{search_calls * 100} ед. квоты), уникальных ID: {len(video_region_map)}")
    return video_region_map


def fetch_videos(video_region_map, now):
    ids = list(video_region_map.keys())
    out = []
    for i in range(0, len(ids), 50):
        batch = ids[i : i + 50]
        data = call("videos", part="snippet,statistics,contentDetails", id=",".join(batch))
        for v in data.get("items", []):
            sn = v.get("snippet", {})
            st = v.get("statistics", {})
            cd = v.get("contentDetails", {})

            if seconds(cd.get("duration")) > MAX_SEC:
                continue

            title = sn.get("title", "") or ""
            desc_clean = re.sub(r"\s+", " ", sn.get("description", "") or "").strip()

            if not is_card_candidate(title, desc_clean):
                continue

            views = int(st.get("viewCount", 0) or 0)
            if views <= 0:
                continue

            likes = int(st.get("likeCount", 0) or 0)
            comments = int(st.get("commentCount", 0) or 0)

            pub_raw = sn.get("publishedAt", "")
            try:
                pub = datetime.fromisoformat(pub_raw.replace("Z", "+00:00"))
            except ValueError:
                pub = now

            age_h = max((now - pub).total_seconds() / 3600, 1.0)
            th = sn.get("thumbnails", {})
            thumb_obj = th.get("high") or th.get("medium") or th.get("default")
            if not thumb_obj or not thumb_obj.get("url"):
                continue

            rtag = video_region_map.get(v["id"], "")
            out.append({
                "id": v["id"],
                "region_tag": rtag,
                "ru_uk": is_ru_uk(title, desc_clean, rtag),
                "title": title,
                "channel": sn.get("channelTitle", ""),
                "desc": desc_clean[:220],
                "views": views,
                "likes": likes,
                "comments": comments,
                "age_h": age_h,
                "vph": views / age_h,
                "er": (likes + comments) / views * 100,
                "thumb": thumb_obj["url"],
            })
    return out


def pick_with_ru_uk_guarantee(videos, sort_key, total_limit, ru_uk_min):
    """
    Гарантирует минимум ru_uk_min карточек на RU/UK (по лучшим метрикам среди RU/UK),
    остальные места заполняет лучшими карточками по sort_key без дублей.
    """
    ordered_all = sorted(videos, key=sort_key, reverse=True)
    ru_uk_pool = [v for v in ordered_all if v["ru_uk"]]

    selected = []
    seen = set()

    for v in ru_uk_pool[:ru_uk_min]:
        selected.append(v)
        seen.add(v["id"])

    for v in ordered_all:
        if len(selected) >= total_limit:
            break
        if v["id"] not in seen:
            selected.append(v)
            seen.add(v["id"])

    return selected


def fmt_age(h):
    return f"{int(h)} ч назад" if h < 48 else f"{int(h // 24)} дн назад"


def n(x):
    return f"{x:,}".replace(",", " ")


def card(v):
    link = f"https://www.youtube.com/shorts/{v['id']}"
    e = html.escape
    lang_badge = " [RU/UK]" if v.get("ru_uk") else (f" [{v['region_tag']}]" if v.get("region_tag") else "")
    return (
        f'<div style="display:inline-block;vertical-align:top;width:210px;margin:6px;'
        f'font-family:Arial,sans-serif;font-size:12px;color:#222;border:1px solid #eee;padding:6px;border-radius:8px">'
        f'<a href="{e(link)}"><img src="{e(v["thumb"])}" width="198" height="280" '
        f'style="object-fit:cover;border-radius:6px;display:block"></a>'
        f'<div style="font-weight:bold;margin:6px 0 2px">{e(v["title"][:100])}</div>'
        f'<div style="color:#666">{e(v["channel"])}{e(lang_badge)} · {fmt_age(v["age_h"])}</div>'
        f'<div>👁 {n(v["views"])} · 🚀 {n(int(v["vph"]))}/ч · 💬 {v["er"]:.1f}%</div>'
        f'<div style="color:#444;margin-top:4px;background:#fafafa;padding:4px;border-radius:4px">{e(v["desc"][:160])}</div>'
        f"</div>"
    )


def section(title, items):
    return f"<h2 style='font-family:Arial'>{html.escape(title)}</h2>" + "".join(card(v) for v in items)


def build_report(videos, now):
    fast = pick_with_ru_uk_guarantee(videos, lambda v: v["vph"], TOP, min(3, TOP))
    top = pick_with_ru_uk_guarantee(videos, lambda v: v["views"], TOP, min(3, TOP))
    head = (
        f"<h1 style='font-family:Arial'>{html.escape(LABEL)}Суточный отчёт за {now.strftime('%d.%m.%Y')}</h1>"
        f"<p style='font-family:Arial'>Отобрано кандидатов: {len(videos)} (из них RU/UK: {sum(1 for v in videos if v['ru_uk'])})</p>"
    )
    return (
        "<!DOCTYPE html><html><head><meta charset='utf-8'></head><body>"
        + head
        + section("🚀 Быстрее всего набирают (включая резерв RU/UK)", fast)
        + section("👁 Больше всего просмотров (включая резерв RU/UK)", top)
        + "</body></html>"
    )


def send_mail(body, now):
    user, pwd, to = (os.environ.get(k) for k in ("SMTP_USER", "SMTP_PASS", "MAIL_TO"))
    if not (user and pwd and to):
        return
    prefix = LABEL.strip() + " " if LABEL.strip() else ""
    msg = MIMEMultipart("alternative")
    msg["Subject"] = f"{prefix}Отчёт по карточкам за {now.strftime('%d.%m.%Y')}"
    msg["From"], msg["To"] = user, to
    msg.attach(MIMEText(body, "html", "utf-8"))
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, context=ssl.create_default_context()) as s:
        s.login(user, pwd)
        s.sendmail(user, [to], msg.as_string())
    print("Письмо отправлено на", to)


def tg(method, **data):
    token = os.environ["TG_TOKEN"].strip()
    req = Request(
        f"https://api.telegram.org/bot{token}/{method}",
        data=json.dumps(data).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urlopen(req, timeout=30) as r:
            res = json.load(r)
            if not res.get("ok"):
                print("Telegram вернул ok=false:", method, res)
                return None
            return res
    except HTTPError as err:
        print("Ошибка Telegram", method, err.code, err.read().decode("utf-8", "ignore")[:300])
        return None
    except URLError as err:
        print("Сетевая ошибка Telegram", method, err.reason)
        return None


def tg_text_card(v):
    e = html.escape
    hook_text = v["desc"] if v["desc"] else v["title"]
    badge = "🇷🇺/🇺🇦" if v.get("ru_uk") else (f"[{v['region_tag']}]" if v.get("region_tag") else "")
    cap = (
        f"🃏 <b>{e(v['title'][:110])}</b> {e(badge)}\n"
        f"📝 <i>{e(hook_text[:220])}</i>\n\n"
        f"🚀 <b>{n(int(v['vph']))}</b> просм/ч · 👁 <b>{n(v['views'])}</b> · 💬 {v['er']:.1f}%\n"
        f"📺 {e(v['channel'])} · {fmt_age(v['age_h'])}\n"
        f"🔗 https://www.youtube.com/shorts/{v['id']}"
    )
    return cap[:1020]


def send_telegram(videos, now):
    if not (os.environ.get("TG_TOKEN") and os.environ.get("TG_CHAT_ID")):
        print("TG_* не заданы, в Telegram не отправляется")
        return
    chat = os.environ["TG_CHAT_ID"].strip()
    k = int(os.environ.get("TG_TOP", "5"))
    ru_uk_cnt = max(2, min(3, RU_UK_QUOTA_TG))

    fast = pick_with_ru_uk_guarantee(videos, lambda v: v["vph"], k, ru_uk_cnt)
    seen = {v["id"] for v in fast}
    remaining = [v for v in videos if v["id"] not in seen]
    top = pick_with_ru_uk_guarantee(remaining, lambda v: v["views"], k, ru_uk_cnt)

    sent_ok = 0
    for title, items in (("🚀 Быстрее всего набирают", fast), ("👁 Больше всего просмотров", top)):
        if tg("sendMessage", chat_id=chat, text=f"{LABEL}{title} · {now.strftime('%d.%m.%Y')}") is None:
            continue
        for v in items:
            resp = tg("sendPhoto", chat_id=chat, photo=v["thumb"], caption=tg_text_card(v), parse_mode="HTML")
            if resp is not None:
                sent_ok += 1
            time.sleep(1.2)
    print(f"Отправлено карточек в Telegram: {sent_ok}")


def main():
    if not API_KEY:
        sys.exit("Задай переменную YT_API_KEY")
    now = datetime.now(timezone.utc)
    targets = parse_regions_config()
    video_region_map = collect_ids_and_regions(now, targets)
    videos = fetch_videos(video_region_map, now)
    if not videos:
        print("Подходящих карточек за сутки не найдено")
        return
    body = build_report(videos, now)
    with open(REPORT_FILE, "w", encoding="utf-8") as f:
        f.write(body)
    print(f"Готово: {REPORT_FILE}, отобрано роликов: {len(videos)}")
    send_mail(body, now)
    send_telegram(videos, now)


if __name__ == "__main__":
    main()
