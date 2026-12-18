import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer

from job_watcher import load_config, log, run_check, save_config, send_telegram

check_lock = threading.Lock()


def tg_api(token: str, method: str, params: dict | None = None, timeout: int = 35) -> dict:
    url = f"https://api.telegram.org/bot{token}/{method}"
    if params:
        data = urllib.parse.urlencode(params).encode("utf-8")
        req = urllib.request.Request(url, data=data, method="POST")
    else:
        req = urllib.request.Request(url)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def register_commands(token: str) -> None:
    commands = [
        {"command": "check", "description": "Проверить заказы и вакансии сейчас"},
        {"command": "keywords", "description": "Список ключевых слов"},
        {"command": "add", "description": "Добавить слово: /add flutter"},
        {"command": "del", "description": "Удалить слово по номеру: /del 3"},
        {"command": "channels", "description": "Telegram-каналы вакансий"},
        {"command": "addchannel", "description": "Добавить канал: /addchannel devkg"},
        {"command": "gov", "description": "Госвакансии КР: /gov on или /gov off"},
        {"command": "pause", "description": "Поставить на паузу"},
        {"command": "resume", "description": "Возобновить проверку"},
        {"command": "status", "description": "Текущие настройки"},
        {"command": "help", "description": "Справка по командам"},
    ]
    try:
        tg_api(token, "setMyCommands", {"commands": json.dumps(commands, ensure_ascii=False)}, timeout=15)
    except Exception as e:
        log(f"setMyCommands error: {e}")


def format_status(cfg: dict) -> str:
    state = "⏸ На паузе" if cfg.get("paused", False) else "✅ Активен"
    sources = []
    if cfg.get("check_kwork", True):
        sources.append("Kwork.ru")
    if cfg.get("check_fl", True):
        sources.append("FL.ru")
    if cfg.get("check_telegram", True):
        chs = ", ".join("@" + c.lstrip("@") for c in (cfg.get("telegram_channels") or []))
        sources.append(f"Telegram ({chs})")
    if cfg.get("check_gov_kg", True):
        sources.append("Госвакансии КР (mkk.gov.kg)")
    if cfg.get("check_jumush", True):
        sources.append("Jumush.gov.kg")
    kws = cfg.get("keywords") or []
    return (
        f"📊 <b>Статус монитора работы:</b> {state}\n"
        f"🌐 <b>Источники:</b> {', '.join(sources)}\n"
        f"🔑 <b>Ключевых слов:</b> {len(kws)} шт. (/keywords)\n"
        f"⏱ <b>Интервал:</b> каждые {cfg.get('interval_minutes', 15)} мин"
    )


def format_keywords(cfg: dict) -> str:
    kws = cfg.get("keywords") or []
    if not kws:
        return "🔑 Ключевых слов нет (приходят все заказы).\nДобавить: <code>/add flutter</code>"
    lines = ["🔑 <b>Ключевые слова:</b>\n"]
    for i, kw in enumerate(kws, 1):
        lines.append(f"{i}. {kw}")
    lines.append("\nДобавить: <code>/add react</code>")
    lines.append("Удалить: <code>/del 1</code>")
    return "\n".join(lines)


def format_help() -> str:
    return (
        "🤖 <b>Команды монитора вакансий и заказов:</b>\n\n"
        "/check — проверить все площадки прямо сейчас\n"
        "/keywords — посмотреть ключевые слова\n"
        "/add flutter — добавить ключевое слово\n"
        "/del 3 — удалить слово по номеру\n"
        "/channels — список Telegram-каналов\n"
        "/addchannel username — добавить публичный Telegram-канал\n"
        "/gov on / off — включить или выключить госвакансии КР\n"
        "/pause — поставить на паузу\n"
        "/resume — возобновить\n"
        "/status — текущие настройки"
    )


def run_manual_check(token: str, chat_id: str) -> None:
    if not check_lock.acquire(blocking=False):
        send_telegram(token, chat_id, "⏳ Проверка уже идёт, подождите пару секунд...")
        return
    try:
        send_telegram(token, chat_id, "🔍 Проверяю Kwork, FL.ru, DevKG и госвакансии КР...")
        res = run_check(dry_run=False, force=True)
        c = res.get("counts") or {}
        lines = [
            "✅ <b>Проверка завершена:</b>",
            f"• Kwork.ru: {c.get('kwork', 0)}",
            f"• FL.ru: {c.get('fl', 0)}",
            f"• Telegram-каналы: {c.get('tg', 0)}",
            f"• Госвакансии КР (mkk.gov.kg): {c.get('gov', 0)}",
            f"• Jumush.gov.kg: {c.get('jumush', 0)}",
            f"Новых отправлено: <b>{res.get('sent', 0)}</b>",
        ]
        errs = res.get("errors") or []
        if errs:
            lines.append("⚠️ Ошибки: " + "; ".join(errs[:3]))
        send_telegram(token, chat_id, "\n".join(lines))
    except Exception as e:
        log(f"Manual check error: {e}")
        send_telegram(token, chat_id, f"⚠️ Ошибка при проверке: {e}")
    finally:
        check_lock.release()


def handle_command(token: str, chat_id: str, text: str) -> None:
    parts = text.strip().split()
    if not parts:
        return
    cmd = parts[0].split("@")[0].lower()
    args = parts[1:]
    cfg = load_config()

    if cmd in ("/start", "/help"):
        send_telegram(token, chat_id, format_status(cfg) + "\n\n" + format_help())

    elif cmd == "/status":
        send_telegram(token, chat_id, format_status(cfg))

    elif cmd == "/check":
        threading.Thread(target=run_manual_check, args=(token, chat_id), daemon=True).start()

    elif cmd == "/keywords":
        send_telegram(token, chat_id, format_keywords(cfg))

    elif cmd == "/add":
        word = " ".join(args).strip().lower()
        if not word:
            send_telegram(token, chat_id, "Укажите слово, например: <code>/add flutter</code>")
            return
        kws = list(cfg.get("keywords") or [])
        if word not in [k.lower() for k in kws]:
            kws.append(word)
            cfg["keywords"] = kws
            save_config(cfg)
        send_telegram(token, chat_id, f"✅ Добавлено слово: <b>{word}</b>")

    elif cmd == "/del":
        kws = list(cfg.get("keywords") or [])
        if len(args) != 1 or not args[0].isdigit():
            send_telegram(token, chat_id, "Укажите номер из /keywords, например: <code>/del 2</code>")
            return
        idx = int(args[0]) - 1
        if idx < 0 or idx >= len(kws):
            send_telegram(token, chat_id, "⚠️ Неверный номер. Посмотрите /keywords.")
            return
        removed = kws.pop(idx)
        cfg["keywords"] = kws
        save_config(cfg)
        send_telegram(token, chat_id, f"🗑 Удалено слово: <b>{removed}</b>")

    elif cmd == "/channels":
        chs = cfg.get("telegram_channels") or []
        txt = "\n".join(f"• @{c.lstrip('@')}" for c in chs) if chs else "Нет каналов"
        send_telegram(token, chat_id, f"📡 <b>Telegram-каналы:</b>\n{txt}\n\nДобавить: <code>/addchannel username</code>")

    elif cmd == "/addchannel":
        if not args:
            send_telegram(token, chat_id, "Укажите username канала, например: <code>/addchannel devkg</code>")
            return
        ch = args[0].strip().lstrip("@").replace("https://t.me/", "").strip("/")
        chs = list(cfg.get("telegram_channels") or [])
        if ch and ch not in chs:
            chs.append(ch)
            cfg["telegram_channels"] = chs
            save_config(cfg)
        send_telegram(token, chat_id, f"✅ Канал <b>@{ch}</b> добавлен!")

    elif cmd == "/gov":
        if not args or args[0].lower() not in ("on", "off"):
            send_telegram(token, chat_id, "Используйте: <code>/gov on</code> или <code>/gov off</code>")
            return
        cfg["check_gov_kg"] = args[0].lower() == "on"
        save_config(cfg)
        send_telegram(token, chat_id, "🏛 Госвакансии КР " + ("<b>включены</b>." if cfg["check_gov_kg"] else "<b>выключены</b>."))

    elif cmd == "/pause":
        cfg["paused"] = True
        save_config(cfg)
        send_telegram(token, chat_id, "⏸ Проверка поставлена на паузу. Возобновить: /resume")

    elif cmd == "/resume":
        cfg["paused"] = False
        save_config(cfg)
        send_telegram(token, chat_id, "▶️ Проверка возобновлена!")

    else:
        send_telegram(token, chat_id, "Неизвестная команда. Отправьте /help.")


def scheduler_loop() -> None:
    log("Фоновый планировщик вакансий запущен.")
    while True:
        cfg = load_config()
        interval = max(5, int(cfg.get("interval_minutes", 15)))
        if not cfg.get("paused", False):
            if check_lock.acquire(blocking=False):
                try:
                    run_check(dry_run=False, force=False)
                except Exception as e:
                    log(f"Ошибка фоновой проверки: {e}")
                finally:
                    check_lock.release()
        for _ in range(interval * 6):
            time.sleep(10)


def start_health_server() -> None:
    port_str = os.environ.get("PORT", "").strip()
    if not port_str.isdigit():
        return
    port = int(port_str)

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"OK")

        def log_message(self, format, *args):
            return

    server = HTTPServer(("0.0.0.0", port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()


def main() -> None:
    start_health_server()
    cfg = load_config()
    token = (cfg.get("telegram_bot_token") or "").strip()
    owner_chat_id = str(cfg.get("telegram_chat_id") or "").strip()
    if not token or not owner_chat_id:
        log(f"ОШИБКА: Не заданы TELEGRAM_BOT_TOKEN (set={bool(token)}) или TELEGRAM_CHAT_ID (set={bool(owner_chat_id)}).")
        return

    register_commands(token)
    log("Бот монитора вакансий и заказов запущен!")
    threading.Thread(target=scheduler_loop, daemon=True).start()

    offset = 0
    while True:
        try:
            res = tg_api(
                token,
                "getUpdates",
                {"offset": offset, "timeout": 25, "allowed_updates": json.dumps(["message"])},
                timeout=35,
            )
            for upd in res.get("result", []):
                offset = max(offset, int(upd["update_id"]) + 1)
                msg = upd.get("message") or {}
                chat = msg.get("chat") or {}
                chat_id = str(chat.get("id", ""))
                text = (msg.get("text") or "").strip()
                if chat_id != owner_chat_id or not text:
                    continue
                if text.startswith("/"):
                    log(f"Команда: {text}")
                    handle_command(token, chat_id, text)
        except urllib.error.URLError as e:
            log(f"Polling error: {e}")
            time.sleep(5)
        except Exception as e:
            log(f"Polling error: {e}")
            time.sleep(5)


if __name__ == "__main__":
    main()
