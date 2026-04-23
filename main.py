import json
import os
import random
import sqlite3
import time
import html
import urllib.request
from typing import Optional, Dict, List

# =========================
# НАСТРОЙКИ
# =========================

BOT_TOKEN = "8004806135:AAENuVKg7tFaYmhjWEDEcZbmUhbA9L0SBlM"
API_URL = f"https://api.telegram.org/bot{BOT_TOKEN}/"

ADMIN_ID = 6991875

DB_DIR = "data"
DB_PATH = os.path.join(DB_DIR, "bot.db")

os.makedirs(DB_DIR, exist_ok=True)

AUTO_ADD_INTERVAL = 300  # 5 минут

RARITY_CHANCES = {
    "common": 70,
    "rare": 20,
    "epic": 8,
    "legendary": 2,
}

RARITY_LABELS = {
    "common": "⚪ Обычная",
    "rare": "🔵 Редкая",
    "epic": "🟣 Эпическая",
    "legendary": "🟡 Легендарная",
}

USER_STATE: Dict[int, str] = {}


# =========================
# API
# =========================

def api_request(method: str, data: Optional[dict] = None) -> dict:
    url = API_URL + method

    if data is not None:
        encoded = json.dumps(data).encode("utf-8")
        request = urllib.request.Request(
            url,
            data=encoded,
            headers={"Content-Type": "application/json"},
            method="POST"
        )
    else:
        request = urllib.request.Request(url, method="GET")

    with urllib.request.urlopen(request, timeout=60) as response:
        return json.loads(response.read().decode("utf-8"))


def get_updates(offset: Optional[int] = None, timeout: int = 30) -> list:
    payload = {"timeout": timeout}
    if offset is not None:
        payload["offset"] = offset
    result = api_request("getUpdates", payload)
    return result.get("result", [])


def send_message(chat_id: int, text: str, reply_markup: Optional[dict] = None) -> None:
    payload = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True
    }
    if reply_markup is not None:
        payload["reply_markup"] = reply_markup
    api_request("sendMessage", payload)


# =========================
# КНОПКИ
# =========================

def private_keyboard(is_admin: bool = False) -> dict:
    rows = [
        [{"text": "🎴 Сооб"}, {"text": "👤 Кабинет"}]
    ]
    if is_admin:
        rows.append([{"text": "🛠 Админ-панель"}])
    return {
        "keyboard": rows,
        "resize_keyboard": True
    }


def admin_keyboard() -> dict:
    return {
        "keyboard": [
            [{"text": "➕ Добавить сообщение"}],
            [{"text": "🚫 Забанить"}, {"text": "✅ Разбанить"}],
            [{"text": "📊 Статистика"}, {"text": "🔙 Назад"}]
        ],
        "resize_keyboard": True
    }


# =========================
# БАЗА
# =========================

def db_connect():
    return sqlite3.connect(DB_PATH)


def init_db() -> None:
    conn = db_connect()
    cur = conn.cursor()

    cur.execute("""
        CREATE TABLE IF NOT EXISTS players (
            user_id INTEGER PRIMARY KEY,
            username TEXT,
            first_name TEXT,
            opens_count INTEGER DEFAULT 0,
            common_count INTEGER DEFAULT 0,
            rare_count INTEGER DEFAULT 0,
            epic_count INTEGER DEFAULT 0,
            legendary_count INTEGER DEFAULT 0,
            banned INTEGER DEFAULT 0
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS loot_messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            text TEXT NOT NULL,
            rarity TEXT NOT NULL,
            source_type TEXT DEFAULT 'manual',
            source_user_id INTEGER,
            created_at INTEGER NOT NULL
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS group_messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            chat_id INTEGER NOT NULL,
            message_id INTEGER NOT NULL,
            user_id INTEGER,
            username TEXT,
            first_name TEXT,
            text TEXT NOT NULL,
            used_for_loot INTEGER DEFAULT 0,
            created_at INTEGER NOT NULL
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS drops (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            loot_message_id INTEGER NOT NULL,
            rarity TEXT NOT NULL,
            dropped_at INTEGER NOT NULL
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS settings (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        )
    """)

    cur.execute("""
        INSERT OR IGNORE INTO settings (key, value)
        VALUES ('last_auto_add_ts', '0')
    """)

    conn.commit()
    conn.close()


# =========================
# ИГРОКИ
# =========================

def get_or_create_player(user_id: int, username: Optional[str], first_name: Optional[str]) -> Dict:
    conn = db_connect()
    cur = conn.cursor()

    cur.execute("""
        SELECT user_id, username, first_name, opens_count,
               common_count, rare_count, epic_count, legendary_count, banned
        FROM players
        WHERE user_id = ?
    """, (user_id,))
    row = cur.fetchone()

    if row is None:
        cur.execute("""
            INSERT INTO players (
                user_id, username, first_name,
                opens_count, common_count, rare_count, epic_count, legendary_count, banned
            ) VALUES (?, ?, ?, 0, 0, 0, 0, 0, 0)
        """, (user_id, username, first_name))
        conn.commit()

        cur.execute("""
            SELECT user_id, username, first_name, opens_count,
                   common_count, rare_count, epic_count, legendary_count, banned
            FROM players
            WHERE user_id = ?
        """, (user_id,))
        row = cur.fetchone()
    else:
        cur.execute("""
            UPDATE players
            SET username = ?, first_name = ?
            WHERE user_id = ?
        """, (username, first_name, user_id))
        conn.commit()

        cur.execute("""
            SELECT user_id, username, first_name, opens_count,
                   common_count, rare_count, epic_count, legendary_count, banned
            FROM players
            WHERE user_id = ?
        """, (user_id,))
        row = cur.fetchone()

    conn.close()

    return {
        "user_id": row[0],
        "username": row[1],
        "first_name": row[2],
        "opens_count": row[3],
        "common_count": row[4],
        "rare_count": row[5],
        "epic_count": row[6],
        "legendary_count": row[7],
        "banned": row[8],
    }


def is_banned(user_id: int) -> bool:
    conn = db_connect()
    cur = conn.cursor()
    cur.execute("SELECT banned FROM players WHERE user_id = ?", (user_id,))
    row = cur.fetchone()
    conn.close()
    return bool(row and row[0] == 1)


def set_ban(user_id: int, banned: int) -> None:
    conn = db_connect()
    cur = conn.cursor()
    cur.execute("""
        INSERT INTO players (
            user_id, username, first_name,
            opens_count, common_count, rare_count, epic_count, legendary_count, banned
        ) VALUES (?, NULL, NULL, 0, 0, 0, 0, 0, ?)
        ON CONFLICT(user_id) DO UPDATE SET banned = excluded.banned
    """, (user_id, banned))
    conn.commit()
    conn.close()


# =========================
# ЛУТ
# =========================

def roll_rarity() -> str:
    number = random.randint(1, 100)
    current = 0
    for rarity, chance in RARITY_CHANCES.items():
        current += chance
        if number <= current:
            return rarity
    return "common"


def add_loot_message(text: str, rarity: str, source_type: str = "manual", source_user_id: Optional[int] = None) -> int:
    conn = db_connect()
    cur = conn.cursor()
    cur.execute("""
        INSERT INTO loot_messages (text, rarity, source_type, source_user_id, created_at)
        VALUES (?, ?, ?, ?, ?)
    """, (text, rarity, source_type, source_user_id, int(time.time())))
    loot_id = cur.lastrowid
    conn.commit()
    conn.close()
    return loot_id


def get_random_loot() -> Optional[Dict]:
    conn = db_connect()
    cur = conn.cursor()

    rarity = roll_rarity()
    cur.execute("""
        SELECT id, text, rarity
        FROM loot_messages
        WHERE rarity = ?
        ORDER BY RANDOM()
        LIMIT 1
    """, (rarity,))
    row = cur.fetchone()

    if row is None:
        cur.execute("""
            SELECT id, text, rarity
            FROM loot_messages
            ORDER BY RANDOM()
            LIMIT 1
        """)
        row = cur.fetchone()

    conn.close()

    if row is None:
        return None

    return {
        "id": row[0],
        "text": row[1],
        "rarity": row[2]
    }


def save_drop(user_id: int, loot_message_id: int, rarity: str) -> None:
    conn = db_connect()
    cur = conn.cursor()

    column = f"{rarity}_count"

    cur.execute("""
        INSERT INTO drops (user_id, loot_message_id, rarity, dropped_at)
        VALUES (?, ?, ?, ?)
    """, (user_id, loot_message_id, rarity, int(time.time())))

    cur.execute(f"""
        UPDATE players
        SET opens_count = opens_count + 1,
            {column} = {column} + 1
        WHERE user_id = ?
    """, (user_id,))

    conn.commit()
    conn.close()


# =========================
# ГРУППОВЫЕ СООБЩЕНИЯ
# =========================

def save_group_message(chat_id: int, message_id: int, user_id: int, username: Optional[str], first_name: Optional[str], text: str) -> None:
    text = text.strip()
    if not text:
        return
    if len(text) < 4:
        return
    if text.startswith("/"):
        return

    conn = db_connect()
    cur = conn.cursor()
    cur.execute("""
        INSERT INTO group_messages (chat_id, message_id, user_id, username, first_name, text, used_for_loot, created_at)
        VALUES (?, ?, ?, ?, ?, ?, 0, ?)
    """, (chat_id, message_id, user_id, username, first_name, text, int(time.time())))
    conn.commit()
    conn.close()


def pick_random_group_message_for_loot() -> Optional[Dict]:
    conn = db_connect()
    cur = conn.cursor()
    cur.execute("""
        SELECT id, chat_id, message_id, user_id, username, first_name, text
        FROM group_messages
        WHERE used_for_loot = 0
        ORDER BY RANDOM()
        LIMIT 1
    """)
    row = cur.fetchone()
    conn.close()

    if row is None:
        return None

    return {
        "id": row[0],
        "chat_id": row[1],
        "message_id": row[2],
        "user_id": row[3],
        "username": row[4],
        "first_name": row[5],
        "text": row[6]
    }


def mark_group_message_used(group_message_id: int) -> None:
    conn = db_connect()
    cur = conn.cursor()
    cur.execute("UPDATE group_messages SET used_for_loot = 1 WHERE id = ?", (group_message_id,))
    conn.commit()
    conn.close()


# =========================
# НАСТРОЙКИ
# =========================

def get_setting(key: str, default: str = "0") -> str:
    conn = db_connect()
    cur = conn.cursor()
    cur.execute("SELECT value FROM settings WHERE key = ?", (key,))
    row = cur.fetchone()
    conn.close()
    return row[0] if row else default


def set_setting(key: str, value: str) -> None:
    conn = db_connect()
    cur = conn.cursor()
    cur.execute("""
        INSERT INTO settings (key, value)
        VALUES (?, ?)
        ON CONFLICT(key) DO UPDATE SET value = excluded.value
    """, (key, value))
    conn.commit()
    conn.close()


# =========================
# ТЕКСТЫ
# =========================

def build_profile_text(player: Dict) -> str:
    name = html.escape(player["first_name"] or "Игрок")
    username = f"@{html.escape(player['username'])}" if player["username"] else "нет"

    return (
        f"<b>👤 Кабинет игрока</b>\n\n"
        f"<b>Имя:</b> {name}\n"
        f"<b>Username:</b> {username}\n"
        f"<b>ID:</b> <code>{player['user_id']}</code>\n\n"
        f"<b>🎴 Всего открытий:</b> {player['opens_count']}\n\n"
        f"{RARITY_LABELS['common']}: {player['common_count']}\n"
        f"{RARITY_LABELS['rare']}: {player['rare_count']}\n"
        f"{RARITY_LABELS['epic']}: {player['epic_count']}\n"
        f"{RARITY_LABELS['legendary']}: {player['legendary_count']}"
    )


def build_quote_card(text: str, rarity: str) -> str:
    safe_text = html.escape(text)
    return (
        f"<b>🎴 Тебе выпало сообщение</b>\n\n"
        f"<blockquote>{safe_text}</blockquote>\n\n"
        f"<b>Редкость:</b> {RARITY_LABELS[rarity]}"
    )


def build_admin_panel_text() -> str:
    return (
        "<b>🛠 Админ-панель</b>\n\n"
        "➕ <b>Добавить сообщение</b> — вручную добавить цитату\n"
        "🚫 <b>Забанить</b> — заблокировать игрока\n"
        "✅ <b>Разбанить</b> — снять блокировку\n"
        "📊 <b>Статистика</b> — посмотреть базовые данные"
    )


def build_auto_added_text(group_msg: Dict, rarity: str) -> str:
    author = group_msg["first_name"] or "Unknown"
    username = f"@{group_msg['username']}" if group_msg["username"] else "без username"
    return (
        "<b>🆕 Автодобавлено в пул</b>\n\n"
        f"<b>Автор:</b> {html.escape(author)} ({html.escape(username)})\n"
        f"<b>Редкость:</b> {RARITY_LABELS[rarity]}\n\n"
        f"<blockquote>{html.escape(group_msg['text'])}</blockquote>"
    )


def build_stats_text() -> str:
    conn = db_connect()
    cur = conn.cursor()

    cur.execute("SELECT COUNT(*) FROM players")
    players_count = cur.fetchone()[0]

    cur.execute("SELECT COUNT(*) FROM loot_messages")
    loot_count = cur.fetchone()[0]

    cur.execute("SELECT COUNT(*) FROM group_messages")
    group_count = cur.fetchone()[0]

    cur.execute("SELECT COUNT(*) FROM drops")
    drops_count = cur.fetchone()[0]

    cur.execute("SELECT COUNT(*) FROM players WHERE banned = 1")
    banned_count = cur.fetchone()[0]

    conn.close()

    return (
        "<b>📊 Статистика</b>\n\n"
        f"<b>Игроков:</b> {players_count}\n"
        f"<b>Сообщений в пуле:</b> {loot_count}\n"
        f"<b>Сохранённых сообщений группы:</b> {group_count}\n"
        f"<b>Всего выбиваний:</b> {drops_count}\n"
        f"<b>Забаненных:</b> {banned_count}"
    )


# =========================
# АДМИН
# =========================

def is_admin(user_id: int) -> bool:
    return user_id == ADMIN_ID


def handle_admin_state(user_id: int, text: str, chat_id: int) -> bool:
    state = USER_STATE.get(user_id)

    if state == "await_add_message":
        parts = text.split("|")
        if len(parts) != 2:
            send_message(
                chat_id,
                "<b>Формат неверный.</b>\n\nОтправь так:\n<code>редкость | текст</code>\n\nПример:\n<code>epic | Это очень красивая цитата</code>",
                reply_markup=admin_keyboard()
            )
            return True

        rarity = parts[0].strip().lower()
        msg_text = parts[1].strip()

        if rarity not in RARITY_CHANCES:
            send_message(
                chat_id,
                "Редкость должна быть: <code>common</code>, <code>rare</code>, <code>epic</code>, <code>legendary</code>",
                reply_markup=admin_keyboard()
            )
            return True

        if len(msg_text) < 3:
            send_message(chat_id, "Текст слишком короткий.", reply_markup=admin_keyboard())
            return True

        add_loot_message(msg_text, rarity, source_type="manual", source_user_id=user_id)
        USER_STATE.pop(user_id, None)

        send_message(
            chat_id,
            f"<b>✅ Сообщение добавлено</b>\n\n{build_quote_card(msg_text, rarity)}",
            reply_markup=admin_keyboard()
        )
        return True

    if state == "await_ban_user":
        try:
            target_id = int(text.strip())
            set_ban(target_id, 1)
            USER_STATE.pop(user_id, None)
            send_message(chat_id, f"🚫 Пользователь <code>{target_id}</code> забанен.", reply_markup=admin_keyboard())
        except ValueError:
            send_message(chat_id, "Отправь только числовой ID пользователя.", reply_markup=admin_keyboard())
        return True

    if state == "await_unban_user":
        try:
            target_id = int(text.strip())
            set_ban(target_id, 0)
            USER_STATE.pop(user_id, None)
            send_message(chat_id, f"✅ Пользователь <code>{target_id}</code> разбанен.", reply_markup=admin_keyboard())
        except ValueError:
            send_message(chat_id, "Отправь только числовой ID пользователя.", reply_markup=admin_keyboard())
        return True

    return False


# =========================
# АВТОДОБАВЛЕНИЕ РАЗ В 5 МИНУТ
# =========================

def auto_add_message_if_needed() -> None:
    now = int(time.time())
    last_ts = int(get_setting("last_auto_add_ts", "0"))

    if now - last_ts < AUTO_ADD_INTERVAL:
        return

    group_msg = pick_random_group_message_for_loot()
    if group_msg is None:
        set_setting("last_auto_add_ts", str(now))
        return

    rarity = roll_rarity()
    add_loot_message(
        text=group_msg["text"],
        rarity=rarity,
        source_type="auto_group",
        source_user_id=group_msg["user_id"]
    )
    mark_group_message_used(group_msg["id"])
    set_setting("last_auto_add_ts", str(now))

    try:
        send_message(ADMIN_ID, build_auto_added_text(group_msg, rarity), reply_markup=private_keyboard(is_admin=True))
    except Exception as e:
        print("Не удалось отправить админу ЛС:", e)


# =========================
# ОБРАБОТКА
# =========================

def handle_private_message(message: dict) -> None:
    chat_id = message["chat"]["id"]
    from_user = message["from"]
    user_id = from_user["id"]
    username = from_user.get("username")
    first_name = from_user.get("first_name")
    text = (message.get("text") or "").strip()

    player = get_or_create_player(user_id, username, first_name)

    if is_banned(user_id):
        send_message(chat_id, "⛔ Ты заблокирован у бота.")
        return

    if is_admin(user_id) and handle_admin_state(user_id, text, chat_id):
        return

    lower_text = text.lower()

    if lower_text == "/start":
        send_message(
            chat_id,
            "<b>Добро пожаловать</b>\n\n"
            "Пиши <b>сооб</b>, чтобы выбить сообщение.\n"
            "Или открой кабинет кнопкой ниже.",
            reply_markup=private_keyboard(is_admin=is_admin(user_id))
        )
        return

    if lower_text in ("👤 кабинет", "кабинет"):
        send_message(
            chat_id,
            build_profile_text(player),
            reply_markup=private_keyboard(is_admin=is_admin(user_id))
        )
        return

    if lower_text in ("🎴 сооб", "сооб"):
        loot = get_random_loot()
        if loot is None:
            send_message(chat_id, "Пока что в базе нет сообщений для выбивания.", reply_markup=private_keyboard(is_admin=is_admin(user_id)))
            return

        save_drop(user_id, loot["id"], loot["rarity"])
        send_message(
            chat_id,
            build_quote_card(loot["text"], loot["rarity"]),
            reply_markup=private_keyboard(is_admin=is_admin(user_id))
        )
        return

    if is_admin(user_id):
        if lower_text == "🛠 админ-панель":
            send_message(chat_id, build_admin_panel_text(), reply_markup=admin_keyboard())
            return

        if lower_text == "➕ добавить сообщение":
            USER_STATE[user_id] = "await_add_message"
            send_message(
                chat_id,
                "<b>Отправь сообщение в формате:</b>\n<code>редкость | текст</code>\n\n"
                "Пример:\n<code>rare | Красивое случайное сообщение</code>",
                reply_markup=admin_keyboard()
            )
            return

        if lower_text == "🚫 забанить":
            USER_STATE[user_id] = "await_ban_user"
            send_message(chat_id, "Отправь ID пользователя для бана.", reply_markup=admin_keyboard())
            return

        if lower_text == "✅ разбанить":
            USER_STATE[user_id] = "await_unban_user"
            send_message(chat_id, "Отправь ID пользователя для разбана.", reply_markup=admin_keyboard())
            return

        if lower_text == "📊 статистика":
            send_message(chat_id, build_stats_text(), reply_markup=admin_keyboard())
            return

        if lower_text == "🔙 назад":
            USER_STATE.pop(user_id, None)
            send_message(chat_id, "Возврат в главное меню.", reply_markup=private_keyboard(is_admin=True))
            return

    send_message(
        chat_id,
        "Доступно:\n"
        "• <b>сооб</b>\n"
        "• <b>Кабинет</b>",
        reply_markup=private_keyboard(is_admin=is_admin(user_id))
    )


def handle_group_message(message: dict) -> None:
    from_user = message.get("from", {})
    text = message.get("text") or ""

    user_id = from_user.get("id")
    username = from_user.get("username")
    first_name = from_user.get("first_name")

    if not user_id:
        return

    get_or_create_player(user_id, username, first_name)

    if is_banned(user_id):
        return

    chat_id = message["chat"]["id"]
    message_id = message["message_id"]

    save_group_message(chat_id, message_id, user_id, username, first_name, text)

    lower_text = text.strip().lower()

    if lower_text == "сооб":
        loot = get_random_loot()
        if loot is None:
            send_message(chat_id, "Пока нет сообщений для выбивания.")
            return

        save_drop(user_id, loot["id"], loot["rarity"])
        send_message(chat_id, build_quote_card(loot["text"], loot["rarity"]))


def handle_message(message: dict) -> None:
    chat_type = message.get("chat", {}).get("type")

    if chat_type == "private":
        handle_private_message(message)
    elif chat_type in ("group", "supergroup"):
        handle_group_message(message)


# =========================
# ЗАПУСК
# =========================

def main() -> None:
    init_db()
    print("Бот запущен")
    offset = None

    while True:
        try:
            auto_add_message_if_needed()

            updates = get_updates(offset=offset, timeout=30)

            for update in updates:
                offset = update["update_id"] + 1

                if "message" in update:
                    handle_message(update["message"])

        except Exception as e:
            print("Ошибка:", e)
            time.sleep(3)


if __name__ == "__main__":
    main()