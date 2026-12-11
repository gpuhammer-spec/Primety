#!/usr/bin/env python3
"""
Ежедневный отчёт: самые популярные русскоязычные Shorts про приметы, поверья, мистику.
Только стандартная библиотека Python 3.8+, ничего устанавливать не нужно.

Переменные окружения:
  YT_API_KEY   (обязательно) ключ YouTube Data API v3
  DAYS         за сколько дней искать популярные (по умолчанию 7)
  TOP          сколько роликов в каждом списке (по умолчанию 10)
  SMTP_USER    (для почты) адрес Gmail отправителя
  SMTP_PASS    (для почты) пароль приложения Gmail (не обычный пароль)
  MAIL_TO      (для почты) куда слать отчёт

Результат: report.html рядом со скриптом (+ письмо, если заданы SMTP_*).
"""
import html
import io
import json
import os
import re
import smtplib
import ssl
import sys
from datetime import datetime, timedelta, timezone
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from urllib.error import HTTPError
from urllib.parse import urlencode
import time
from urllib.request import Request, urlopen

API_KEY = os.environ.get("YT_API_KEY", "")
DAYS = int(os.environ.get("DAYS", "7"))
TOP = int(os.environ.get("TOP", "10"))

QUERIES = [
    "приметы",
    "народные приметы на сегодня",
    "поверья",
    "что нельзя делать сегодня",
    "приметы и поверья",
    "мистика приметы",
    "защита от сглаза оберег",
    "что носить с собой для удачи",
    "запреты по народным приметам",
]

if os.environ.get("QUERY_LIST"):
    QUERIES = [("" if q.strip() == "*" else q.strip()) for q in os.environ["QUERY_LIST"].split("|")]
REPORT_FILE = os.environ.get("REPORT_FILE", "report.html")
CARD_ONLY = os.environ.get("CARD_ONLY") == "1"          # только текстовые карточки
CARD_FLAT = float(os.environ.get("CARD_FLAT", "0.70"))   # порог «ровного фона» (0..1)
MAX_DUR = int(os.environ.get("MAX_DUR", "60"))           # макс. длина ролика, сек
MIN_VIEWS = int(os.environ.get("MIN_VIEWS", "1"))        # мин. просмотров
MIN_CARDS = int(os.environ.get("MIN_CARDS", "0"))        # гарантировать минимум карточек (берём самые «карточные» из отсеянных)
BLOCK_SCRIPTS = os.environ.get("BLOCK_SCRIPTS") == "1"   # отсечь арабскую, индийскую, азиатскую письменность
# письменности: арабская, иврит, индийские, тайская, лаосская, тибетская, бирманская, кхмерская, китайская/японская/корейская
BLOCKED = re.compile(
    "[\u0590-\u05FF\u0600-\u06FF\u0750-\u077F\uFB1D-\uFDFF\uFE70-\uFEFF"
    "\u0900-\u0DFF\u0E00-\u0EFF\u0F00-\u109F\u1780-\u17FF"
    "\u3040-\u30FF\u3400-\u4DBF\u4E00-\u9FFF\uAC00-\uD7AF]")
# языки, которые отсекаем, если у ролика указан язык (латиницей пишут индонезийский, тагальский, турецкий и др.)
BLOCK_LANGS = set(os.environ.get(
    "BLOCK_LANGS", "ar,fa,ur,he,hi,bn,ta,te,ml,kn,mr,gu,pa,ne,si,th,lo,my,km,vi,id,ms,tl,fil,zh,ja,ko,tr,az,uz,kk"
).replace(" ", "").split(","))
LABEL = os.environ.get("LABEL", "")

API = "https://www.googleapis.com/youtube/v3/"
CYR = re.compile(r"[а-яА-ЯёЁ]")


def call(endpoint, **params):
