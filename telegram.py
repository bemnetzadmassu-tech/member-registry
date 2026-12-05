# telegram.py
# Full secure linking flow:
#   1. User types first + middle name
#   2. If multiple matches → ask for last name
#   3. If phone in DB → confirm with last 4 digits
#   4. If phone missing → ask them to enter it (saved to DB)
#   5. On success → link TelegramChatId, generate 6-digit ProfileToken

import re
import secrets
import telegramtemplates as tg


def _generate_token():
    return f"{secrets.randbelow(900000) + 100000}"


def handle_update(update, get_conn):
    message = update.get("message", {})
    if not message:
        return {"ok": True}

    chat_id = message.get("chat", {}).get("id")
    chat_type = message.get("chat", {}).get("type", "private")
    text = (message.get("text") or "").strip()

    if not chat_id or not text:
        return {"ok": True}

    if text.startswith("/start"):
        if chat_type in ["group", "supergroup"]:
            tg.send_telegram_message(
                chat_id,
                "👋 እባክዎ የግል መልእክት ለመላክ ቦቱን በግል ይጫኑ።\n"
                f"👉 https://t.me/MyMemberedirBot_bot?start=hello"
            )
            return {"ok": True}

        conn = get_conn()
        try:
            conn.execute(
                "DELETE FROM pending_verifications WHERE TelegramID = ?",
                (str(chat_id),)
            )
        finally:
            conn.close()

        tg.send_telegram_message(
            chat_id,
            "👋 <b>እንኳን ደህና መጡ!</b>\n\n"
            "ለመጀመር እባክዎ <b>የመጀመሪያ እና የአባት ስምዎን</b> ይጻፉ "
            "(ለምሳሌ፡ <code>ኢሳያስ አድማሱ</code>)።\n\n"
            "Please type your <b>first and middle/father name</b>."
        )
        return {"ok": True}

    if chat_type in ["group", "supergroup"]:
        return {"ok": True}

    return _process_private_message(chat_id, text, get_conn)


def _process_private_message(chat_id, text, get_conn):
    conn = get_conn()
    try:
        pending = conn.execute(
            "SELECT MemberID, Stage FROM pending_verifications "
            "WHERE TelegramID = ? AND ExpiresAt > datetime('now')",
            (str(chat_id),)
        ).rows

        if pending:
            target, stage = pending[0]
            if stage == "awaiting_lastname":
                return _handle_lastname(chat_id, text, target, get_conn)
            if stage == "awaiting_phone":
                return _handle_phone(chat_id, text, target, get_conn)
            if stage == "awaiting_phone_confirm":
                return _handle_phone_confirm(chat_id, text, target, get_conn)

        return _handle_name_search(chat_id, text, get_conn)
    finally:
        conn.close()


def _handle_name_search(chat_id, text, get_conn):
    clean = text.strip()
    if not clean:
        tg.send_telegram_message(chat_id, "❌ እባክዎ ስምዎን ይጻፉ።")
        return {"ok": True}

    conn = get_conn()
    try:
        rows = conn.execute(
            "SELECT MemberID, FullName, TelegramChatId, ContactNumber "
            "FROM Members WHERE FullName LIKE ?",
            (f"%{clean}%",)
        ).rows

        print(f"[Search] Input: '{clean}' | Found: {len(rows)}", flush=True)

        if not rows:
            tg.send_telegram_message(
                chat_id,
                "❌ ስም አልተገኘም። እባክዎ /start ይጫኑ እና እንደገና ይሞክሩ።"
            )
            return {"ok": True}

        if len(rows) == 1:
            return _proceed_to_verification(chat_id, rows[0], get_conn)

        conn.execute(
            "INSERT OR REPLACE INTO pending_verifications "
            "(TelegramID, MemberID, Stage, ExpiresAt) "
            "VALUES (?, ?, 'awaiting_lastname', datetime('now', '+15 minutes'))",
            (str(chat_id), clean)
        )
        tg.send_telegram_message(
            chat_id,
            f"🔍 በዚህ ስም <b>{len(rows)}</b> አባላት ተገኝተዋል።\n\n"
            "ለመለየት እባክዎ <b>የአያት ስምዎን</b> (የመጨረሻ ስም) ይጻፉ።\n\n"
            "We found multiple members with that name. "
            "Please type your <b>last name</b>."
        )
        return {"ok": True}
    finally:
        conn.close()


def _handle_lastname(chat_id, text, previous_name, get_conn):
    if not previous_name:
        tg.send_telegram_message(chat_id, "❌ ስህተት። እባክዎ /start ይጫኑ።")
        return {"ok": True}

    conn = get_conn()
    try:
        full = f"{previous_name} {text.strip()}".strip()
        rows = conn.execute(
            "SELECT MemberID, FullName, TelegramChatId, ContactNumber "
            "FROM Members WHERE FullName LIKE ?",
            (f"%{full}%",)
        ).rows
        if not rows:
            rows = conn.execute(
                "SELECT MemberID, FullName, TelegramChatId, ContactNumber "
                "FROM Members WHERE FullName LIKE ?",
                (f"%{text.strip()}%",)
            ).rows

        if len(rows) == 1:
            conn.execute(
                "DELETE FROM pending_verifications WHERE TelegramID = ?",
                (str(chat_id),)
            )
            return _proceed_to_verification(chat_id, rows[0], get_conn)

        conn.execute(
            "DELETE FROM pending_verifications WHERE TelegramID = ?",
            (str(chat_id),)
        )
        if not rows:
            tg.send_telegram_message(
                chat_id, "❌ ስም አልተገኘም። እባክዎ /start ይጫኑ።"
            )
        else:
            tg.send_telegram_message(
                chat_id,
                "❌ አሁንም ብዙ አባላት ተገኝተዋል። እባክዎ የመመዝገቢያ ቢሮን ያግኙ።"
            )
        return {"ok": True}
    finally:
        conn.close()


def _proceed_to_verification(chat_id, member_row, get_conn):
    member_id, full_name, existing_tg, db_phone = member_row

    if existing_tg and str(existing_tg) != str(chat_id):
        tg.send_telegram_message(
            chat_id,
            f"⚠️ <b>ተቆልፏል (Locked)</b>\n\n"
            f"መለያው ({full_name}) አስቀድሞ ከሌላ የቴሌግራም አካውንት ጋር ተገናኝቷል።\n"
            f"እባክዎ የመመዝገቢያ ቢሮን ያግኙ።"
        )
        return {"ok": True}

    if existing_tg and str(existing_tg) == str(chat_id):
        conn = get_conn()
        try:
            t = conn.execute(
                "SELECT ProfileToken FROM Members WHERE MemberID = ?",
                (member_id,)
            ).rows
            token = t[0][0] if t and t[0][0] else "(no token)"
        finally:
            conn.close()
        tg.send_telegram_message(
            chat_id,
            f"✅ አስቀድመው ተገናኝተዋል!\n\n"
            f"👤 {full_name}\n"
            f"🆔 <b>Member ID:</b> <code>{member_id}</code>\n"
            f"🔑 <b>Token:</b> <code>{token}</code>"
        )
        return {"ok": True}

    conn = get_conn()
    try:
        if not db_phone or not str(db_phone).strip():
            conn.execute(
                "INSERT OR REPLACE INTO pending_verifications "
                "(TelegramID, MemberID, Stage, ExpiresAt) "
                "VALUES (?, ?, 'awaiting_phone', datetime('now', '+15 minutes'))",
                (str(chat_id), member_id)
            )
            tg.send_telegram_message(
                chat_id,
                f"🔍 እርስዎ <b>{full_name}</b> ነዎት?\n\n"
                f"በዳታቤዝ ውስጥ ስልክ ቁጥር የለም። እባክዎ <b>የስልክ ቁጥርዎን</b> ይጻፉ "
                f"(ለምሳሌ፡ 0911223344)።"
            )
        else:
            conn.execute(
                "INSERT OR REPLACE INTO pending_verifications "
                "(TelegramID, MemberID, Stage, ExpiresAt) "
                "VALUES (?, ?, 'awaiting_phone_confirm', datetime('now', '+15 minutes'))",
                (str(chat_id), member_id)
            )
            tg.send_telegram_message(
                chat_id,
                f"🔍 እርስዎ <b>{full_name}</b> ነዎት?\n\n"
                f"ለደህንነት እባክዎ <b>የመጨረሻዎቹ 4 አሃዞች</b> ይጻፉ።"
            )
        return {"ok": True}
    finally:
        conn.close()


def _handle_phone(chat_id, text, member_id, get_conn):
    cleaned = re.sub(r"\D", "", text)
    if len(cleaned) < 9:
        tg.send_telegram_message(
            chat_id, "❌ ልክ ያልሆነ ስልክ ቁጥር። እባክዎ ቢያንስ 9 አሃዞችን ይጻፉ።"
        )
        return {"ok": True}
    if cleaned.startswith("251"):
        cleaned = "0" + cleaned[3:]

    token = _generate_token()
    conn = get_conn()
    try:
        cur = conn.execute(
            "SELECT TelegramChatId FROM Members WHERE MemberID = ?",
            (member_id,)
        ).rows
        if cur and cur[0][0] and str(cur[0][0]) != str(chat_id):
            conn.execute(
                "DELETE FROM pending_verifications WHERE TelegramID = ?",
                (str(chat_id),)
            )
            tg.send_telegram_message(chat_id, "⚠️ ተቆልፏል።")
            return {"ok": True}

        conn.execute(
            "UPDATE Members SET ContactNumber = ?, TelegramChatId = ?, "
            "ProfileToken = ? WHERE MemberID = ?",
            (cleaned, str(chat_id), token, member_id)
        )
        conn.execute(
            "DELETE FROM pending_verifications WHERE TelegramID = ?",
            (str(chat_id),)
        )
        m = conn.execute(
            "SELECT FullName FROM Members WHERE MemberID = ?",
            (member_id,)
        ).rows[0]
        tg.send_telegram_message(
            chat_id,
            f"✅ <b>ተመዝግቧል እና ተገናኝቷል!</b>\n\n"
            f"👤 {m[0]}\n"
            f"📞 {cleaned}\n"
            f"🆔 <b>Member ID:</b> <code>{member_id}</code>\n"
            f"🔑 <b>Token:</b> <code>{token}</code>\n\n"
            f"⚠️ <b>ይህን ቁጥር ያስታውሱ።</b>"
        )
    finally:
        conn.close()
    return {"ok": True}


def _handle_phone_confirm(chat_id, text, member_id, get_conn):
    cleaned = re.sub(r"\D", "", text)
    if len(cleaned) < 4:
        tg.send_telegram_message(chat_id, "❌ እባክዎ የመጨረሻዎቹ 4 አሃዞችን ይጻፉ።")
        return {"ok": True}

    conn = get_conn()
    try:
        rows = conn.execute(
            "SELECT FullName, ContactNumber FROM Members WHERE MemberID = ?",
            (member_id,)
        ).rows
        if not rows:
            tg.send_telegram_message(chat_id, "❌ ስህተት። እባክዎ /start ይጫኑ።")
            return {"ok": True}
        full_name, db_phone = rows[0]
        db_digits = re.sub(r"\D", "", str(db_phone or ""))

        if len(db_digits) < 4 or db_digits[-4:] != cleaned[-4:]:
            tg.send_telegram_message(
                chat_id,
                "❌ ቁጥሩ አልተመሳሰለም። እባክዎ እንደገና ይሞክሩ።"
            )
            return {"ok": True}

        token = _generate_token()
        conn.execute(
            "UPDATE Members SET TelegramChatId = ?, ProfileToken = ? "
            "WHERE MemberID = ?",
            (str(chat_id), token, member_id)
        )
        conn.execute(
            "DELETE FROM pending_verifications WHERE TelegramID = ?",
            (str(chat_id),)
        )
        tg.send_telegram_message(
            chat_id,
            f"✅ <b>ተረጋግጧል!</b>\n\n"
            f"👤 {full_name}\n"
            f"🆔 <b>Member ID:</b> <code>{member_id}</code>\n"
            f"🔑 <b>Token:</b> <code>{token}</code>\n\n"
            f"⚠️ <b>ይህን ቁጥር ያስታውሱ።</b>"
        )
    finally:
        conn.close()
    return {"ok": True}