import json
import os
import threading
import logging
from typing import List, Optional

from telegram import Update
from telegram.constants import ChatType
from telegram.ext import Application, CommandHandler, MessageHandler, ContextTypes, filters
BOT_TOKEN = "7664308093:AAFyFGGPFe_me0-B07eYir37_3tDFl1EPSM"
OWNER_ID = 824111058

DB_FILE = "banned_words.json"
_LOCK = threading.RLock()

logging.basicConfig(
    format="%(asctime)s — %(levelname)s — %(name)s — %(message)s",
    level=logging.INFO
)
log = logging.getLogger("anti-voice-words-bot")

def _load_db() -> dict:
    if not os.path.exists(DB_FILE):
        return {}
    try:
        with open(DB_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}

def _save_db(db: dict) -> None:
    tmp = DB_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(db, f, ensure_ascii=False, indent=2)
    os.replace(tmp, DB_FILE)

def _normalize_words(words: List[str]) -> List[str]:
    out = []
    for w in words:
        w = (w or "").strip().lower()
        if w:
            out.append(w)
    return out

def list_words_for_key(key: str) -> List[str]:
    with _LOCK:
        db = _load_db()
        return db.get(key, [])

def add_words_for_key(key: str, words: List[str]) -> int:
    words = _normalize_words(words)
    if not words:
        return 0
    with _LOCK:
        db = _load_db()
        cur = set(db.get(key, []))
        before = len(cur)
        for w in words:
            cur.add(w)
        db[key] = sorted(cur)
        _save_db(db)
        return len(cur) - before

def remove_words_for_key(key: str, words: List[str]) -> int:
    words = _normalize_words(words)
    if not words:
        return 0
    with _LOCK:
        db = _load_db()
        cur = set(db.get(key, []))
        before = len(cur)
        for w in words:
            if w in cur:
                cur.remove(w)
        db[key] = sorted(cur)
        _save_db(db)
        return before - len(cur)

def list_words_effective(chat_id: int) -> List[str]:
    """
    Возвращает объединение: ГЛОБАЛЬНЫЕ + СЛОВА ЭТОГО ЧАТА
    """
    with _LOCK:
        db = _load_db()
        global_words = db.get("global", [])
        chat_words = db.get(str(chat_id), [])
        return sorted(set(global_words) | set(chat_words))

def _split_words(arg_text: str) -> List[str]:
    if not arg_text:
        return []
    for sep in ["\n", ","]:
        arg_text = arg_text.replace(sep, ";")
    return [x.strip() for x in arg_text.split(";") if x.strip()]

def _is_owner(update: Update) -> bool:
    u = update.effective_user
    return bool(u) and u.id == OWNER_ID

async def _require_owner(update: Update) -> bool:
    if not _is_owner(update):
        await update.effective_message.reply_text("это не ваш id")
        return False
    return True

def _find_banned_match(text: str, banned: List[str]) -> Optional[str]:
    t = (text or "").lower()
    if not t:
        return None
    for w in banned:
        if w and w in t:
            return w
    return None

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.effective_message.reply_text(
        "Модерирую группу: удаляю ГС и сообщения с запрещёнными словами.\n"
        "Редактировать словарь может только владелец.\n\n"
        "В личке с ботом команды управляют ГЛОБАЛЬНЫМ списком.\n"
        "В группе — списком ЭТОГО ЧАТА.\n\n"
        "Команды:\n"
        "/banword слово1;слово2 — добавить\n"
        "/unbanword слово1;слово2 — удалить\n"
        "/listwords — показать текущие слова"
    )

def _scope_key_and_label(update: Update) -> tuple[str, str]:
    chat = update.effective_chat
    if chat and chat.type in (ChatType.GROUP, ChatType.SUPERGROUP):
        return str(chat.id), "этого чата"
    return "global", "ГЛОБАЛЬНОГО списка"

async def banword(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await _require_owner(update):
        return
    key, label = _scope_key_and_label(update)
    txt = " ".join(context.args) if context.args else ""
    if not txt and update.message and update.message.reply_to_message:
        txt = update.message.reply_to_message.text or update.message.reply_to_message.caption or ""
    words = _split_words(txt)
    if not words:
        await update.effective_message.reply_text("Укажите слова: /banword слово1;слово2")
        return
    added = add_words_for_key(key, words)
    await update.effective_message.reply_text(f"Добавлено в {label}: {added}")

async def unbanword(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await _require_owner(update):
        return
    key, label = _scope_key_and_label(update)
    txt = " ".join(context.args) if context.args else ""
    words = _split_words(txt)
    if not words:
        await update.effective_message.reply_text("Укажите слова: /unbanword слово1;слово2")
        return
    removed = remove_words_for_key(key, words)
    await update.effective_message.reply_text(f"Удалено из {label}: {removed}")

async def listwords(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await _require_owner(update):
        return
    chat = update.effective_chat
    global_list = list_words_for_key("global")
    chat_list = list_words_for_key(str(chat.id)) if chat else []
    effective = sorted(set(global_list) | set(chat_list))

    def _fmt(lst: List[str]) -> str:
        if not lst:
            return "— (пусто)"
        chunk = []
        cur_len = 0
        parts = []
        for w in lst:
            line = w + "\n"
            if cur_len + len(line) > 3500:
                parts.append("".join(chunk))
                chunk, cur_len = [], 0
            chunk.append(line)
            cur_len += len(line)
        if chunk:
            parts.append("".join(chunk))
        return "\n---\n".join(parts)

    await update.effective_message.reply_text(
        f"ГЛОБАЛЬНЫЕ ({len(global_list)}):\n{_fmt(global_list)}"
    )
    if chat and chat.type in (ChatType.GROUP, ChatType.SUPERGROUP):
        await update.effective_message.reply_text(
            f"ЭТОТ ЧАТ ({len(chat_list)}):\n{_fmt(chat_list)}"
        )
    await update.effective_message.reply_text(
        f"ИТОГО ДЕЙСТВУЕТ ({len(effective)}):\n{_fmt(effective)}"
    )

async def moderate(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = update.effective_chat
    msg = update.effective_message
    if not chat or not msg:
        return

    if chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP):
        return

    try:
        if msg.voice:
            await msg.delete()
            log.debug("Удалено voice в чате %s", chat.id)
            return
    except Exception as e:
        log.warning("Не удалось удалить voice: %s", e)

    try:
        if msg.text and msg.text.startswith("/"):
            return

        text = msg.text or msg.caption or ""
        banned = list_words_effective(chat.id)  
        bad = _find_banned_match(text, banned)
        if bad:
            await msg.delete()
            log.info("Удалено сообщение по слову '%s' в чате %s", bad, chat.id)
            return
    except Exception as e:
        log.warning("Ошибка при проверке текста/подписи: %s", e)

def main():
    if BOT_TOKEN == "xxxxxxxxxxx":
        raise RuntimeError("Замените BOT_TOKEN на реальный токен вашего бота из @BotFather.")

    app = Application.builder().token(BOT_TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("banword", banword))
    app.add_handler(CommandHandler("unbanword", unbanword))
    app.add_handler(CommandHandler("listwords", listwords))

    app.add_handler(MessageHandler(filters.ALL & filters.ChatType.GROUPS, moderate), group=1)

    log.info("Bot is running...")
    app.run_polling(close_loop=False)


if __name__ == "__main__":
    main()
