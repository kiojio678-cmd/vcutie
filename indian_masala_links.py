"""One source of truth for Indian Masala welcome and follow-up links.

Use Railway environment variables, never hardcoded links inside message bodies.
The values are read when the bot process starts (Railway redeploy/restart after
changing Variables). No networking and no Telegram credentials are required.
"""

from dataclasses import dataclass
import re
from urllib.parse import urlsplit


# Existing owner-provided link is only a safe fallback when Railway Variables
# haven't been populated yet. It is not embedded in outgoing message templates.
DEFAULT_BACKUP_LINK = "https://t.me/+nV0FWY0l_icxMjRl"
OLD_MAIN_GROUP_LINK = "https://t.me/+qOrgVEw4c-VmZGY1"
OLD_BOT_DEMO_LINK = "https://t.me/Marathipaidbot?start=indianmasala_demo"


@dataclass(frozen=True)
class PromoLinks:
    demo: str
    backup: str
    main_channel: str = ""
    main_group: str = ""


def _valid_telegram_link(raw):
    link = str(raw or "").strip()
    if not link or re.search(r"[\x00-\x20\x7f<>]", link):
        return ""
    try:
        parsed = urlsplit(link)
    except ValueError:
        return ""
    if parsed.scheme.lower() != "https" or (parsed.hostname or "").lower() not in {"t.me", "telegram.me"}:
        return ""
    if parsed.username or parsed.password or not parsed.path or parsed.path == "/":
        return ""
    return link


def resolve_promo_links(env, *, bot_username, demo_payload, backup_fallback=DEFAULT_BACKUP_LINK):
    """Explicit demo URL takes priority; backup inherits the main CTA URL.

    Keeping MAIN_CHANNEL_BACKUP_LINK as the single shared source prevents the
    public buttons, initial DM and follow-ups from drifting apart. The optional
    MAIN_GROUP_LINK is intentionally empty by default (the previous invite is
    no longer assumed valid).
    """
    bot = str(bot_username or "Marathipaidbot").strip().lstrip("@")
    payload = str(demo_payload or "indianmasala_demo").strip()
    constructed_demo = f"https://t.me/{bot}?start={payload}"
    demo = _valid_telegram_link(env.get("INDIAN_MASALA_DEMO_LINK")) or _valid_telegram_link(constructed_demo)
    backup = (
        _valid_telegram_link(env.get("MAIN_CHANNEL_BACKUP_LINK"))
        or _valid_telegram_link(env.get("BACKUP_GROUP_LINK"))
        or _valid_telegram_link(backup_fallback)
        or DEFAULT_BACKUP_LINK
    )
    # A main *channel* is separate from the backup channel and paid group.
    # Never guess its invite link from a Telegram numeric chat ID or reuse an
    # old backup invite. Owners supply it explicitly in Railway Variables.
    main_channel = (
        _valid_telegram_link(env.get("INDIAN_MASALA_MAIN_CHANNEL_LINK"))
        or _valid_telegram_link(env.get("MAIN_CHANNEL_LINK"))
    )
    main_group = _valid_telegram_link(env.get("INDIAN_MASALA_MAIN_GROUP_LINK"))
    return PromoLinks(demo=demo, backup=backup, main_channel=main_channel, main_group=main_group)


DEFAULT_WELCOME_TEMPLATE = (
    "Hiiii 👋🔥\n"
    "मी Indian Masala – Main Group चा Admin आहे 👑\n\n"
    "😍 आपली Indian Masala Paid Premium Group साठी Join Request आली आहे.\n\n"
    "🎁 7 मिनिटांचा FREE Demo पाहायचा आहे?\n"
    "Demo पाहण्यासाठी Bot Start करा 👇\n"
    "{DEMO_LINK}\n\n"
    "🔥 अनेक Premium Groups Available\n"
    "💰 Plans फक्त ₹150 पासून\n"
    "💎 ₹300 मध्ये Full Premium Access\n"
    "⏳ 30 Days Membership\n\n"
    "{MAIN_CHANNEL_BLOCK}"
    "{MAIN_GROUP_BLOCK}"
    "🔔 नवीन Backup Channel Join करा 👇\n"
    "{BACKUP_LINK}\n\n"
    "Interested असाल तर फक्त “YES” पाठवा ✅\n"
    "मी Groups List + Full Details पाठवतो ❤️\n\n"
    "— Admin, Indian Masala 👑"
)


def render_link_template(template, links, *, ensure_links=False):
    """Resolve literal placeholders and known legacy URLs in a custom message.

    Available tokens: {DEMO_LINK}, {BACKUP_LINK}, {MAIN_CHANNEL_LINK},
    {MAIN_GROUP_LINK}.
    Existing messages containing the *known* retired links are migrated; other
    user-supplied URLs are not silently interpreted or overwritten.
    """
    message = str(template or "")
    # The old main-group URL must never reappear just because an old custom
    # JOIN_REQUEST_DM_TEXT is still present in Railway Variables.
    message = message.replace(OLD_MAIN_GROUP_LINK, "{MAIN_GROUP_LINK}" if links.main_group else "{BACKUP_LINK}")
    message = message.replace(DEFAULT_BACKUP_LINK, "{BACKUP_LINK}")
    message = message.replace(OLD_BOT_DEMO_LINK, "{DEMO_LINK}")
    # Default welcome text has a conditional full group section. Custom templates
    # may instead use the individual {MAIN_GROUP_LINK} placeholder.
    group_block = ("👑 नवीन Indian Masala Group Join करा 👇\n" + links.main_group + "\n\n") if links.main_group else ""
    channel_block = ("📢 Indian Masala Main Channel Join करा 👇\n" + links.main_channel + "\n\n") if links.main_channel else ""
    message = message.replace("{MAIN_GROUP_BLOCK}", group_block)
    message = message.replace("{MAIN_CHANNEL_BLOCK}", channel_block)
    message = message.replace("{DEMO_LINK}", links.demo)
    message = message.replace("{BACKUP_LINK}", links.backup)
    if not links.main_channel:
        message = "\n".join(line for line in message.split("\n") if "{MAIN_CHANNEL_LINK}" not in line)
    else:
        message = message.replace("{MAIN_CHANNEL_LINK}", links.main_channel)
    if not links.main_group:
        # Remove the entire line containing an optional group placeholder,
        # rather than leaving an empty 'Indian Masala Group:' field behind.
        message = "\n".join(line for line in message.split("\n") if "{MAIN_GROUP_LINK}" not in line)
    else:
        message = message.replace("{MAIN_GROUP_LINK}", links.main_group)
    message = message.strip()
    if ensure_links:
        if links.demo not in message:
            message += "\n\n🎁 Demo Bot: " + links.demo
        if links.backup not in message:
            message += "\n\n🔔 Backup Channel: " + links.backup
        if links.main_channel and links.main_channel not in message:
            message += "\n\n📢 Indian Masala Main Channel: " + links.main_channel
        if links.main_group and links.main_group not in message:
            message += "\n\n👑 Indian Masala Main Group: " + links.main_group
    return message


def render_welcome_message(custom_template, links):
    return render_link_template(custom_template or DEFAULT_WELCOME_TEMPLATE, links, ensure_links=True)
