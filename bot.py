#!/usr/bin/env python3
import os
import re
import ssl
import time
import json
import socket
import shutil
import subprocess
import urllib.request
from urllib.parse import unquote
from datetime import datetime, date
import stats

# ВСТАВЬТЕ ВАШИ ДАННЫЕ ОТ @BotFather И @userinfobot:
SECRET_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bot_secret.txt")
with open(SECRET_FILE, "r", encoding="utf-8") as _f:
    _lines = [line.strip() for line in _f if line.strip() and not line.startswith("#")]
BOT_TOKEN = _lines[0]
ADMIN_ID = int(_lines[1])

SITE_URL = "https://my82.ru"
DOMAIN = "my82.ru"
ACCESS_LOG = "/var/log/nginx/access.log"
STATE_FILE = "/tmp/my82_bot_state.json"
CHECK_INTERVAL = 300  # Проверка логов и здоровья раз в 5 минут (300 сек)

LOG_RE = re.compile(
    r'^(?P<ip>\S+) \S+ \S+ \[(?P<time>[^\]]+)\] '
    r'"GET (?P<path>/[^?\s]*)(?:\?[^"\s]*)? HTTP/[^"]+" '
    r'(?P<status>\d{3}) \d+ "[^"]*" "(?P<ua>[^"]*)"'
)
PROJ_RE = re.compile(r'^/(?P<section>photoprojects|gallery)/(?P<project>[^/]+)$')

def tg_api(method: str, payload: dict = None, timeout: int = 35):
    url = f"https://telegram.org{BOT_TOKEN}/{method}"
    data = json.dumps(payload).encode("utf-8") if payload else None
    headers = {"Content-Type": "application/json"} if payload else {}
    req = urllib.request.Request(url, data=data, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception:
        return None

def main_keyboard():
    return {
        "keyboard": [
            [{"text": "📊 Сводка сегодня"}, {"text": "❗️ Непросмотренные"}],
            [{"text": "🩺 Сервер"}]
        ],
        "resize_keyboard": True
    }

def send_msg(text: str, reply_markup: dict = None):
    payload = {
        "chat_id": ADMIN_ID,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
        "reply_markup": reply_markup or main_keyboard()
    }
    tg_api("sendMessage", payload)

def load_state() -> dict:
    default = {
        "offset": 0, "inode": 0, "update_id": 0,
        "broken": False, "last_err": "",
        "notified": [], "ip_folder": {}
    }
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                default.update(data)
        except Exception:
            pass
    return default

def save_state(state: dict):
    try:
        if len(state["notified"]) > 2000:
            state["notified"] = state["notified"][-1000:]
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False)
    except Exception:
        pass

def get_health_issues() -> list:
    issues = []
    for srv in ("nginx", "testflaskProjecthttps.service"):
        res = subprocess.run(["systemctl", "is-active", srv], capture_output=True, text=True)
        if res.stdout.strip() != "active":
            subprocess.run(["systemctl", "restart", srv])
            recheck = subprocess.run(["systemctl", "is-active", srv], capture_output=True, text=True)
            if recheck.stdout.strip() == "active":
                issues.append(f"⚠️ Служба <b>{srv}</b> упала, но была перезапущена.")
            else:
                issues.append(f"🚨 Служба <b>{srv}</b> НЕ РАБОТАЕТ!")
    try:
        req = urllib.request.Request(SITE_URL, headers={"User-Agent": "My82Monitor/1.0"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            if resp.status != 200:
                issues.append(f"🚨 Сайт ответил кодом <b>{resp.status}</b>.")
    except Exception as e:
        issues.append(f"🚨 Сайт <b>{SITE_URL}</b> недоступен: {e}")
    try:
        ctx = ssl.create_default_context()
        with socket.create_connection((DOMAIN, 443), timeout=5) as sock:
            with ctx.wrap_socket(sock, server_hostname=DOMAIN) as ssock:
                exp_dt = datetime.strptime(ssock.getpeercert()["notAfter"], "%b %d %H:%M:%S %Y %Z")
                days_left = (exp_dt - datetime.utcnow()).days
                if days_left <= 14:
                    issues.append(f"⚠️ SSL-сертификат истекает через <b>{days_left} дн.</b>")
    except Exception as e:
        issues.append(f"⚠️ Ошибка проверки SSL: {e}")
    total, used, free = shutil.disk_usage("/")
    pct = (used / total) * 100
    if pct >= 90:
        issues.append(f"⚠️ Диск заполнен на <b>{pct:.1f}%</b> (свободно {free / (1024**3):.1f} ГБ).")
    return issues

def format_server_status() -> str:
    issues = get_health_issues()
    total, used, free = shutil.disk_usage("/")
    pct = (used / total) * 100
    days_str = "?"
    try:
        ctx = ssl.create_default_context()
        with socket.create_connection((DOMAIN, 443), timeout=5) as sock:
            with ctx.wrap_socket(sock, server_hostname=DOMAIN) as ssock:
                exp_dt = datetime.strptime(ssock.getpeercert()["notAfter"], "%b %d %H:%M:%S %Y %Z")
                days_str = str((exp_dt - datetime.utcnow()).days)
    except Exception:
        pass
    header = "✅ <b>Сервер работает штатно</b>" if not issues else "🚨 <b>Обнаружены проблемы:</b>\n" + "\n".join(issues)
    return (
        f"{header}\n\n"
        f"🌐 Сайт: {SITE_URL}\n"
        f"💾 Диск: занято <b>{pct:.1f}%</b> (свободно {free / (1024**3):.1f} ГБ)\n"
        f"🔒 SSL-сертификат: осталось <b>{days_str} дн.</b>\n"
        f"👁 Моих IP в списке: <b>{len(stats.load_my_ips())}</b>"
    )

def format_today_summary() -> str:
    today_dt = datetime.combine(date.today(), datetime.min.time())
    visits_data = stats.collect_visits(dt_from=today_dt, my_ips=stats.load_my_ips())
    sections = stats.build_sections_data(visits_data)
    lines = [f"📊 <b>Сводка за сегодня ({date.today().strftime('%d.%m.%Y')}):</b>"]
    found_any = False
    for title, _, _, rows in sections:
        opened = [r for r in rows if r["humans"] > 0]
        if opened:
            found_any = True
            short_t = "Фотопроекты" if "photoprojects" in title else "Утренники"
            lines.append(f"\n<b>{short_t}:</b>")
            for r in opened:
                p_tag = f" | 💰 Цены: {r['prices']}" if r["prices"] > 0 else ""
                lines.append(f"• <code>{r['name']}</code> — 👥 {r['humans']}{p_tag} ({r['last_dev']})")
    if not found_any:
        lines.append("\nСегодня живых переходов по папкам пока не было.")
    return "\n".join(lines)

def format_unvisited() -> str:
    sections = stats.build_sections_data(stats.collect_visits(my_ips=stats.load_my_ips()))
    lines = ["❗️ <b>Папки без живых просмотров:</b>"]
    for title, total_cnt, unvisited_cnt, rows in sections:
        short_t = "Фотопроекты" if "photoprojects" in title else "Утренники"
        zero_names = [r["name"] for r in rows if r["humans"] == 0][:15]
        lines.append(f"\n<b>{short_t}:</b> {unvisited_cnt} из {total_cnt}")
        if zero_names:
            lines.append(", ".join(f"<code>{n}</code>" for n in zero_names))
    return "\n".join(lines)

def search_folder(query: str) -> str:
    q = query.strip().lower()
    sections = stats.build_sections_data(stats.collect_visits(my_ips=stats.load_my_ips()))
    matches = []
    for title, _, _, rows in sections:
        sec_name = "Фотопроекты" if "photoprojects" in title else "Утренники"
        for r in rows:
            if q in r["name"].lower():
                matches.append((sec_name, r))
    if not matches:
        return f"🔍 По запросу <code>{query}</code> папок не найдено."
    out = []
    for sec_name, r in matches[:5]:
        out.append(
            f"📁 <b>{r['name']}</b> ({sec_name})\n"
            f"👥 Люди: <b>{r['humans']}</b> | 💰 Цены: <b>{r['prices']}</b> | 🤖 Боты: {r['bots']}\n"
            f"🕒 Последний визит: {r['last_dt']} ({r['last_dev']})"
        )
    return "\n\n".join(out)

def tail_nginx_log(state: dict):
    if not os.path.exists(ACCESS_LOG):
        return
    st = os.stat(ACCESS_LOG)
    if state["inode"] != st.st_ino or state["offset"] > st.st_size:
        state["inode"] = st.st_ino
        state["offset"] = st.st_size
        return
    if state["offset"] == st.st_size:
        return
    my_ips = stats.load_my_ips()
    notified_set = set(state["notified"])
    with open(ACCESS_LOG, "r", encoding="utf-8", errors="ignore") as f:
        f.seek(state["offset"])
        for line in f:
            m = LOG_RE.search(line)
            if not m or m.group("status") != "200":
                continue
            ip = m.group("ip")
            dev = stats.detect_device(m.group("ua"), ip, my_ips)
            if dev not in stats.HUMAN_DEVICES:
                continue
            path = m.group("path")
            pm = PROJ_RE.match(path)
            if pm:
                sec = "Фотопроект" if pm.group("section") == "photoprojects" else "Утренник"
                proj = unquote(pm.group("project"))
                state["ip_folder"][ip] = proj
                key = f"open:{ip}:{proj}"
                if key not in notified_set:
                    notified_set.add(key)
                    state["notified"].append(key)
                    kb = {"inline_keyboard": [[{"text": "🙋‍♂️ Это был я", "callback_data": f"me:{ip}"}]]}
                    send_msg(f"👀 <b>{sec}:</b> <code>{proj}</code>\n📱 Устройство: {dev}\n🌐 IP: <code>{ip}</code>", kb)
            elif path in ("/photoproject_price", "/matinee_price") and ip in state["ip_folder"]:
                proj = state["ip_folder"][ip]
                key = f"price:{ip}:{proj}"
                if key not in notified_set:
                    notified_set.add(key)
                    state["notified"].append(key)
                    kb = {"inline_keyboard": [[{"text": "🙋‍♂️ Это был я", "callback_data": f"me:{ip}"}]]}
                    send_msg(f"💰 <b>Смотрят цены</b> после папки <code>{proj}</code>\n📱 {dev} | 🌐 <code>{ip}</code>", kb)
        state["offset"] = f.tell()

def process_updates(state: dict):
    res = tg_api("getUpdates", {"offset": state["update_id"] + 1, "timeout": 30}, timeout=35)
    if not res or not res.get("ok"):
        return
    for upd in res.get("result", []):
        state["update_id"] = upd["update_id"]
        if "callback_query" in upd:
            cq = upd["callback_query"]
            if cq.get("from", {}).get("id") != ADMIN_ID:
                continue
            data = cq.get("data", "")
            if data.startswith("me:"):
                ip = data.split(":", 1)[1]
                added = stats.add_my_ip(ip)
                tg_api("answerCallbackQuery", {
                    "callback_query_id": cq["id"],
                    "text": f"IP {ip} добавлен в my_ips.txt!" if added else f"IP {ip} уже был в списке."
                })
                old_text = cq.get("message", {}).get("text", "")
                tg_api("editMessageText", {
                    "chat_id": ADMIN_ID,
                    "message_id": cq["message"]["message_id"],
                    "text": f"{old_text}\n\n✅ <b>Исключено (мой IP)</b>",
                    "parse_mode": "HTML"
                })
        elif "message" in upd:
            msg = upd["message"]
            if msg.get("chat", {}).get("id") != ADMIN_ID:
                continue
            txt = msg.get("text", "").strip()
            if txt in ("/start", "🩺 Сервер"):
                send_msg(format_server_status())
            elif txt == "📊 Сводка сегодня":
                send_msg(format_today_summary())
            elif txt == "❗️ Непросмотренные":
                send_msg(format_unvisited())
            elif txt and not txt.startswith("/"):
                send_msg(search_folder(txt))

def main():
    state = load_state()
    if state["inode"] == 0 and os.path.exists(ACCESS_LOG):
        st = os.stat(ACCESS_LOG)
        state["inode"] = st.st_ino
        state["offset"] = st.st_size
        save_state(state)

    last_check = 0
    while True:
        try:
            process_updates(state)
            now = time.time()
            if now - last_check >= CHECK_INTERVAL:
                last_check = now
                tail_nginx_log(state)
                issues = get_health_issues()
                if issues:
                    err_txt = "\n".join(issues)
                    if not state["broken"] or state["last_err"] != err_txt:
                        send_msg(f"<b>Проблема на сервере:</b>\n{err_txt}")
                        state["broken"] = True
                        state["last_err"] = err_txt
                else:
                    if state["broken"]:
                        send_msg("✅ <b>Сервер снова в норме:</b> сайт и все службы работают.")
                    state["broken"] = False
                    state["last_err"] = ""
            save_state(state)
        except Exception:
            time.sleep(5)

if __name__ == "__main__":
    main()

