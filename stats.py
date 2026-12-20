#!/usr/bin/env python3
import os
import sys
import gzip
import glob
import re
import html
import argparse
from urllib.parse import unquote
from datetime import datetime, time
from collections import defaultdict

BOT_IP_PREFIXES = (
    "74.125.", "66.249.", "64.233.",
    "149.154.", "91.108.",
    "87.240.", "95.142.",
    "173.252.", "31.13.",
)

HUMAN_DEVICES = {"iPhone", "iPad", "Android", "Windows", "Mac", "Linux"}
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
MY_IPS_FILE = os.path.join(BASE_DIR, "my_ips.txt")
DEFAULT_IGNORE_IPS = {"212.118.37.164", "31.135.104.45"}

def load_my_ips() -> set:
    ips = set(DEFAULT_IGNORE_IPS)
    if os.path.exists(MY_IPS_FILE):
        try:
            with open(MY_IPS_FILE, "r", encoding="utf-8") as f:
                for line in f:
                    ip = line.strip()
                    if ip and not ip.startswith("#"):
                        ips.add(ip)
        except Exception:
            pass
    return ips

def add_my_ip(ip: str) -> bool:
    ip = ip.strip()
    if not ip:
        return False
    existing = load_my_ips()
    if ip in existing:
        return False
    with open(MY_IPS_FILE, "a", encoding="utf-8") as f:
        f.write(f"\n{ip}\n")
    return True

SECTIONS = {
    "photoprojects": {
        "title": "ФОТОПРОЕКТЫ (/photoprojects/)",
        "dir": os.path.join(BASE_DIR, "static", "images", "photoprojects")
    },
    "gallery": {
        "title": "УТРЕННИКИ (/gallery/)",
        "dir": os.path.join(BASE_DIR, "static", "images", "gallery")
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
    raise ValueError(f"Неверный формат даты: '{date_str}'. Используйте ДД.ММ.ГГГГ")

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


def collect_visits(dt_from=None, dt_to=None, my_ips=None):
    if my_ips is None:
        my_ips = load_my_ips()
    log_re = re.compile(
        r'^(?P<ip>\S+) \S+ \S+ \[(?P<time>[^\]]+)\] '
        r'"GET (?P<path>/[^?\s]*)(?:\?[^"\s]*)? HTTP/[^"]+" '
        r'(?P<status>\d{3}) \d+ "[^"]*" "(?P<ua>[^"]*)"'
    )
    proj_re = re.compile(r'^/(?P<section>photoprojects|gallery)/(?P<project>[^/]+)$')

    visits = {"photoprojects": defaultdict(list), "gallery": defaultdict(list)}
    ip_actions = defaultdict(set)

    for log_file in sorted(glob.glob(LOG_PATTERN)):
        opener = gzip.open if log_file.endswith(".gz") else open
        try:
            with opener(log_file, "rt", encoding="utf-8", errors="ignore") as f:
                for line in f:
                    m = log_re.search(line)
                    if m and m.group("status") == "200":
                        ip = m.group("ip")
                        dt = datetime.strptime(m.group("time").split()[0], "%d/%b/%Y:%H:%M:%S")
                        if (dt_from and dt < dt_from) or (dt_to and dt > dt_to):
                            continue
                        path = m.group("path")
                        if path == "/":
                            ip_actions[ip].add("home")
                        elif path in ("/photoproject_price", "/matinee_price"):
                            ip_actions[ip].add("price")
                        else:
                            pm = proj_re.match(path)
                            if pm:
                                visits[pm.group("section")][unquote(pm.group("project"))].append({
                                    "dt": dt,
                                    "ip": ip,
                                    "device": detect_device(m.group("ua"), ip, my_ips)
                                })
        except Exception:
            pass
    return visits, ip_actions

def build_sections_data(visits_data):
    visits, ip_actions = visits_data
    sections_data = []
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
                h_v = [x for x in v_list if x["device"] in HUMAN_DEVICES]
                o_v = [x for x in v_list if x["device"] == "Другое"]
                m_v = [x for x in v_list if x["device"] == "Мой IP"]
                b_v = [x for x in v_list if x["device"] == "Бот"]
                human_ips = {x["ip"] for x in h_v}
                u_h = len(human_ips)
                u_o = len({x["ip"] for x in o_v})
                u_m = len({x["ip"] for x in m_v})
                u_b = len({x["ip"] for x in b_v})
                last_r = h_v[0] if h_v else (o_v[0] if o_v else (v_list[0] if v_list else None))

                by_ip = defaultdict(list)
                for r in v_list:
                    by_ip[r["ip"]].append(r)

                ip_details = sorted(
                    [{
                        "ip": ip,
                        "dev": it[0]["device"],
                        "count": len(it),
                        "saw_price": "price" in ip_actions.get(ip, set()),
                        "saw_home": "home" in ip_actions.get(ip, set()),
                        "first": min(x["dt"] for x in it).strftime("%d.%m.%Y %H:%M"),
                        "last": max(x["dt"] for x in it).strftime("%d.%m.%Y %H:%M"),
                        "last_ts": max(x["dt"] for x in it).timestamp()
                    } for ip, it in by_ip.items()],
                    key=lambda x: x["last_ts"], reverse=True
                )

                price_count = sum(1 for ip in human_ips if "price" in ip_actions.get(ip, set()))
                any_home = any("home" in ip_actions.get(ip, set()) for ip in human_ips)

                all_folders.append({
                    "name": name, "created": mtime, "humans": u_h, "prices": price_count,
                    "others": u_o, "my": u_m, "bots": u_b,
                    "total_ips": u_h + u_o + u_m + u_b, "opens": len(v_list),
                    "last_dt": last_r["dt"].strftime("%d.%m.%Y %H:%M") if last_r else "-",
                    "last_dev": last_r["device"] if last_r else "-",
                    "any_price": price_count > 0, "any_home": any_home,
                    "details": ip_details
                })
        all_folders.sort(key=lambda x: (x["humans"] > 0, -x["created"].timestamp()))
        unvisited = sum(1 for x in all_folders if x["humans"] == 0)
        sections_data.append((sec_info["title"], len(all_folders), unvisited, all_folders))
    return sections_data

def render_html_report(sections_data: list, period_label: str) -> str:
    now_str = datetime.now().strftime("%d.%m.%Y %H:%M:%S")
    blocks = []
    row_idx = 0
    for title, total_cnt, unvisited_cnt, rows in sections_data:
        is_photoprojects = "photoprojects" in title
        sec_id = "sec-photoprojects" if is_photoprojects else "sec-gallery"
        link_prefix = "/photoprojects/" if is_photoprojects else "/gallery/"
        tr_list = []
        for r in rows:
            row_idx += 1
            det_id = f"det-{row_idx}"
            is_unvisited = (r["humans"] == 0)
            has_opens = (r["opens"] > 0)
            tr_cls = ' class="main-row unvisited"' if is_unvisited else ' class="main-row"'
            badge = '<span class="badge zero">(!) 0</span>' if is_unvisited else f'<span class="badge ok">{r["humans"]}</span>'
            price_cell = f'<span class="yes">{r["prices"]}</span>' if r["prices"] > 0 else '<span class="muted">0</span>'
            safe_name = html.escape(r["name"])
            c_dt = r["created"].strftime("%d.%m.%Y %H:%M")
            tags = ""
            if r["any_price"]:
                tags += '<span class="tag-mini" title="Смотрели цены">₽</span>'
            if r["any_home"]:
                tags += '<span class="tag-mini" title="Переходили на главную">🏠</span>'
            btn = f'<button class="det-btn" onclick="toggleDet(\'{det_id}\',this);event.stopPropagation()">▸ Детали</button>' if has_opens else '<span class="muted">—</span>'

            tr_list.append(
                f'<tr{tr_cls} onclick="toggleCard(this,\'{det_id}\')">'
                f'<td class="col-name">'
                f'<span class="name-wrap"><a href="{link_prefix}{safe_name}" target="_blank" onclick="event.stopPropagation()">{safe_name}</a>{tags}</span>'
                f'<span class="mob-right">{badge}<span class="mob-arr">▾</span></span>'
                f'</td>'
                f'<td data-label="Создана">{c_dt}</td>'
                f'<td class="col-humans" data-label="Люди">{badge}</td>'
                f'<td data-label="Цены">{price_cell}</td>'
                f'<td data-label="Другое">{r["others"]}</td>'
                f'<td data-label="Мои">{r["my"]}</td>'
                f'<td data-label="Боты">{r["bots"]}</td>'
                f'<td data-label="Всего IP"><b>{r["total_ips"]}</b></td>'
                f'<td data-label="Открытий">{r["opens"]}</td>'
                f'<td data-label="Последний визит">{r["last_dt"]}</td>'
                f'<td data-label="Устройство">{html.escape(r["last_dev"])}</td>'
                f'<td class="col-btn">{btn}</td>'
                f"</tr>"
            )
            if has_opens:
                sub_rows = "".join(
                    f'<tr><td data-label="IP">{html.escape(d["ip"])}</td>'
                    f'<td data-label="Устройство">{html.escape(d["dev"])}</td>'
                    f'<td data-label="Открытий">{d["count"]}</td>'
                    f'<td data-label="Цены">{"<span class=yes>✓ Да</span>" if d["saw_price"] else "<span class=muted>—</span>"}</td>'
                    f'<td data-label="Главная">{"<span class=yes>✓ Да</span>" if d["saw_home"] else "<span class=muted>—</span>"}</td>'
                    f'<td data-label="Первый">{d["first"]}</td>'
                    f'<td data-label="Последний">{d["last"]}</td></tr>'
                    for d in r["details"]
                )
                tr_list.append(
                    f'<tr id="{det_id}" class="det-row" style="display:none"><td colspan="12">'
                    f'<table class="sub-table"><thead><tr>'
                    f"<th>IP-адрес</th><th>Устройство</th><th>Открытий</th><th>Цены</th><th>Главная</th><th>Первый визит</th><th>Последний визит</th>"
                    f"</tr></thead><tbody>{sub_rows}</tbody></table></td></tr>"
                )
        blocks.append(
            f'<div id="{sec_id}" class="section-block">'
            f"<h2>{html.escape(title)}{html.escape(period_label)}</h2>"
            f'<p class="meta">Всего папок: <b>{total_cnt}</b> | Открывали люди: <b>{total_cnt - unvisited_cnt}</b> | '
            f'НЕ ОТКРЫВАЛИ: <b class="red">{unvisited_cnt}</b></p>'
            f'<div class="table-wrap"><table class="main-table"><thead><tr>'
            f"<th>Папка</th><th>Создана</th><th>Люди</th><th>Цены</th><th>Другое</th><th>Мои</th>"
            f"<th>Боты</th><th>Всего IP</th><th>Открытий</th><th>Последний визит</th><th>Устройство</th><th>Подробно</th>"
            f"</tr></thead><tbody>{''.join(tr_list)}</tbody></table></div>"
            f"</div>"
        )
    css = (
        '*{box-sizing:border-box}'
        'body{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;margin:16px;background:#f5f6f8;color:#222}'
        '.top{display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:12px;margin-bottom:15px}'
        '.controls{display:flex;align-items:center;flex-wrap:wrap;gap:10px}'
        '.chk{display:flex;align-items:center;gap:6px;font-size:14px;cursor:pointer;user-select:none;background:#fff;padding:7px 10px;border:1px solid #ccc;border-radius:6px}'
        '.chk input{width:16px;height:16px;margin:0;cursor:pointer}'
        'h1{font-size:20px;margin:0}h2{font-size:17px;margin:24px 0 6px}.meta{margin:0 0 10px;font-size:14px}'
        '.red{color:#c5221f}.muted{color:#999}.yes{color:#137333;font-weight:600}'
        '#search{padding:8px 12px;border:1px solid #ccc;border-radius:6px;font-size:14px;width:220px}'
        '.table-wrap{overflow-x:auto;background:#fff;border-radius:8px;box-shadow:0 1px 3px rgba(0,0,0,0.08)}'
        'table{width:100%;border-collapse:collapse;font-size:13px}'
        'th,td{padding:8px 10px;text-align:left;border-bottom:1px solid #eee}th{background:#f1f3f4;font-weight:600;white-space:nowrap}'
        'tr.unvisited{background:#fff4f3}a{color:#1a73e8;text-decoration:none}a:hover{text-decoration:underline}'
        '.name-wrap{display:inline-flex;align-items:center;gap:5px}'
        '.tag-mini{background:#e8f0fe;color:#1967d2;font-size:11px;padding:1px 5px;border-radius:4px;font-weight:600}'
        '.mob-right{display:none}'
        '.badge{padding:2px 8px;border-radius:10px;font-weight:600;font-size:12px;display:inline-block}'
        '.badge.zero{background:#fce8e6;color:#c5221f}.badge.ok{background:#e6f4ea;color:#137333}'
        '.det-btn{padding:4px 10px;border:1px solid #ccc;background:#fff;border-radius:5px;cursor:pointer;font-size:12px}'
        '.det-btn:hover{background:#f1f3f4}.det-row td{background:#fafbfc;padding:10px 14px}'
        '.sub-table{width:auto;min-width:620px;background:#fff;border:1px solid #e0e0e0;border-radius:6px}'
        '.sub-table th{background:#eef1f5;font-size:12px;padding:6px 10px}.sub-table td{font-size:12px;padding:6px 10px}'
        '@media(max-width:768px){'
        'body{margin:10px}h1{font-size:18px}.controls{width:100%}#search{width:100%}'
        '.table-wrap{background:transparent;box-shadow:none;overflow:visible}'
        '.main-table thead{display:none}'
        '.main-table,.main-table tbody,.main-table tr,.main-table td{display:block;width:100%}'
        '.main-table tr.main-row{background:#fff;border-radius:8px;padding:8px 12px;margin-bottom:6px;box-shadow:0 1px 2px rgba(0,0,0,0.06);border:1px solid #e6e8ec;cursor:pointer}'
        '.main-table tr.main-row.unvisited{background:#fff5f5;border-color:#f5c2c0}'
        '.main-table tr.main-row td{display:none;justify-content:space-between;align-items:center;padding:4px 0;border-bottom:1px dashed #eee;font-size:13px}'
        '.main-table tr.main-row.expanded td{display:flex}'
        '.main-table tr.main-row td.col-name{display:flex;justify-content:space-between;align-items:center;font-size:14px;font-weight:600;border-bottom:none;padding:2px 0;gap:8px}'
        '.main-table tr.main-row.expanded td.col-name{border-bottom:1px solid #eee;padding-bottom:7px;margin-bottom:4px}'
        '.name-wrap{overflow:hidden}.name-wrap a{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}'
        '.mob-right{display:flex;align-items:center;gap:6px;flex-shrink:0}'
        '.mob-arr{color:#888;font-size:12px;transition:transform 0.15s}'
        '.main-table tr.main-row.expanded .mob-arr{transform:rotate(180deg)}'
        '.main-table tr.main-row.expanded td.col-humans,.main-table tr.main-row.expanded td.col-btn{display:none}'
        '.main-table tr.main-row td:nth-last-child(2){border-bottom:none}'
        '.main-table tr.main-row td::before{content:attr(data-label);color:#666;font-size:12px}'
        '.main-table tr.main-row td.col-name::before{display:none}'
        '.det-row{margin-top:-6px;margin-bottom:6px;border-radius:0 0 8px 8px;border:1px solid #e0e0e0;border-top:none}'
        '.det-row td{padding:8px}'
        '.sub-table{min-width:0;width:100%;border:none}'
        '.sub-table thead{display:none}'
        '.sub-table tr{border-bottom:1px solid #e5e5e5;padding:6px 0;margin-bottom:4px}'
        '.sub-table tr:last-child{border-bottom:none;margin-bottom:0}'
        '.sub-table td{display:flex;justify-content:space-between;padding:2px 0;border:none;font-size:12px}'
        '.sub-table td::before{content:attr(data-label);color:#666}'
        '}'
    )
    js = (
        "function filterRows(){const q=document.getElementById('search').value.toLowerCase();"
        "document.querySelectorAll('tr.main-row').forEach(tr=>{"
        "const show=tr.cells[0].innerText.toLowerCase().includes(q);tr.style.display=show?'':'none';"
        "const next=tr.nextElementSibling;if(next&&next.classList.contains('det-row')&&!show)next.style.display='none';});}"
        "function toggleDet(id,btn){const row=document.getElementById(id);if(!row)return;"
        "const open=row.style.display==='none';row.style.display=open?'':'none';if(btn)btn.innerText=open?'▾ Скрыть':'▸ Детали';}"
        "function toggleCard(tr,detId){if(window.innerWidth>768)return;"
        "const exp=tr.classList.toggle('expanded');"
        "const row=document.getElementById(detId);if(row)row.style.display=exp?'':'none';}"
        "function toggleSec(id,cb){const el=document.getElementById(id);"
        "if(el)el.style.display=cb.checked?'':'none';localStorage.setItem('vis_'+id,cb.checked?'1':'0');}"
        "window.addEventListener('DOMContentLoaded',()=>{"
        "['sec-photoprojects','sec-gallery'].forEach(id=>{"
        "const v=localStorage.getItem('vis_'+id);const cb=document.getElementById('cb_'+id);"
        "if(v!==null&&cb){cb.checked=(v==='1');toggleSec(id,cb);}});});"
    )
    return (
        f'<!DOCTYPE html><html lang="ru"><head><meta charset="UTF-8">'
        f'<meta name="viewport" content="width=device-width,initial-scale=1.0">'
        f'<meta name="robots" content="noindex,nofollow">'
        f"<title>Статистика посещений - my82.ru</title><style>{css}</style></head><body>"
        f'<div class="top"><h1>Статистика папок (обновлено: {now_str})</h1>'
        f'<div class="controls">'
        f'<label class="chk"><input type="checkbox" id="cb_sec-photoprojects" checked onchange="toggleSec(\'sec-photoprojects\',this)"> Фотопроекты</label>'
        f'<label class="chk"><input type="checkbox" id="cb_sec-gallery" checked onchange="toggleSec(\'sec-gallery\',this)"> Утренники</label>'
        f'<input type="text" id="search" placeholder="Поиск по имени папки..." onkeyup="filterRows()">'
        f'</div></div>'
        f"{''.join(blocks)}<script>{js}</script></body></html>"
    )




def generate_live_html(date_from: str = None, date_to: str = None) -> str:
    dt_from = parse_date(date_from, is_end=False) if date_from else None
    dt_to = parse_date(date_to, is_end=True) if date_to else None
    period_label = ""
    if dt_from or dt_to:
        f_str = dt_from.strftime("%d.%m.%Y") if dt_from else "начала"
        t_str = dt_to.strftime("%d.%m.%Y") if dt_to else "настоящего момента"
        period_label = f" [Период: с {f_str} по {t_str}]"
    visits = collect_visits(dt_from, dt_to, load_my_ips())
    sections_data = build_sections_data(visits)
    return render_html_report(sections_data, period_label)

def main():
    help_epilog = (
        "Примеры использования:\n"
        "  ./stats.py                                   Общая таблица по всем папкам\n"
        "  ./stats.py 73-08-Iwanna                      Детали по конкретной папке\n"
        "  ./stats.py --from 18.12.2026                 Статистика начиная с 18.12.2026\n"
        "  ./stats.py --from 10.12.2026 --to 18.12.2026 Статистика за период дат\n"
    )
    parser = argparse.ArgumentParser(
        description="Статистика посещений фотопроектов и галерей.",
        epilog=help_epilog,
        formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("project", nargs="?", help="Имя папки для детального отчёта")
    parser.add_argument("--from", dest="date_from", metavar="ДД.ММ.ГГГГ", help="Начальная дата")
    parser.add_argument("--to", dest="date_to", metavar="ДД.ММ.ГГГГ", help="Конечная дата")
    parser.add_argument("--ignore-ip", action="append", default=[], metavar="IP", help="Дополнительный ваш IP")
    args = parser.parse_args()

    my_ips = load_my_ips() | set(args.ignore_ip)
    try:
        dt_from = parse_date(args.date_from, is_end=False) if args.date_from else None
        dt_to = parse_date(args.date_to, is_end=True) if args.date_to else None
    except ValueError as e:
        print(f"Ошибка: {e}")
        sys.exit(1)

    visits, _ = collect_visits(dt_from, dt_to, my_ips)
    period_label = ""
    if dt_from or dt_to:
        f_str = dt_from.strftime("%d.%m.%Y") if dt_from else "начала"
        t_str = dt_to.strftime("%d.%m.%Y") if dt_to else "настоящего момента"
        period_label = f" [Период: с {f_str} по {t_str}]"

    if args.project:
        target = args.project
        found = False
        for sec_key, sec_info in SECTIONS.items():
            records = visits[sec_key].get(target, [])
            if records or os.path.isdir(os.path.join(sec_info["dir"], target)):
                found = True
                by_ip = defaultdict(list)
                for r in records:
                    by_ip[r["ip"]].append(r)
                h_ips = {r["ip"] for r in records if r["device"] in HUMAN_DEVICES}
                o_ips = {r["ip"] for r in records if r["device"] == "Другое"}
                m_ips = {r["ip"] for r in records if r["device"] == "Мой IP"}
                b_ips = {r["ip"] for r in records if r["device"] == "Бот"}
                tot = len(h_ips) + len(o_ips) + len(m_ips) + len(b_ips)
                print(f"\n=== {sec_info['title']} -> {target}{period_label} | Людей: {len(h_ips)} | Другое: {len(o_ips)} | Мои: {len(m_ips)} | Ботов: {len(b_ips)} | Всего IP: {tot} | Открытий: {len(records)} ===")
                if not by_ip:
                    print("За выбранный период по этой ссылке никто не заходил.")
                else:
                    grouped = sorted(
                        [{"ip": ip, "count": len(it), "first": min(x["dt"] for x in it), "last": max(x["dt"] for x in it), "dev": it[-1]["device"]} for ip, it in by_ip.items()],
                        key=lambda x: x["last"], reverse=True
                    )
                    print(f"{'IP-адрес':<18} {'Устройство':<12} {'Открытий':<10} {'Первый визит':<18} {'Последний визит'}")
                    print("-" * 82)
                    for g in grouped:
                        print(f"{g['ip']:<18} {g['dev']:<12} {g['count']:<10} {g['first'].strftime('%d.%m.%Y %H:%M'):<18} {g['last'].strftime('%d.%m.%Y %H:%M')}")
        if not found:
            print(f"\nПапка '{target}' не найдена ни в photoprojects, ни в gallery.")
        sys.exit(0)

    for title, total_cnt, unvisited, all_folders in build_sections_data((visits, {})):
        print(f"\n==================== {title}{period_label} ====================")
        print(f"Всего папок: {total_cnt} | Открывали люди: {total_cnt - unvisited} | НЕ ОТКРЫВАЛИ: {unvisited}\n")
        print(f"{'Папка':<30} {'Создана':<17} {'Люди':<6} {'Цены':<6} {'Другое':<8} {'Мои':<5} {'Боты':<6} {'Всего IP':<10} {'Открытий':<10} {'Последний визит':<17} {'Устройство'}")
        print("-" * 131)
        for r in all_folders:
            n_col = f"{'(!) ' if r['humans'] == 0 else '    '}{r['name']}"
            print(f"{n_col:<30} {r['created'].strftime('%d.%m.%Y %H:%M'):<17} {r['humans']:<6} {r['prices']:<6} {r['others']:<8} {r['my']:<5} {r['bots']:<6} {r['total_ips']:<10} {r['opens']:<10} {r['last_dt']:<17} {r['last_dev']}")

if __name__ == "__main__":
    main()
