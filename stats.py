#!/usr/bin/env python3
import os
import sys
import gzip
import glob
import re
import argparse
from urllib.parse import unquote
from datetime import datetime, time
from collections import defaultdict

# Ваши собственные IP-адреса
IGNORE_IPS = {
    "212.118.37.164",
}

# Префиксы IP-подсетей, принадлежащих серверам Google, Telegram, VK, Meta (превью ссылок и краулеры)
BOT_IP_PREFIXES = (
    "74.125.",   # Google (Proxy / Preview / Crawlers)
    "66.249.",   # Googlebot
    "64.233.",   # Google
    "149.154.",  # Telegram Link Preview
    "91.108.",   # Telegram Link Preview
    "87.240.",   # VK Link Preview
    "95.142.",   # VK Link Preview
    "173.252.",  # Meta (WhatsApp / Instagram / Facebook Preview)
    "31.13.",    # Meta
)

HUMAN_DEVICES = {"iPhone", "iPad", "Android", "Windows", "Mac", "Linux"}

SECTIONS = {
    "photoprojects": {
        "title": "ФОТОПРОЕКТЫ (/photoprojects/)",
        "dir": "/root/testflaskProject/static/images/photoprojects"
    },
    "gallery": {
        "title": "ГАЛЕРЕИ (/gallery/)",
        "dir": "/root/testflaskProject/static/images/gallery"
    }
}
LOG_PATTERN = "/var/log/nginx/access.log*"

def parse_date(date_str: str, is_end: bool = False) -> datetime:
    for fmt in ("%d.%m.%Y", "%Y-%m-%d"):
        try:
            d = datetime.strptime(date_str, fmt).date()
            return datetime.combine(d, time.max if is_end else time.min)
        except ValueError:
            continue
    raise ValueError(f"Неверный формат даты: '{date_str}'. Используйте ДД.ММ.ГГГГ (например, 18.12.2026)")

def detect_device(ua: str, ip: str = "", my_ips: set = None) -> str:
    if my_ips and ip in my_ips:
        return "Мой IP"
    if ip.startswith(BOT_IP_PREFIXES):
        return "Бот"
    u = ua.lower()
    bot_keywords = (
        "bot", "crawler", "spider", "yandex", "google", "bing", "slurp",
        "duckduck", "baidu", "telegram", "whatsapp", "vkshare", "facebookexternalhit",
        "preview", "proxy", "curl", "wget", "python", "httpx", "aiohttp"
    )
    if any(k in u for k in bot_keywords):
        return "Бот"
    if "iphone" in u:
        return "iPhone"
    if "ipad" in u:
        return "iPad"
    if "android" in u:
        return "Android"
    if "windows" in u:
        return "Windows"
    if "macintosh" in u or "mac os" in u:
        return "Mac"
    if "linux" in u:
        return "Linux"
    return "Другое"

help_epilog = """
Примеры использования:
  ./stats.py                             Общая таблица по всем папкам за всё время
  ./stats.py 73-08-Iwanna                Детальная статистика по конкретной папке (IP, устройства, время)
  ./stats.py --from 18.12.2026           Статистика начиная с 18 декабря 2026 года
  ./stats.py --from 10.12.2026 --to 18.12.2026   Статистика за конкретный период дат
  ./stats.py 73-08-Iwanna --from 18.12.2026      Детали по папке начиная с указанной даты
  ./stats.py --ignore-ip 1.2.3.4         Добавить ещё один свой IP-адрес на один запуск

Обозначения в таблице:
  (!)       Папку ещё не открывал ни один живой посетитель (Люди = 0)
  Люди      Уникальные IP реальных пользователей (телефоны и ПК)
  Другое    Уникальные IP с нестандартным User-Agent
  Мои       Уникальные IP из списка IGNORE_IPS (ваши собственные проверки)
  Боты      Поисковые краулеры и превью-боты мессенджеров (Google, Яндекс, Telegram, VK, WhatsApp)
  Всего IP  Сумма уникальных посетителей (Люди + Другое + Мои + Боты)
  Открытий  Общее количество загрузок страницы (включая повторные открытия с одного IP)
"""

parser = argparse.ArgumentParser(
    description="Статистика посещений фотопроектов (/photoprojects/) и галерей (/gallery/).",
    epilog=help_epilog,
    formatter_class=argparse.RawDescriptionHelpFormatter
)
parser.add_argument("project", nargs="?", help="Имя конкретной папки для детального отчёта (необязательно)")
parser.add_argument("--from", dest="date_from", metavar="ДД.ММ.ГГГГ", help="Начальная дата выборки (включительно)")
parser.add_argument("--to", dest="date_to", metavar="ДД.ММ.ГГГГ", help="Конечная дата выборки (включительно)")
parser.add_argument("--ignore-ip", action="append", default=[], metavar="IP", help="Дополнительный ваш IP для пометки как 'Мой IP'")
args = parser.parse_args()

my_ips = IGNORE_IPS | set(args.ignore_ip)

try:
    dt_from = parse_date(args.date_from, is_end=False) if args.date_from else None
    dt_to = parse_date(args.date_to, is_end=True) if args.date_to else None
except ValueError as e:
    print(f"Ошибка: {e}")
    sys.exit(1)

log_re = re.compile(
    r'^(?P<ip>\S+) \S+ \S+ \[(?P<time>[^\]]+)\] '
    r'"GET /(?P<section>photoprojects|gallery)/(?P<project>[^/\s?]+) HTTP/[^"]+" '
    r'(?P<status>\d{3}) \d+ "[^"]*" "(?P<ua>[^"]*)"'
)

visits = {
    "photoprojects": defaultdict(list),
    "gallery": defaultdict(list)
}

for log_file in sorted(glob.glob(LOG_PATTERN)):
    opener = gzip.open if log_file.endswith(".gz") else open
    try:
        with opener(log_file, "rt", encoding="utf-8", errors="ignore") as f:
            for line in f:
                m = log_re.search(line)
                if m and m.group("status") == "200":
                    ip = m.group("ip")
                    dt = datetime.strptime(m.group("time").split()[0], "%d/%b/%Y:%H:%M:%S")
                    if dt_from and dt < dt_from:
                        continue
                    if dt_to and dt > dt_to:
                        continue
                    project_name = unquote(m.group("project"))
                    visits[m.group("section")][project_name].append({
                        "dt": dt,
                        "ip": ip,
                        "device": detect_device(m.group("ua"), ip, my_ips)
                    })
    except Exception as e:
        print(f"Ошибка чтения {log_file}: {e}")

period_label = ""
if dt_from or dt_to:
    f_str = dt_from.strftime("%d.%m.%Y") if dt_from else "начала"
    t_str = dt_to.strftime("%d.%m.%Y") if dt_to else "настоящего момента"
    period_label = f" [Период: с {f_str} по {t_str}]"

# Детальный отчёт по конкретной папке
if args.project:
    target = args.project
    found = False
    for sec_key, sec_info in SECTIONS.items():
        records = visits[sec_key].get(target, [])
        folder_exists = os.path.isdir(os.path.join(sec_info["dir"], target))
        if records or folder_exists:
            found = True
            by_ip = defaultdict(list)
            for r in records:
                by_ip[r["ip"]].append(r)

            human_ips = {r["ip"] for r in records if r["device"] in HUMAN_DEVICES}
            other_ips = {r["ip"] for r in records if r["device"] == "Другое"}
            my_visit_ips = {r["ip"] for r in records if r["device"] == "Мой IP"}
            bot_ips = {r["ip"] for r in records if r["device"] == "Бот"}
            total_ips = len(human_ips) + len(other_ips) + len(my_visit_ips) + len(bot_ips)

            print(f"\n=== {sec_info['title']} -> {target}{period_label} | Людей: {len(human_ips)} | Другое: {len(other_ips)} | Мои: {len(my_visit_ips)} | Ботов: {len(bot_ips)} | Всего IP: {total_ips} | Открытий: {len(records)} ===")
            if not by_ip:
                print("За выбранный период по этой ссылке никто не заходил.")
            else:
                grouped = []
                for ip, items in by_ip.items():
                    items.sort(key=lambda x: x["dt"])
                    grouped.append({
                        "ip": ip,
                        "count": len(items),
                        "first_dt": items[0]["dt"],
                        "last_dt": items[-1]["dt"],
                        "device": items[-1]["device"]
                    })
                grouped.sort(key=lambda x: x["last_dt"], reverse=True)

                print(f"{'IP-адрес':<18} {'Устройство':<12} {'Открытий':<10} {'Первый визит':<18} {'Последний визит'}")
                print("-" * 82)
                for g in grouped:
                    print(f"{g['ip']:<18} {g['device']:<12} {g['count']:<10} {g['first_dt'].strftime('%d.%m.%Y %H:%M'):<18} {g['last_dt'].strftime('%d.%m.%Y %H:%M')}")
    if not found:
        print(f"\nПапка '{target}' не найдена ни в photoprojects, ни в gallery.")
    sys.exit(0)

# Общий отчёт по обоим разделам
for sec_key, sec_info in SECTIONS.items():
    base_dir = sec_info["dir"]
    if not os.path.isdir(base_dir):
        continue

    all_folders = []
    for name in os.listdir(base_dir):
        full_path = os.path.join(base_dir, name)
        if os.path.isdir(full_path):
            mtime = datetime.fromtimestamp(os.path.getmtime(full_path))
            v_list = sorted(visits[sec_key].get(name, []), key=lambda x: x["dt"], reverse=True)

            human_visits = [x for x in v_list if x["device"] in HUMAN_DEVICES]
            other_visits = [x for x in v_list if x["device"] == "Другое"]
            my_visits = [x for x in v_list if x["device"] == "Мой IP"]
            bot_visits = [x for x in v_list if x["device"] == "Бот"]

            unique_humans = len({x["ip"] for x in human_visits})
            unique_others = len({x["ip"] for x in other_visits})
            unique_my = len({x["ip"] for x in my_visits})
            unique_bots = len({x["ip"] for x in bot_visits})
            total_unique_ips = unique_humans + unique_others + unique_my + unique_bots

            last_record = human_visits[0] if human_visits else (other_visits[0] if other_visits else (v_list[0] if v_list else None))

            all_folders.append({
                "name": name,
                "created": mtime,
                "humans": unique_humans,
                "others": unique_others,
                "my": unique_my,
                "bots": unique_bots,
                "total_ips": total_unique_ips,
                "opens": len(v_list),
                "last_dt": last_record["dt"].strftime("%d.%m.%Y %H:%M") if last_record else "—",
                "last_dev": last_record["device"] if last_record else "—"
            })

    all_folders.sort(key=lambda x: (x["humans"] > 0, -x["created"].timestamp()))

    unvisited = sum(1 for x in all_folders if x["humans"] == 0)
    print(f"\n==================== {sec_info['title']}{period_label} ====================")
    print(f"Всего папок: {len(all_folders)} | Открывали люди: {len(all_folders) - unvisited} | НЕ ОТКРЫВАЛИ: {unvisited}\n")
    print(f"{'Папка':<30} {'Создана':<17} {'Люди':<6} {'Другое':<8} {'Мои':<5} {'Боты':<6} {'Всего IP':<10} {'Открытий':<10} {'Последний визит':<17} {'Устройство'}")
    print("-" * 125)
    for row in all_folders:
        mark = "(!) " if row["humans"] == 0 else "    "
        name_col = f"{mark}{row['name']}"
        print(f"{name_col:<30} {row['created'].strftime('%d.%m.%Y %H:%M'):<17} {row['humans']:<6} {row['others']:<8} {row['my']:<5} {row['bots']:<6} {row['total_ips']:<10} {row['opens']:<10} {row['last_dt']:<17} {row['last_dev']}")
