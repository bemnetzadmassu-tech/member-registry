# telegram.py
import re
import telegramtemplates as tg


def _normalize_amharic(text):
    """
    Collapses common Amharic fidel variants into a canonical form
    so that slightly different spellings can still match.
    """
    if not text:
        return ""
    # Map visually similar/different fidel variations to a single character
    mapping = {
        "ኣ": "አ", "ዐ": "አ", "ዓ": "አ",  # a-variants
        "ሃ": "ሀ", "ሐ": "ሀ", "ኀ": "ሀ", "ኻ": "ሀ", "ኃ": "ሀ",  # ha-variants
        "ሠ": "ሰ",  # sa-variants
        "ፀ": "ጸ", "ፃ": "ጸ", "ፄ": "ጸ", "ፅ": "ጸ", "ፆ": "ጸ",  # tsa-variants
        "ጸ": "ጸ",
        "ዟ": "ዘ", "ዠ": "ዘ",  # za-variants
        "ጨ": "ቸ",  # cha-variants
        "ጪ": "ቺ", "ጭ": "ቺ", "ጮ": "ቺ", "ጯ": "ቺ",  # chi-variants
        "ኘ": "ነ", "ኙ": "ኑ", "ኚ": "ኒ", "ኛ": "ና", "ኜ": "ኔ", "ኝ": "ን", "ኞ": "ኖ",  # nya-variants
    }
    result = []
    for ch in text:
        result.append(mapping.get(ch, ch))
    return "".join(result)


def handle_update(update, get_conn):
    """
    Processes a Telegram update.
    - update: the raw JSON dict from Telegram's webhook
    - get_conn: the database connection factory from app.py
    Returns a dict, always {"ok": True} for Telegram to acknowledge receipt.
    """
    message = update.get("message", {})
    
    if not message:
        return {"ok": True}
        
    chat_id = message.get("chat", {}).get("id")
    chat_type = message.get("chat", {}).get("type", "private")
    text = (message.get("text") or "").strip()

    if not chat_id or not text:
        return {"ok": True}

    # ---------------------------------------------------------
    # 1. Handle /start
    # ---------------------------------------------------------
    if text.startswith("/start"):
        # Group chat: send them to private
        if chat_type in ["group", "supergroup"]:
            tg.send_telegram_message(
                chat_id,
                "👋 እባክዎ የግል መልእክት ለመላክ ቦቱን በግል ይጫኑ (Please message me privately to link your account).\n"
                f"👉 https://t.me/MyMemberedirBot_bot?start=hello"
            )
            return {"ok": True}

        # Private chat: send welcome
        tg.send_telegram_message(
            chat_id,
            "👋 <b>Welcome to the Edir Bot!</b>\n\n"
            "To find and link your account, please reply with your <b>Full Name</b> "
            "(First and Last Name, in Amharic, e.g., <code>አበበ በቀለ</code>).\n\n"
            "If you know your Member ID, you can also type it (e.g., <code>BU-036</code>)."
        )
        return {"ok": True}

    # ---------------------------------------------------------
    # 2. Ignore non-start text in groups (prevent spam)
    # ---------------------------------------------------------
    if chat_type in ["group", "supergroup"]:
        return {"ok": True}

    # ---------------------------------------------------------
    # 3. Search logic (Private chat only)
    # ---------------------------------------------------------
    return _search_and_link(chat_id, text, get_conn)


def _link_by_id(chat_id, member_id, get_conn):
    """Links a user by their exact Member ID."""
    conn = get_conn()
    try:
        member = conn.execute(
            "SELECT FullName FROM Members WHERE MemberID = ?", (member_id,)
        ).rows
        if member:
            conn.execute(
                "UPDATE Members SET TelegramChatId = ? WHERE MemberID = ?",
                (str(chat_id), member_id)
            )
            tg.send_telegram_message(
                chat_id,
                f"✅ <b>ተገናኝቷል! (Linked!)</b>\n\n"
                f"መለያዎ ከ <b>{member[0][0]}</b> ጋር ተገናኝቷል (ID: {member_id}).\n"
                f"Your account is now linked to <b>{member[0][0]}</b>."
            )
        else:
            tg.send_telegram_message(
                chat_id,
                "❌ Member ID not found. Please check your ID and try again."
            )
    finally:
        conn.close()
    return {"ok": True}


def _search_and_link(chat_id, text, get_conn):
    """Searches by Member ID or Amharic Full Name and links the account."""
    conn = get_conn()
    try:
        clean_text = text.strip()
        members = []

        # A. Member ID
        if clean_text.upper().startswith("BU-"):
            members = conn.execute(
                "SELECT MemberID, FullName FROM Members WHERE UPPER(MemberID) = ?",
                (clean_text.upper(),)
            ).rows

        # B. Full Name — try exact substring first
        else:
            members = conn.execute(
                "SELECT MemberID, FullName FROM Members WHERE FullName LIKE ?",
                (f"%{clean_text}%",)
            ).rows

            # If no match and the input has multiple words, try each word separately
            if not members and " " in clean_text:
                for word in clean_text.split():
                    if len(word) >= 2:
                        members = conn.execute(
                            "SELECT MemberID, FullName FROM Members WHERE FullName LIKE ?",
                            (f"%{word}%",)
                        ).rows
                        if members:
                            break

        print(f"[Bot Search] Input: '{clean_text}' | Found: {len(members)}", flush=True)

        if not members:
            tg.send_telegram_message(
                chat_id,
                "❌ <b>ስም አልተገኘም (Name not found)</b>\n\n"
                "እባክዎ ሙሉ ስምዎን በ<b>አማርኛ</b> ይጻፉ (ለምሳሌ፡ <code>አበበ በቀለ</code>)።\n"
                "ወይም የአባልነት ቁጥርዎን ይጻፉ (ለምሳሌ፡ <code>BU-036</code>)።"
            )
            return {"ok": True}

        if len(members) == 1:
            member_id, full_name = members[0]
            conn.execute(
                "UPDATE Members SET TelegramChatId = ? WHERE MemberID = ?",
                (str(chat_id), member_id)
            )
            tg.send_telegram_message(
                chat_id,
                f"🔍 <b>ተገኝተዋል! (Found you!)</b>\n\n"
                f"👤 <b>ስም:</b> {full_name}\n"
                f"🆔 <b>የአባልነት ቁጥር:</b> <code>{member_id}</code>\n\n"
                f"ቴሌግራምዎ ከዚህ መገለጫ ጋር ተገናኝቷል።"
            )
        else:
            msg = (
                "🔍 <b>ብዙ አባላት ተገኝተዋል (Multiple members found)</b>\n\n"
                "እባክዎ የእርስዎን <b>የአባልነት ቁጥር</b> ይምረጡ እና ይጻፉ፡\n\n"
            )
            for m in members[:10]:
                msg += f"• <code>{m[0]}</code> — {m[1]}\n"
            if len(members) > 10:
                msg += f"\n<i>...እና ሌሎች {len(members) - 10}።</i>"
            tg.send_telegram_message(chat_id, msg)

    except Exception as e:
        print(f"[Bot Search] Error: {e}", flush=True)
        tg.send_telegram_message(
            chat_id,
            "⚠️ ስህተት ተፈጥሯል። እባክዎ እንደገና ይሞክሩ። (An error occurred. Please try again.)"
        )
    finally:
        conn.close()
    return {"ok": True}