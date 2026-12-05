# telegramtemplates.py
import os
import json
import logging
import urllib.error
import urllib.request
from datetime import datetime

from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

def send_telegram_message(chat_id, text):
    """
    Sends a formatted HTML message to a specific Telegram chat.
    Returns True if successful, False otherwise.
    """
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = str(chat_id or "").strip()
    if not token or not chat_id:
        logger.warning(
            "Telegram notification skipped: bot token or chat ID is missing."
        )
        return False
    if not isinstance(text, str) or not text:
        logger.warning("Telegram notification skipped: message text is empty.")
        return False

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }

    try:
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=10) as response:
            result = json.loads(response.read().decode("utf-8"))
            if (
                response.status == 200
                and isinstance(result, dict)
                and result.get("ok") is True
            ):
                return True
            logger.error("Telegram API did not confirm message delivery.")
    except urllib.error.HTTPError as error:
        logger.error("Telegram API returned HTTP %s.", error.code)
    except urllib.error.URLError as error:
        logger.error(
            "Telegram request failed (%s).", type(error.reason).__name__
        )
    except OSError as error:
        logger.error("Telegram request failed (%s).", type(error).__name__)
    except (json.JSONDecodeError, UnicodeDecodeError):
        logger.error("Telegram API returned an invalid response.")
    return False

# ============================================================
# TEMPLATES
# ============================================================

def tpl_new_member(member_id, full_name, phone=""):
    """Sent when a new member is approved."""
    phone_text = f"\n📞 <b>ስልክ:</b> {phone}" if phone else ""
    return (
        f"🎉 <b>አዲስ አባል ተመዝግቧል! (New Member Registered)</b>\n\n"
        f"👤 <b>ስም:</b> {full_name}\n"
        f"🆔 <b>የአባልነት ቁጥር:</b> {member_id}{phone_text}\n"
        f"📅 <b>ቀን:</b> {datetime.now().strftime('%Y-%m-%d')}\n\n"
        f"<i>የቡልጋሪያ እና አካባቢዋ አብሮ አደጎች ዕድር</i>"
    )

def tpl_announcement(title, body):
    """General purpose announcement for the group."""
    return (
        f"📢 <b>ማስታወቂያ (Announcement)</b>\n\n"
        f"<b>{title}</b>\n\n"
        f"{body}\n\n"
        f"<i>የቡልጋሪያ እና አካባቢዋ አብሮ አደጎች ዕድር</i>"
    )

def tpl_event_reminder(event_name, event_date, location, notes=""):
    """Reminder for a meeting or community event."""
    notes_text = f"\n📝 <b>ማስታወሻ:</b> {notes}" if notes else ""
    return (
        f"🗓️ <b>የጋራ ስብሰባ ማስታወሻ (Event Reminder)</b>\n\n"
        f"<b>ዝግጅት:</b> {event_name}\n"
        f"<b>ቀን:</b> {event_date}\n"
        f"<b>ቦታ:</b> {location}{notes_text}\n\n"
        f"<i>እባክዎ በሰዓቱ ይገኙ።</i>"
    )

def tpl_alert(alert_message):
    """Urgent or important alerts."""
    return (
        f"⚠️ <b>አስቸኳይ ማሳወቂያ (Important Alert)</b>\n\n"
        f"{alert_message}\n\n"
        f"<i>የቡልጋሪያ እና አካባቢዋ አብሮ አደጎች ዕድር</i>"
    )

def tpl_profile_link(member_id, full_name, profile_url):
    """Sent privately to a member with their secure profile link."""
    return (
        f"🔐 <b>የግል መገለጫዎ (Your Personal Profile)</b>\n\n"
        f"ሰላም {full_name},\n\n"
        f"የእርስዎን የግል እና የቤተሰብ መረጃ ለማየት ከታች ያለውን ሊንክ ይጫኑ።\n"
        f"<b>ይህ ሊንክ ለእርስዎ ብቻ ነው። እባክዎ ለማንም አያጋሩት።</b>\n\n"
        f"👉 <a href='{profile_url}'>የእኔ መገለጫ ክፈት (Open My Profile)</a>\n\n"
        f"🆔 <b>የአባልነት ቁጥር:</b> {member_id}\n\n"
        f"<i>የቡልጋሪያ እና አካባቢዋ አብሮ አደጎች ዕድር</i>"
    )

def tpl_contribution_reminder(member_id, full_name, amount, due_date):
    """Sent to remind a member about their Edir contribution."""
    return (
        f"💰 <b>የመዋጮ ማስታወሻ (Contribution Reminder)</b>\n\n"
        f"ሰላም {full_name} (ID: {member_id}),\n"
        f"የዚህ ወር የዕድር መዋጮዎ መጠን <b>{amount} ብር</b> ነው።\n"
        f"እባክዎ እስከ <b>{due_date}</b> ይክፈሉ።\n\n"
        f"<i>አመሰግናለሁ!</i>"
    )