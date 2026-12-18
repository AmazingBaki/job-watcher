import argparse
import html
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / "config.json"
SEEN_PATH = BASE_DIR / "seen_jobs.json"
LOG_PATH = BASE_DIR / "watcher.log"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "ru-RU,ru;q=0.9,en-US;q=0.8",
}

DEFAULT_CONFIG = {
    "telegram_bot_token": "",
    "telegram_chat_id": "",
    "keywords": [
        "wordpress",
        "elementor",
        "сайт",
        "лендинг",
        "telegram",
        "телеграм",
        "бот",
        "автоматизац",
        "flutter",
        "мобильн",
        "приложен",
        "crm",
        "битрикс",
        "amocrm",
        "диплом",
        "курсов",
        "python",
        "n8n",
        "парсер",
        "техподдержк",
        "поддержк",
        "support",
        "проектн",
        "project manager",
        "тестировщ",
        "qa",
        "бухгалтер",
        "стажировк",
        "1с",
        "1c",
    ],
    "telegram_channels": ["devkg", "codifynews"],
    "check_kwork": True,
    "check_fl": True,
    "check_telegram": True,
    "check_gov_kg": True,
    "check_jumush": True,
    "interval_minutes": 15,
    "max_initial_per_source": 3,
    "paused": False,
}

MKK_GOV_FEEDS = [
    (
        "Госвакансии КР (Бишкек)",
        "https://mkk.gov.kg/category/%d0%b2%d0%b0%d0%ba%d0%b0%d0%bd%d1%81%d0%b8%d0%b8-%d0%bf%d0%be-%d1%86%d0%b5%d0%bd%d1%82%d1%80%d0%b0%d0%bb%d1%8c%d0%bd%d1%8b%d0%bc-%d0%b3%d0%be%d1%81%d1%83%d0%b4%d0%b0%d1%80%d1%81%d1%82%d0%b2%d0%b5-2/feed/",
    ),
    (
        "Госвакансии КР (Чуй)",
        "https://mkk.gov.kg/category/%d0%b2%d0%b0%d0%ba%d0%b0%d0%bd%d1%81%d0%b8%d0%b8-%d0%bf%d0%be-%d1%87%d1%83%d0%b9%d1%81%d0%ba%d0%be%d0%b9-%d0%be%d0%b1%d0%bb%d0%b0%d1%81%d1%82%d0%b8/feed/",
    ),
]


def log(msg: str) -> None:
    line = f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {msg}"
    print(line, flush=True)
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


def fetch_text(url: str, timeout: int = 20) -> str:
    last_err = None
    for attempt in range(2):
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read().decode("utf-8", errors="ignore")
        except Exception as e:
            last_err = e
            if attempt == 0:
                time.sleep(1.0)
    raise last_err


def load_config() -> dict:
    cfg = dict(DEFAULT_CONFIG)
    if CONFIG_PATH.exists():
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            cfg.update(json.load(f))
    if os.environ.get("TELEGRAM_BOT_TOKEN"):
        cfg["telegram_bot_token"] = os.environ["TELEGRAM_BOT_TOKEN"].strip()
    if os.environ.get("TELEGRAM_CHAT_ID"):
        cfg["telegram_chat_id"] = os.environ["TELEGRAM_CHAT_ID"].strip()
    return cfg


def save_config(cfg: dict) -> None:
    tmp = CONFIG_PATH.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    os.replace(tmp, CONFIG_PATH)


def load_seen() -> dict:
    if not SEEN_PATH.exists():
        return {}
    try:
        with open(SEEN_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def save_seen(seen: dict) -> None:
    tmp = SEEN_PATH.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(seen, f, ensure_ascii=False, indent=2)
    os.replace(tmp, SEEN_PATH)


def strip_html(text: str) -> str:
    clean = re.sub(r"<br\s*/?>", "\n", text or "", flags=re.I)
    clean = re.sub(r"<[^>]+>", " ", clean)
    clean = html.unescape(clean)
    clean = re.sub(r"[ \t]+", " ", clean)
    clean = re.sub(r"\n{3,}", "\n\n", clean)
    return clean.strip()


def find_matched_keywords(text: str, keywords: list[str]) -> list[str]:
    low = (text or "").lower()
    matched = []
    for kw in keywords or []:
        k = kw.strip().lower()
        if not k:
            continue
        # Match at start of a word (so "бот" matches "бота"/"чат-бот", not "работа"/"обработка")
        pattern = r"(?<![а-яёa-z0-9])" + re.escape(k)
        if re.search(pattern, low):
            matched.append(kw.strip())
    return matched


def fetch_kwork(cfg: dict, errors: list[str]) -> list[dict]:
    keywords = cfg.get("keywords") or []
    results = []
    try:
        body = fetch_text("https://kwork.ru/projects", timeout=20)
    except Exception as e:
        log(f"Kwork fetch error: {e}")
        errors.append(f"Kwork: {e}")
        return results

    idx = body.find('"wantsListData"')
    if idx == -1:
        return results
    brace = body.find("{", idx)
    if brace == -1:
        return results
    try:
        obj, _ = json.JSONDecoder().raw_decode(body, brace)
        items = obj.get("pagination", {}).get("data") or []
    except Exception as e:
        log(f"Kwork parse error: {e}")
        errors.append(f"Kwork parse: {e}")
        return results

    for it in items:
        wid = str(it.get("id") or "")
        if not wid:
            continue
        title = (it.get("name") or "").strip()
        desc = strip_html(it.get("description") or "")
        matched = find_matched_keywords(f"{title} {desc}", keywords)
        if keywords and not matched:
            continue

        price = it.get("priceLimit") or it.get("possiblePriceLimit")
        budget = f"до {int(float(price)):,} ₽".replace(",", " ") if price else "Договорная"
        snippet = desc[:220] + ("..." if len(desc) > 220 else "")

        results.append(
            {
                "key": f"kwork:{wid}",
                "group": "kwork",
                "icon": "💼",
                "source": "Kwork.ru",
                "title": title,
                "budget": budget,
                "tags": ", ".join(matched[:4]),
                "description": snippet,
                "url": f"https://kwork.ru/projects/{wid}/view",
            }
        )
    return results


def fetch_fl_rss(cfg: dict, errors: list[str]) -> list[dict]:
    keywords = cfg.get("keywords") or []
    results = []
    try:
        xml_text = fetch_text("https://www.fl.ru/rss/all.xml", timeout=20)
        root = ET.fromstring(xml_text)
    except Exception as e:
        log(f"FL.ru RSS error: {e}")
        errors.append(f"FL.ru: {e}")
        return results

    for item in root.findall(".//item"):
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        desc = strip_html(item.findtext("description") or "")
        guid = (item.findtext("guid") or link).strip()
        if not link:
            continue

        matched = find_matched_keywords(f"{title} {desc}", keywords)
        if keywords and not matched:
            continue

        m_budget = re.search(r"\(Бюджет:\s*([^)]+)\)", title)
        budget = html.unescape(m_budget.group(1).strip()) if m_budget else ""
        clean_title = html.unescape(re.sub(r"\s*\(Бюджет:[^)]+\)", "", title).strip())
        snippet = desc[:220] + ("..." if len(desc) > 220 else "")

        results.append(
            {
                "key": f"fl:{guid}",
                "group": "fl",
                "icon": "💼",
                "source": "FL.ru",
                "title": clean_title,
                "budget": budget,
                "tags": ", ".join(matched[:4]),
                "description": snippet,
                "url": link,
            }
        )
    return results


def fetch_telegram_channels(cfg: dict, errors: list[str]) -> list[dict]:
    channels = cfg.get("telegram_channels") or []
    keywords = cfg.get("keywords") or []
    results = []

    for ch in channels:
        ch_clean = ch.strip().lstrip("@")
        if not ch_clean:
            continue
        url = f"https://t.me/s/{ch_clean}"
        try:
            body = fetch_text(url, timeout=20)
        except Exception as e:
            log(f"Telegram @{ch_clean} error: {e}")
            errors.append(f"@{ch_clean}: {e}")
            continue

        blocks = re.findall(
            r'data-post="([^"]+)"(.*?)(?=data-post="|$)',
            body,
            re.S,
        )
        for post_id, block in blocks[-15:]:
            m_txt = re.search(
                r'class="tgme_widget_message_text[^"]*"[^>]*>(.*?)</div>',
                block,
                re.S,
            )
            if not m_txt:
                continue
            text = strip_html(m_txt.group(1))
            if len(text) < 25:
                continue

            # For @devkg and @codifynews include all posts, for other channels filter by keywords
            matched = find_matched_keywords(text, keywords)
            if ch_clean.lower() not in ("devkg", "codifynews") and keywords and not matched:
                continue

            lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
            title = lines[0][:100] if lines else f"Пост @{ch_clean}"
            desc = " ".join(lines[1:])[:220]
            if len(" ".join(lines[1:])) > 220:
                desc += "..."

            results.append(
                {
                    "key": f"tg:{post_id}",
                    "group": f"tg:{ch_clean.lower()}",
                    "icon": "💻",
                    "source": f"Telegram @{ch_clean}",
                    "title": title,
                    "budget": "",
                    "tags": ", ".join(matched[:4]) if matched else "IT · Кыргызстан",
                    "description": desc,
                    "url": f"https://t.me/{post_id}",
                }
            )
        time.sleep(0.4)

    return results


def fetch_jumush_gov_kg(cfg: dict, errors: list[str]) -> list[dict]:
    keywords = cfg.get("keywords") or []
    results = []
    seen_hrefs = set()
    try:
        body = fetch_text("https://jumush.gov.kg/ru", timeout=20)
    except Exception as e:
        log(f"jumush.gov.kg error: {e}")
        errors.append(f"jumush.gov.kg: {e}")
        return results

    cards = re.findall(r'<a[^>]+href="(/ru/vacancies/[a-f0-9\-]+)"[^>]*>(.*?)</a>', body, re.S)
    for href, inner in cards:
        if href in seen_hrefs:
            continue
        raw_parts = [strip_html(p) for p in re.split(r"</(?:div|span|p|h\d)>", inner)]
        parts = [p for p in raw_parts if p and len(p) > 1]
        if not parts:
            continue
        seen_hrefs.add(href)
        title = parts[0][:120]
        rest = " · ".join(parts[1:4])
        full_text = f"{title} {rest}"
        matched = find_matched_keywords(full_text, keywords)

        results.append(
            {
                "key": f"jumush:{href}",
                "group": "jumush",
                "icon": "🏛",
                "source": "Jumush.gov.kg",
                "title": title,
                "budget": "",
                "tags": ", ".join(matched[:4]) if matched else "Вакансия · КР",
                "description": rest[:220],
                "url": f"https://jumush.gov.kg{href}",
            }
        )
    return results


def fetch_gov_kg(cfg: dict, errors: list[str]) -> list[dict]:
    results = []
    for label, feed_url in MKK_GOV_FEEDS:
        try:
            xml_text = fetch_text(feed_url, timeout=20)
            root = ET.fromstring(xml_text)
        except Exception as e:
            log(f"MKK gov.kg error ({label}): {e}")
            errors.append(f"{label}: {e}")
            continue

        for item in root.findall(".//item")[:8]:
            title = strip_html(item.findtext("title") or "")
            link = (item.findtext("link") or "").strip()
            desc = strip_html(item.findtext("description") or "")
            pub_date = (item.findtext("pubDate") or "").strip()
            if not link or not title:
                continue
            snippet = desc[:200] + ("..." if len(desc) > 200 else "")
            results.append(
                {
                    "key": f"govkg:{link}",
                    "group": "govkg",
                    "icon": "🏛",
                    "source": label,
                    "title": title,
                    "budget": pub_date[:16] if pub_date else "",
                    "tags": "Госслужба КР",
                    "description": snippet,
                    "url": link,
                }
            )
        time.sleep(0.3)
    return results


def format_job_message(job: dict) -> str:
    icon = job.get("icon", "💼")
    lines = [
        f"{icon} <b>{html.escape(job['title'])}</b>",
        f"🌐 <b>{html.escape(job['source'])}</b>"
        + (f"  |  💰 {html.escape(job['budget'])}" if job.get("budget") else ""),
    ]
    if job.get("tags"):
        lines.append(f"🏷 {html.escape(job['tags'])}")
    if job.get("description"):
        lines.append(f"📝 {html.escape(job['description'])}")
    lines.append(f"🔗 <a href=\"{html.escape(job['url'])}\">Открыть</a>")
    return "\n".join(lines)


def send_telegram(token: str, chat_id: str, text: str) -> bool:
    api_url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = urllib.parse.urlencode(
        {
            "chat_id": chat_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": "true",
        }
    ).encode("utf-8")
    req = urllib.request.Request(api_url, data=payload, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.status == 200
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="ignore")
        log(f"Telegram HTTP error {e.code}: {body}")
        return False
    except Exception as e:
        log(f"Telegram send error: {e}")
        return False


def run_check(dry_run: bool = False, force: bool = False) -> dict:
    cfg = load_config()
    if cfg.get("paused", False) and not force:
        log("Мониторинг на паузе.")
        return {"scanned": 0, "sent": 0, "paused": True, "errors": []}

    seen = load_seen()
    is_first_run = len(seen) == 0
    errors = []

    all_jobs = []
    counts = {"kwork": 0, "fl": 0, "tg": 0, "gov": 0, "jumush": 0}

    if cfg.get("check_kwork", True):
        k_jobs = fetch_kwork(cfg, errors)
        counts["kwork"] = len(k_jobs)
        all_jobs.extend(k_jobs)

    if cfg.get("check_fl", True):
        f_jobs = fetch_fl_rss(cfg, errors)
        counts["fl"] = len(f_jobs)
        all_jobs.extend(f_jobs)

    if cfg.get("check_telegram", True):
        t_jobs = fetch_telegram_channels(cfg, errors)
        counts["tg"] = len(t_jobs)
        all_jobs.extend(t_jobs)

    if cfg.get("check_gov_kg", True):
        g_jobs = fetch_gov_kg(cfg, errors)
        counts["gov"] = len(g_jobs)
        all_jobs.extend(g_jobs)

    if cfg.get("check_jumush", True):
        j_jobs = fetch_jumush_gov_kg(cfg, errors)
        counts["jumush"] = len(j_jobs)
        all_jobs.extend(j_jobs)

    new_jobs = [j for j in all_jobs if j["key"] not in seen]
    log(f"Собрано: {counts} | Новых: {len(new_jobs)} (первый запуск: {is_first_run})")

    if not new_jobs:
        return {"scanned": len(all_jobs), "counts": counts, "sent": 0, "errors": errors, "paused": False}

    max_per_src = max(1, int(cfg.get("max_initial_per_source", 3)))
    if is_first_run:
        to_send = []
        grp_counts: dict[str, int] = {}
        for j in new_jobs:
            g = j.get("group", "other")
            grp_counts[g] = grp_counts.get(g, 0) + 1
            if grp_counts[g] <= max_per_src:
                to_send.append(j)
    else:
        to_send = new_jobs[:15]

    if dry_run:
        for j in to_send:
            print("-" * 50)
            print(f"[{j['source']}] {j['title']} | {j['budget']} | {j['tags']}")
            print(f"  {j['url']}")
        return {"scanned": len(all_jobs), "counts": counts, "sent": 0, "errors": errors, "paused": False}

    token = (cfg.get("telegram_bot_token") or "").strip()
    chat_id = str(cfg.get("telegram_chat_id") or "").strip()
    if not token or not chat_id:
        log("ОШИБКА: Не заданы TELEGRAM_BOT_TOKEN или TELEGRAM_CHAT_ID.")
        return {"scanned": len(all_jobs), "counts": counts, "sent": 0, "errors": errors, "paused": False}

    sent = 0
    for j in to_send:
        if send_telegram(token, chat_id, format_job_message(j)):
            sent += 1
            time.sleep(0.4)

    now_iso = datetime.now().isoformat(timespec="seconds")
    for j in new_jobs:
        seen[j["key"]] = {"title": j["title"][:120], "first_seen": now_iso}
    save_seen(seen)

    log(f"Отправлено в Telegram: {sent} (в базе: {len(seen)})")
    return {"scanned": len(all_jobs), "counts": counts, "sent": sent, "errors": errors, "paused": False}


def main() -> None:
    parser = argparse.ArgumentParser(description="Монитор вакансий, фриланс-заказов и госработ КР")
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    run_check(dry_run=args.dry_run, force=True)


if __name__ == "__main__":
    main()
