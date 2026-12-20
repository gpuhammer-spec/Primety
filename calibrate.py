#!/usr/bin/env python3
"""
Калибровка: как скрипт оценивает настоящие ролики.
Ключ YouTube НЕ нужен, лимит не тратится (скачиваются только превью).

Переменные окружения:
  CARD_IDS   ссылки или id роликов, которые ТОЧНО текстовые карточки (через запятую или с новой строки)
  VIDEO_IDS  ссылки или id обычных видео, которые скрипт ошибочно принял за карточки

Результат: подробные цифры в логе и картинка calibration.png (4 кадра каждого ролика,
рамка показывает, какую часть кадра анализирует скрипт).
"""
import os
import re
import sys

os.environ.setdefault("YT_API_KEY", "x")
import cards_alltime as c  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402

HQ_URL = os.environ.get("HQ_URL", "https://i.ytimg.com/vi/{id}/hqdefault.jpg")


def parse(text):
    out = []
    for x in re.split(r"[,\s]+", text or ""):
        x = x.strip()
        if not x:
            continue
        m = re.search(r"(?:shorts/|v=|youtu\.be/)([\w-]{11})", x)
        out.append(m.group(1) if m else x)
    return out


def analyse(vid, label, rows):
    urls = [HQ_URL.format(id=vid)] + [c.FRAME_URL.format(id=vid, n=n) for n in (1, 2, 3)]
    imgs = [c._load_img(u) for u in urls]
    print(f"\n=== {label}: {vid}")
    for i, im in enumerate(imgs):
        if im is None:
            print(f"  кадр {i}: НЕ СКАЧАЛСЯ ({urls[i]})")
        else:
            print(f"  кадр {i}: размер {im.size[0]}x{im.size[1]}")
    c.PARTS.pop(vid, None)
    p = c.card_parts(urls[0], vid)
    if p is None:
        score = None
        print("  ИТОГ: превью не скачалось")
    else:
        score = p["score"]
        mot = "нет данных" if p["motion"] is None else f"{p['motion']:.1f}"
        print(f"  плотность текста {p['dens']:.3f} (фактор {p['text_f']:.2f}), "
              f"движение между кадрами {mot} (фактор неподвижности {p['static_f']:.2f}), "
              f"однотонный фон {p['flat_f']:.2f}")
        verdict = "КАРТОЧКА" if score >= c.CARD_FLAT else "не карточка"
        print(f"  ИТОГ: оценка {score:.2f} (порог {c.CARD_FLAT}) -> {verdict}")
    rows.append((label, vid, imgs, score))


def sheet(rows):
    th = 270
    cells = []
    for label, vid, imgs, score in rows:
        row = []
        for im in imgs:
            if im is None:
                row.append(Image.new("RGB", (360, th), (80, 80, 80)))
                continue
            w, h = im.size
            k = th / h
            im2 = im.resize((int(w * k), th))
            d = ImageDraw.Draw(im2)
            W2 = im2.size[0]
            d.rectangle([int(W2 * 0.30), int(th * 0.08), int(W2 * 0.70), int(th * 0.92)], outline=(255, 0, 0), width=2)
            row.append(im2)
        cells.append((label, vid, score, row))
    width = max(sum(i.size[0] + 6 for i in r) for _, _, _, r in cells) + 10
    out = Image.new("RGB", (width, (th + 28) * len(cells)), (30, 30, 30))
    d = ImageDraw.Draw(out)
    y = 0
    for label, vid, score, row in cells:
        d.text((6, y + 6), f"{label} {vid}  оценка={None if score is None else round(score, 2)}", fill=(255, 255, 255))
        x = 4
        for im in row:
            out.paste(im, (x, y + 24))
            x += im.size[0] + 6
        y += th + 28
    out.save("calibration.png")
    print("\nГотово: calibration.png")


def main():
    cards, videos = parse(os.environ.get("CARD_IDS")), parse(os.environ.get("VIDEO_IDS"))
    if not (cards or videos):
        sys.exit("Укажи CARD_IDS и/или VIDEO_IDS")
    rows = []
    for v in cards:
        analyse(v, "ЭТАЛОН-КАРТОЧКА", rows)
    for v in videos:
        analyse(v, "ОШИБОЧНОЕ ВИДЕО", rows)
    sheet(rows)


if __name__ == "__main__":
    main()
