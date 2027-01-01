"""One-time requested private group-update reply using a personal MTProto session.
No group-member lookup, username harvesting, fallback sender, or historical DM.
"""
import asyncio
from datetime import datetime, timezone


class PersonalNoticeSkipped(Exception):
    pass


class PersonalSender:
    def __init__(self, env, client_factory=None):
        self.api_id = env.get('TELEGRAM_API_ID', '').strip()
        self.api_hash = env.get('TELEGRAM_API_HASH', '').strip()
        self.session = (env.get('LEFT_MEMBER_PERSONAL_SESSION', '').strip()
                        or env.get('PERSONAL_SESSION', '').strip())
        self.expected_id = env.get('LEFT_MEMBER_PERSONAL_ACCOUNT_ID', '').strip()
        self.factory = client_factory
        self.paused = False

    @property
    def ready(self):
        return bool(self.api_id.isdigit() and int(self.api_id)>0 and self.api_hash
                    and self.session and (not self.expected_id or self.expected_id.isdigit()))

    def client(self):
        if self.factory:
            return self.factory()
        from telethon import TelegramClient
        from telethon.sessions import StringSession
        return TelegramClient(StringSession(self.session), int(self.api_id), self.api_hash,
                              receive_updates=False, request_retries=0, connection_retries=0,
                              flood_sleep_threshold=0, auto_reconnect=False, timeout=10)

    async def send_requested(self, uid, left_at, text, still_allowed):
        if not self.ready or self.paused:
            raise PersonalNoticeSkipped('PERSONAL_UNAVAILABLE')
        client = self.client()
        try:
            await asyncio.wait_for(client.connect(), 15)
            if not await asyncio.wait_for(client.is_user_authorized(), 10):
                raise PersonalNoticeSkipped('PERSONAL_NOT_AUTHORIZED')
            me = await asyncio.wait_for(client.get_me(), 10)
            if not me or getattr(me, 'bot', False) or int(me.id)==uid or (
                    self.expected_id and int(me.id)!=int(self.expected_id)):
                raise PersonalNoticeSkipped('PERSONAL_ID_MISMATCH')
            # A private dialog initiated by the recipient, not a group entity.
            dialog = None
            async def locate():
                async for d in client.iter_dialogs(limit=100):
                    if d.is_user and int(d.id)==uid and not getattr(d.entity,'bot',False):
                        return d
                return None
            dialog = await asyncio.wait_for(locate(), 20)
            if dialog is None:
                raise PersonalNoticeSkipped('NO_EXISTING_PRIVATE_DIALOG')
            # Look only in this specific private chat. No stored message content.
            async def permission():
                async for m in client.iter_messages(dialog.input_entity,limit=50):
                    if getattr(m,'out',True) or getattr(m,'sender_id',None)!=uid:
                        continue
                    command = (getattr(m,'raw_text','') or '').strip().upper()
                    if command in ('GROUP UPDATES ON','GROUP UPDATES OFF','STOP'):
                        return (command, getattr(m,'date',None))
                return ('',None)
            command,when = await asyncio.wait_for(permission(),15)
            if (command!='GROUP UPDATES ON' or not isinstance(when,datetime)
                    or when.tzinfo is None or when.astimezone(timezone.utc)>datetime.fromisoformat(left_at)):
                raise PersonalNoticeSkipped('NO_PERSONAL_CONSENT')
            if not await still_allowed():
                raise PersonalNoticeSkipped('BOT_CONSENT_REVOKED')
            # No retries/fallback if Telegram rejects or delivery is ambiguous.
            await asyncio.wait_for(client.send_message(dialog.input_entity,text,
                                                       parse_mode=None,link_preview=False),15)
        except Exception as exc:
            if type(exc).__name__ in ('FloodWaitError','PeerFloodError','FloodError','FloodWait'):
                self.paused = True
            raise
        finally:
            try:
                await asyncio.wait_for(client.disconnect(),5)
            except Exception:
                pass
