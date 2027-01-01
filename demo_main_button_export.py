"""Export only live public URL buttons, never payment/customer data."""
from __future__ import annotations
import logging
import os
from telegram.ext import CommandHandler, ApplicationHandlerStop, filters
from demo_keyboard_sync import pack


def install_button_export(app, *, keyboard_factory, admin_id):
    if app.bot_data.get('demo_button_export_installed'):
        return
    async def export(update, context):
        msg = update.effective_message
        user = update.effective_user
        if not msg or not user or not update.effective_chat or update.effective_chat.type != 'private':
            return
        if str(user.id) != str(admin_id):
            await msg.reply_text('Main Bot owner only.')
            raise ApplicationHandlerStop
        try:
            if not callable(keyboard_factory):
                raise ValueError('Native public keyboard function not found')
            rows = [[{'text': b.text, 'url': b.url} for b in row]
                    for row in keyboard_factory().inline_keyboard]
            packet = pack(rows, os.getenv('DEMO_BRIDGE_SECRET', ''))
        except Exception as exc:
            logging.warning('Demo button export failed: %s', type(exc).__name__)
            await msg.reply_text('Button export failed. Check public URL buttons and DEMO_BRIDGE_SECRET.')
            raise ApplicationHandlerStop
        await msg.reply_text('Forward or copy the NEXT message to the New Demo Bot. Repeat only when plan buttons change.')
        await msg.reply_text(packet)
        raise ApplicationHandlerStop
    app.add_handler(CommandHandler('demobuttonsync', export, filters=filters.ChatType.PRIVATE), group=-12)
    app.bot_data['demo_button_export_installed'] = True
