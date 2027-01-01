"""Standalone, admin-authorized Sub Group video posting and latest-link module.

Extracted from the 26 Nov 2026 Membership V2 baseline. The loader installs
wrappers at the original definition point. Its dedicated handlers run before
broad admin callbacks. No database, payment, subscription, or DM writes.
"""
import os
import time
import html
import logging

VERSION = "2026.11.26-video-isolation-1"
ROUTE_GROUP = -26
ACTIONS = frozenset({
    'ab_subgroup_center', 'ab_subgroup_post', 'ab_subgroup_send',
    'ab_subgroup_promote', 'ab_subgroup_promote_send', 'ab_subgroup_latest_status',
})


def install(_host):
    """Bind the existing bot UI and routing without replacing other features."""
    if _host.get('_VIDEO_POSTING_MODULE_VERSION') == VERSION:
        return
    if _host.get('_VIDEO_POSTING_MODULE_VERSION'):
        raise RuntimeError('Another video posting module version is already installed')
    admin_panel_keyboard = _host['admin_panel_keyboard']
    admin_broadcast_keyboard = _host['admin_broadcast_keyboard']
    _ab_clear_states = _host['_ab_clear_states']
    admin_validity_input_guard = _host['admin_validity_input_guard']
    admin_button_media_guard = _host['admin_button_media_guard']
    admin_button_callback = _host['admin_button_callback']

    async def _video_noop(update, context):
        return None

    # Existing posting, preview, confirmation and link logic, kept together.
    try:
        SUB_GROUP_ID = int((os.getenv('SUB_GROUP_ID', '') or '').strip() or '0')
    except ValueError:
        SUB_GROUP_ID = 0
    SUB_GROUP_INVITE_LINK = (os.getenv('SUB_GROUP_INVITE_LINK', '') or '').strip()

    def _sg_valid_link(value):
        value = (value or '').strip()
        return value if (value.startswith('https://t.me/') or value.startswith('https://telegram.me/')) and (not any((c.isspace() for c in value))) else ''

    def _sg_main_join_link():
        return _sg_valid_link(os.getenv('INDIAN_MASALA_MAIN_GROUP_LINK', '') or os.getenv('MAIN_CHANNEL_INVITE_LINK', ''))

    def _sg_post_keyboard():
        """Same PUBLIC buttons as Admin -> Broadcast -> Post to Main Channel.

        Reuse the final Main Channel keyboard so future plan visibility, prices,
        QR deep links and Website/Demo buttons stay in sync automatically. Never
        reuse _main_channel_broadcast_keyboard: it may contain per-user links.
        The existing Main Channel join URL is a separate optional last row.
        """
        main_markup = _host['_main_channel_channel_keyboard']()
        rows = [list(row) for row in main_markup.inline_keyboard]
        main_link = _sg_main_join_link()
        if main_link and (not any((getattr(b, 'url', None) == main_link for row in rows for b in row))):
            rows.append([_host['InlineKeyboardButton']('🇮🇳 Join Indian Masala', url=main_link)])
        return _host['InlineKeyboardMarkup'](rows)

    def _sg_admin_controls():
        return _host['InlineKeyboardMarkup']([[_host['InlineKeyboardButton']('📝 Post to Sub Group', callback_data='ab_subgroup_post')], [_host['InlineKeyboardButton']('🔗 Share Sub Group Link → Main', callback_data='ab_subgroup_promote')], [_host['InlineKeyboardButton']('⬅️ Broadcast Center', callback_data='admnav_broadcast'), _host['InlineKeyboardButton']('🏠 Admin Home', callback_data='ab_home')]])
    _SG_BASE_ADMIN_PANEL_KEYBOARD = admin_panel_keyboard

    def admin_panel_keyboard():
        base = _SG_BASE_ADMIN_PANEL_KEYBOARD()
        rows = [list(r) for r in base.inline_keyboard]
        if not any((getattr(b, 'callback_data', None) == 'ab_subgroup_center' for r in rows for b in r)):
            rows.insert(2, [_host['InlineKeyboardButton']('📝 Sub Group Posts', callback_data='ab_subgroup_center')])
        return _host['InlineKeyboardMarkup'](rows)
    _SG_BASE_BROADCAST_KEYBOARD = admin_broadcast_keyboard

    def admin_broadcast_keyboard():
        base = _SG_BASE_BROADCAST_KEYBOARD()
        rows = [list(r) for r in base.inline_keyboard]
        if not any((getattr(b, 'callback_data', None) == 'ab_subgroup_center' for r in rows for b in r)):
            rows.insert(1, [_host['InlineKeyboardButton']('📝 Sub Group Posts', callback_data='ab_subgroup_center')])
        return _host['InlineKeyboardMarkup'](rows)
    _SG_BASE_CLEAR_STATES = _ab_clear_states

    def _ab_clear_states(context):
        _SG_BASE_CLEAR_STATES(context)
        context.user_data.pop('sg_post_pending', None)
        context.user_data.pop('sg_promo_pending', None)

    async def _sg_stage_post(update, context):
        msg = update.effective_message
        if not msg:
            return False
        if not _host['_mc_admin_post_supported'](msg):
            await msg.reply_text('❌ Text / Photo / Video / Document पाठवा.', reply_markup=_host['_ab_cancel_markup']())
            return True
        if not SUB_GROUP_ID:
            context.user_data.pop('ab_input', None)
            await msg.reply_text('❌ Railway Variables मध्ये SUB_GROUP_ID सेट नाही.', reply_markup=_sg_admin_controls())
            return True
        if SUB_GROUP_ID == _host['MAIN_CHANNEL_ID']:
            context.user_data.pop('ab_input', None)
            await msg.reply_text('❌ Sub Group आणि Main Channel IDs वेगळे असावेत.', reply_markup=_sg_admin_controls())
            return True
        context.user_data.pop('ab_input', None)
        context.user_data['sg_post_pending'] = {'chat_id': int(msg.chat_id), 'message_id': int(msg.message_id), 'created_at': int(time.time())}
        kind = 'Photo' if msg.photo else 'Video' if msg.video else 'Document' if msg.document else 'Text'
        sample = str(msg.text or msg.caption or '')[:350]
        preview = f"👁 <b>SUB GROUP POST — PREVIEW</b>\n\n📂 Destination: <code>{SUB_GROUP_ID}</code>\n📝 Type: <b>{kind}</b>\n📄 Preview: {html.escape(sample or '(media without caption)')}\n\n🎛 <b>All Main Channel public offer / payment / demo buttons: ON</b>\n🇮🇳 Extra Join Indian Masala button: <b>{('ON' if _sg_main_join_link() else 'OFF (set current channel link)')}</b>\n🚫 Private DM / Auto Broadcast: OFF\n\nConfirm केल्यावर पोस्ट फक्त Sub Group मध्ये जाईल."
        await msg.reply_text(preview, parse_mode='HTML', reply_markup=_host['InlineKeyboardMarkup']([[_host['InlineKeyboardButton']('✅ POST TO SUB GROUP', callback_data='ab_subgroup_send')], [_host['InlineKeyboardButton']('❌ Cancel', callback_data='ab_cancel')]]))
        return True
    _SG_BASE_ADMIN_INPUT_GUARD = admin_validity_input_guard

    async def admin_validity_input_guard(update, context):
        if update.effective_user and _host['is_admin'](update) and (str((context.user_data.get('ab_input') or {}).get('action') or '') == 'subgroup_post'):
            msg = update.effective_message
            if msg and msg.reply_to_message:
                try:
                    if _host['get_mapped_user'](msg.reply_to_message.message_id):
                        return await _SG_BASE_ADMIN_INPUT_GUARD(update, context)
                except Exception:
                    logging.exception('Sub Group: could not verify mapped support reply')
            if await _sg_stage_post(update, context):
                raise _host['ApplicationHandlerStop']
        return await _SG_BASE_ADMIN_INPUT_GUARD(update, context)
    _SG_BASE_MEDIA_GUARD = admin_button_media_guard

    async def admin_button_media_guard(update, context):
        if update.effective_user and _host['is_admin'](update) and (str((context.user_data.get('ab_input') or {}).get('action') or '') == 'subgroup_post'):
            if await _sg_stage_post(update, context):
                raise _host['ApplicationHandlerStop']
        return await _SG_BASE_MEDIA_GUARD(update, context)

    async def _sg_resolve_sub_group_invite(bot):
        link = _sg_valid_link(SUB_GROUP_INVITE_LINK)
        if link:
            return link
        group = await bot.get_chat(chat_id=int(SUB_GROUP_ID))
        link = _sg_valid_link(getattr(group, 'invite_link', '') or '')
        if link:
            return link
        invite = await bot.create_chat_invite_link(chat_id=int(SUB_GROUP_ID), name='Indian Masala Sub Group')
        link = _sg_valid_link(getattr(invite, 'invite_link', '') or '')
        if not link:
            raise ValueError('No valid Sub Group invite link returned by Telegram')
        return link
    _SG_BASE_ADMIN_CALLBACK = admin_button_callback

    async def admin_button_callback(update, context):
        q = getattr(update, 'callback_query', None)
        if not q or not update.effective_user or (not _host['is_admin'](update)):
            return await _SG_BASE_ADMIN_CALLBACK(update, context)
        action = str(q.data or '')
        if not action.startswith('ab_subgroup_'):
            return await _SG_BASE_ADMIN_CALLBACK(update, context)
        await q.answer()
        if action == 'ab_subgroup_center':
            await _host['_ab_edit'](q, f"📝 <b>INDIAN MASALA — SUB GROUP POSTS</b>\n\n📂 Sub Group: <code>{SUB_GROUP_ID or 'NOT CONFIGURED'}</code>\n📢 Main Channel: <code>{_host['MAIN_CHANNEL_ID'] or 'NOT CONFIGURED'}</code>\n✅ Manual Text / Photo / Video / Document posts\n🎛 Sub Group posts → SAME Main Channel public buttons (+ Join link if set)\n🔗 Sub Group Invite → Main Channel (manual + confirm)\n🚫 No automatic user DMs or paid-plan changes", _sg_admin_controls())
            return
        if action == 'ab_subgroup_post':
            if not SUB_GROUP_ID or SUB_GROUP_ID == _host['MAIN_CHANNEL_ID']:
                await _host['_ab_edit'](q, '❌ वेगळा SUB_GROUP_ID Railway ENV मध्ये सेट करा.', _sg_admin_controls())
                return
            context.user_data.pop('sg_post_pending', None)
            await _host['_ab_prompt'](q, context, 'subgroup_post', f'📝 <b>POST TO SUB GROUP</b>\n\n📂 Destination: <code>{SUB_GROUP_ID}</code>\n\nआता Text / Photo / Video / Document या Bot Private Chat मध्ये पाठवा.\nPreview + Confirm नंतरच Sub Group मध्ये पोस्ट जाईल.\nMain Channel Broadcast सारखी सर्व public buttons जोडली जातील.\n🚫 Auto Broadcast नाही.')
            return
        if action == 'ab_subgroup_send':
            pending = context.user_data.pop('sg_post_pending', None) or {}
            if not pending or int(time.time()) - int(pending.get('created_at') or 0) > 900:
                await _host['_ab_edit'](q, '❌ Preview expired. पुन्हा Sub Group Post निवडा.', _sg_admin_controls())
                return
            if not SUB_GROUP_ID or SUB_GROUP_ID == _host['MAIN_CHANNEL_ID']:
                await _host['_ab_edit'](q, '❌ Sub Group ID चुकीचा आहे.', _sg_admin_controls())
                return
            try:
                result = await context.bot.copy_message(chat_id=int(SUB_GROUP_ID), from_chat_id=int(pending['chat_id']), message_id=int(pending['message_id']), reply_markup=_sg_post_keyboard())
            except _host['TelegramError'] as exc:
                logging.exception('Sub Group manual post failed')
                await _host['_ab_edit'](q, f'❌ <b>SUB GROUP POST FAILED</b>\n\n<code>{html.escape(str(exc)[:350])}</code>\nBot Sub Group मध्ये Admin/Send Messages permission तपासा.', _sg_admin_controls())
                return
            if pending.get('sg_is_video'):
                try:
                    await _sg_latest_update_for_video_id(context, int(result.message_id))
                except Exception:
                    logging.exception('Latest Video update failed after Admin Sub Group copy')
            await _host['_ab_edit'](q, f'✅ <b>SUB GROUP POSTED</b>\n\nGroup: <code>{SUB_GROUP_ID}</code>\nPost ID: <code>{int(result.message_id)}</code>\n🎛 All Main Channel public buttons: ON\n🇮🇳 Extra Join button: ' + ('ON' if _sg_main_join_link() else 'OFF') + '\n🚫 Private DM Broadcast: OFF', _sg_admin_controls())
            return
        if action == 'ab_subgroup_promote':
            if not SUB_GROUP_ID or not _host['MAIN_CHANNEL_ID'] or SUB_GROUP_ID == _host['MAIN_CHANNEL_ID']:
                await _host['_ab_edit'](q, '❌ MAIN_CHANNEL_ID आणि वेगळा SUB_GROUP_ID दोन्ही सेट करा.', _sg_admin_controls())
                return
            try:
                link = await _sg_resolve_sub_group_invite(context.bot)
            except (_host['TelegramError'], ValueError) as exc:
                logging.warning('Could not obtain Sub Group invite: %s', type(exc).__name__)
                await _host['_ab_edit'](q, f'❌ <b>Sub Group Invite Link मिळाली नाही</b>\n\n<code>{html.escape(str(exc)[:250])}</code>\n\nTelegram वर Sub Group Invite Link तयार करून Railway ENV मध्ये <code>SUB_GROUP_INVITE_LINK</code> म्हणून टाका; किंवा Bot ला Sub Group मध्ये Invite Users permission द्या.', _sg_admin_controls())
                return
            context.user_data['sg_promo_pending'] = {'link': link, 'created_at': int(time.time())}
            await _host['_ab_edit'](q, f"👁 <b>SUB GROUP LINK — MAIN CHANNEL PREVIEW</b>\n\n📢 Main Channel: <code>{_host['MAIN_CHANNEL_ID']}</code>\n📂 Sub Group: <code>{SUB_GROUP_ID}</code>\n🔗 <code>{html.escape(link)}</code>\n\nMain Channel मध्ये स्वतंत्र Join Sub Group पोस्ट जाईल.\n🚫 Customer DM / Auto Broadcast नाही.", _host['InlineKeyboardMarkup']([[_host['InlineKeyboardButton']('✅ POST SUB GROUP LINK', callback_data='ab_subgroup_promote_send')], [_host['InlineKeyboardButton']('❌ Cancel', callback_data='ab_cancel')]]))
            return
        if action == 'ab_subgroup_promote_send':
            pending = context.user_data.pop('sg_promo_pending', None) or {}
            if not pending or int(time.time()) - int(pending.get('created_at') or 0) > 900 or (not _sg_valid_link(pending.get('link'))):
                await _host['_ab_edit'](q, '❌ Invite preview expired. पुन्हा Link Share निवडा.', _sg_admin_controls())
                return
            if not _host['MAIN_CHANNEL_ID'] or _host['MAIN_CHANNEL_ID'] == SUB_GROUP_ID:
                await _host['_ab_edit'](q, '❌ Main Channel ID चुकीचा आहे.', _sg_admin_controls())
                return
            markup = _host['InlineKeyboardMarkup']([[_host['InlineKeyboardButton']('📝 JOIN SUB GROUP', url=pending['link'])]])
            try:
                result = await context.bot.send_message(chat_id=int(_host['MAIN_CHANNEL_ID']), text='📝 <b>INDIAN MASALA — SUB GROUP</b>\n\nनवीन पोस्ट्स पाहण्यासाठी आमच्या Sub Group ला Join करा.', parse_mode='HTML', reply_markup=markup, disable_web_page_preview=True)
            except _host['TelegramError'] as exc:
                logging.exception('Sub Group invite main channel post failed')
                await _host['_ab_edit'](q, f'❌ <b>MAIN CHANNEL LINK POST FAILED</b>\n\n<code>{html.escape(str(exc)[:350])}</code>\nBot ला Main Channel मध्ये Admin + Post Messages permission द्या.', _sg_admin_controls())
                return
            await _host['_ab_edit'](q, f"✅ <b>SUB GROUP LINK MAIN CHANNEL ला POSTED</b>\n\nMain Channel: <code>{_host['MAIN_CHANNEL_ID']}</code>\nPost ID: <code>{int(result.message_id)}</code>\n🚫 Private DM Broadcast: OFF", _sg_admin_controls())
            return
        return await _SG_BASE_ADMIN_CALLBACK(update, context)
    _SG_LATEST_MARKER = 'INDIAN MASALA — LATEST VIDEO'
    try:
        _SG_LATEST_ENV_POST_ID = int((os.getenv('SUB_GROUP_LATEST_LINK_POST_ID', '') or '').strip() or '0')
    except ValueError:
        _SG_LATEST_ENV_POST_ID = 0

    def _sg_latest_deep_link(chat_id, message_id):
        chat = str(int(chat_id))
        msg_id = int(message_id)
        if not chat.startswith('-100') or msg_id <= 0:
            return ''
        return f'https://t.me/c/{chat[4:]}/{msg_id}'

    def _sg_latest_link_keyboard(video_link='', invite_link=''):
        video_link = _sg_valid_link(video_link)
        invite_link = _sg_valid_link(invite_link)
        rows = []
        if video_link:
            rows.append([_host['InlineKeyboardButton']('🎬 नवीन व्हिडिओ थेट पाहा', url=video_link)])
        if invite_link:
            rows.append([_host['InlineKeyboardButton']('📂 Sub Group Join करा', url=invite_link)])
        return _host['InlineKeyboardMarkup'](rows) if rows else None

    def _sg_latest_marker_on_message(msg):
        content = str(getattr(msg, 'text', None) or getattr(msg, 'caption', None) or '')
        return _SG_LATEST_MARKER in content

    async def _sg_latest_target_id(context):
        if _SG_LATEST_ENV_POST_ID > 0:
            return _SG_LATEST_ENV_POST_ID
        in_memory = int(context.bot_data.get('sg_latest_main_post_id', 0) or 0)
        if in_memory > 0:
            return in_memory
        try:
            channel = await context.bot.get_chat(chat_id=int(_host['MAIN_CHANNEL_ID']))
            pinned = getattr(channel, 'pinned_message', None)
            if pinned and _sg_latest_marker_on_message(pinned):
                pinned_id = int(pinned.message_id)
                context.bot_data['sg_latest_main_post_id'] = pinned_id
                return pinned_id
        except _host['TelegramError']:
            logging.warning('Latest Video: unable to inspect Main Channel pinned post')
        return 0

    async def _sg_latest_invite(context):
        link = _sg_valid_link(SUB_GROUP_INVITE_LINK)
        if link:
            return link
        link = _sg_valid_link(context.bot_data.get('sg_latest_invite_link', ''))
        if link:
            return link
        try:
            group = await context.bot.get_chat(chat_id=int(SUB_GROUP_ID))
            link = _sg_valid_link(getattr(group, 'invite_link', '') or '')
            if link:
                context.bot_data['sg_latest_invite_link'] = link
        except _host['TelegramError']:
            logging.warning('Latest Video: group invite lookup unavailable')
        return link

    async def _sg_latest_update_on_video(update, context):
        if not SUB_GROUP_ID or not _host['MAIN_CHANNEL_ID'] or SUB_GROUP_ID == _host['MAIN_CHANNEL_ID']:
            return
        if getattr(update, 'message', None) is None and getattr(update, 'channel_post', None) is None:
            return
        chat = getattr(update, 'effective_chat', None)
        msg = getattr(update, 'effective_message', None)
        if not chat or not msg or int(getattr(chat, 'id', 0) or 0) != int(SUB_GROUP_ID):
            return
        document = getattr(msg, 'document', None)
        video_document = bool(document and str(getattr(document, 'mime_type', '') or '').startswith('video/'))
        if not (getattr(msg, 'video', None) or video_document):
            return
        deep_link = _sg_latest_deep_link(SUB_GROUP_ID, getattr(msg, 'message_id', 0))
        if not deep_link:
            return
        await _sg_latest_update_for_video_id(context, int(msg.message_id))

    async def _sg_latest_update_for_video_id(context, message_id):
        deep_link = _sg_latest_deep_link(SUB_GROUP_ID, message_id)
        if not deep_link or deep_link == context.bot_data.get('sg_latest_video_url'):
            return
        target = await _sg_latest_target_id(context)
        if target <= 0:
            logging.warning('Latest Video: no Main link post ID; create once from /panel or configure SUB_GROUP_LATEST_LINK_POST_ID')
            return
        invite = await _sg_latest_invite(context)
        try:
            await context.bot.edit_message_reply_markup(chat_id=int(_host['MAIN_CHANNEL_ID']), message_id=int(target), reply_markup=_sg_latest_link_keyboard(deep_link, invite))
        except _host['TelegramError']:
            logging.exception('Latest Video: unable to edit existing Main link post=%s', target)
            return
        context.bot_data['sg_latest_video_url'] = deep_link
        context.bot_data['sg_latest_video_message_id'] = int(message_id)
        logging.info('Latest Video Main button updated to Sub Group video msg=%s', int(message_id))
    _SG_LATEST_BASE_STAGE_POST = _sg_stage_post

    async def _sg_stage_post(update, context):
        staged = await _SG_LATEST_BASE_STAGE_POST(update, context)
        pending = context.user_data.get('sg_post_pending')
        msg = getattr(update, 'effective_message', None)
        if staged and pending and msg:
            document = getattr(msg, 'document', None)
            pending['sg_is_video'] = bool(getattr(msg, 'video', None) or (document and str(getattr(document, 'mime_type', '') or '').startswith('video/')))
        return staged
    _SG_LATEST_BASE_CONTENT_TRACKER = _video_noop

    async def daily_content_tracker(update, context):
        try:
            await _sg_latest_update_on_video(update, context)
        except Exception:
            logging.exception('Latest Video link update failed safely')
        return await _SG_LATEST_BASE_CONTENT_TRACKER(update, context)
    _SG_LATEST_BASE_CONTROLS = _sg_admin_controls

    def _sg_admin_controls():
        markup = _SG_LATEST_BASE_CONTROLS()
        rows = [list(r) for r in markup.inline_keyboard]
        for r in rows:
            for n, b in enumerate(r):
                if getattr(b, 'callback_data', None) == 'ab_subgroup_promote':
                    r[n] = _host['InlineKeyboardButton']('🎬 Latest Video Link (एकदाच)', callback_data='ab_subgroup_promote')
        rows.insert(1, [_host['InlineKeyboardButton']('🔎 Latest Link Status', callback_data='ab_subgroup_latest_status')])
        return _host['InlineKeyboardMarkup'](rows)
    _SG_LATEST_BASE_ADMIN_CALLBACK = admin_button_callback

    async def admin_button_callback(update, context):
        q = getattr(update, 'callback_query', None)
        if not q or not getattr(update, 'effective_user', None) or (not _host['is_admin'](update)):
            return await _SG_LATEST_BASE_ADMIN_CALLBACK(update, context)
        action = str(q.data or '')
        if action not in {'ab_subgroup_center', 'ab_subgroup_promote', 'ab_subgroup_promote_send', 'ab_subgroup_latest_status'}:
            return await _SG_LATEST_BASE_ADMIN_CALLBACK(update, context)
        await q.answer()
        if action == 'ab_subgroup_center':
            await _host['_ab_edit'](q, f"🎬 <b>SUB GROUP — LATEST VIDEO LINK</b>\n\n📂 Sub Group: <code>{SUB_GROUP_ID or 'NOT CONFIGURED'}</code>\n📢 Main Channel: <code>{_host['MAIN_CHANNEL_ID'] or 'NOT CONFIGURED'}</code>\n\n✅ Sub Group मध्ये Text / Photo / Video पोस्ट करा\n🎛 Admin Post ला Main Channel सारखी सर्व public बटणे जोडली जातील\n🎬 Direct video upload: बटणांसह स्वतंत्र quiet reply (toggle available)\n🔗 Main Channel च्या फक्त एकाच Latest Video बटणाची Link Update होईल\n🚫 Main Channel ला प्रत्येक व्हिडिओची नवीन पोस्ट/DM नाही\n👥 Private Sub Group व्हिडिओ पाहण्यासाठी Group Member असणे आवश्यक आहे.", _sg_admin_controls())
            return
        if action == 'ab_subgroup_latest_status':
            post_id = await _sg_latest_target_id(context) if _host['MAIN_CHANNEL_ID'] else 0
            last = int(context.bot_data.get('sg_latest_video_message_id') or 0)
            await _host['_ab_edit'](q, f"🔎 <b>LATEST VIDEO LINK STATUS</b>\n\n📢 Main Channel: <code>{_host['MAIN_CHANNEL_ID'] or 'NONE'}</code>\n📂 Sub Group: <code>{SUB_GROUP_ID or 'NONE'}</code>\n🔗 Existing Link Post ID: <code>{post_id or 'NOT SET'}</code>\n🎬 This Bot Runtime Last Video ID: <code>{last or 'NOT YET DETECTED'}</code>\n\nRailway variable: <code>SUB_GROUP_LATEST_LINK_POST_ID</code>\nNew video → same button updates; no new post.", _sg_admin_controls())
            return
        if action == 'ab_subgroup_promote':
            if not _host['MAIN_CHANNEL_ID'] or not SUB_GROUP_ID or _host['MAIN_CHANNEL_ID'] == SUB_GROUP_ID:
                await _host['_ab_edit'](q, '❌ Main Channel व वेगळा Sub Group ID आवश्यक आहे.', _sg_admin_controls())
                return
            already = await _sg_latest_target_id(context)
            if already:
                await _host['_ab_edit'](q, f'✅ <b>LATEST VIDEO LINK आधीच आहे.</b>\n\nMain Post ID: <code>{already}</code>\nनवीन पोस्ट तयार होणार नाही. पुढच्या व्हिडिओने बटण अपडेट होईल.\nRailway मध्ये हे ठेवा: <code>SUB_GROUP_LATEST_LINK_POST_ID=' + str(already) + '</code>', _sg_admin_controls())
                return
            try:
                link = await _sg_resolve_sub_group_invite(context.bot)
            except (_host['TelegramError'], ValueError) as exc:
                await _host['_ab_edit'](q, f'❌ Sub Group Link मिळाली नाही. Railway मध्ये <code>SUB_GROUP_INVITE_LINK</code> द्या.\n<code>{html.escape(str(exc)[:220])}</code>', _sg_admin_controls())
                return
            context.user_data['sg_promo_pending'] = {'link': link, 'created_at': int(time.time())}
            await _host['_ab_edit'](q, f"👁 <b>ONE-TIME LINK POST — PREVIEW</b>\n\n📢 Main: <code>{_host['MAIN_CHANNEL_ID']}</code>\n📂 Sub: <code>{SUB_GROUP_ID}</code>\n🔗 Initial Join URL: <code>{html.escape(link)}</code>\n\nConfirm वर Main Channel मध्ये <b>फक्त एकदा</b> Link Post तयार होईल.\nSub Group मध्ये NEW VIDEO आल्यावर त्याच Post चे बटण बदलेल.\nप्रत्येक व्हिडिओसाठी Main मध्ये नवीन Post/DM जाणार नाही.", _host['InlineKeyboardMarkup']([[_host['InlineKeyboardButton']('✅ CREATE ONE LINK POST', callback_data='ab_subgroup_promote_send')], [_host['InlineKeyboardButton']('❌ Cancel', callback_data='ab_cancel')]]))
            return
        if action == 'ab_subgroup_promote_send':
            pending = context.user_data.pop('sg_promo_pending', None) or {}
            if not pending or int(time.time()) - int(pending.get('created_at') or 0) > 900 or (not _sg_valid_link(pending.get('link'))):
                await _host['_ab_edit'](q, '❌ Preview संपला. पुन्हा Create One Link Post निवडा.', _sg_admin_controls())
                return
            already = await _sg_latest_target_id(context)
            if already:
                await _host['_ab_edit'](q, f'✅ Already created; Post ID <code>{already}</code>. Duplicate post नाही.', _sg_admin_controls())
                return
            markup = _sg_latest_link_keyboard(invite_link=pending['link'])
            try:
                result = await context.bot.send_message(chat_id=int(_host['MAIN_CHANNEL_ID']), text='🎬 <b>' + _SG_LATEST_MARKER + '</b>\n\nनवीन व्हिडिओ पाहण्यासाठी खालील बटण वापरा.\nSub Group मध्ये नवीन व्हिडिओ आला की याच बटणाची लिंक अपडेट होईल.', parse_mode='HTML', reply_markup=markup, disable_web_page_preview=True, disable_notification=True)
            except _host['TelegramError'] as exc:
                logging.exception('Latest Video: one-time Main link post failed')
                await _host['_ab_edit'](q, f'❌ MAIN CHANNEL LINK POST FAILED\n<code>{html.escape(str(exc)[:300])}</code>', _sg_admin_controls())
                return
            post_id = int(result.message_id)
            context.bot_data['sg_latest_main_post_id'] = post_id
            context.bot_data['sg_latest_invite_link'] = pending['link']
            pinned = False
            try:
                await context.bot.pin_chat_message(chat_id=int(_host['MAIN_CHANNEL_ID']), message_id=post_id, disable_notification=True)
                pinned = True
            except _host['TelegramError']:
                logging.warning('Latest Video link post created but could not auto-pin; set post ID in Railway ENV')
            await _host['_ab_edit'](q, f"✅ <b>ONE-TIME LATEST VIDEO LINK CREATED</b>\n\nMain Channel Post ID: <code>{post_id}</code>\nPinned: {('YES' if pinned else 'NO — manually pin if desired')}\n\n<b>Redeploy नंतरही चालण्यासाठी Railway ENV मध्ये ठेवा:</b>\n<code>SUB_GROUP_LATEST_LINK_POST_ID={post_id}</code>\n\nनवीन Video → फक्त याच पोस्टचे Button edit; Main ला नवीन पोस्ट नाही.", _sg_admin_controls())
            return
    SUB_GROUP_DIRECT_VIDEO_BUTTON_REPLY = os.getenv('SUB_GROUP_DIRECT_VIDEO_BUTTON_REPLY', '1').strip().lower() in {'1', 'true', 'yes', 'on'}
    _SG_PARITY_BASE_CONTENT_TRACKER = daily_content_tracker

    async def daily_content_tracker(update, context):
        if SUB_GROUP_DIRECT_VIDEO_BUTTON_REPLY and SUB_GROUP_ID:
            msg = getattr(update, 'message', None) or getattr(update, 'channel_post', None)
            chat = getattr(update, 'effective_chat', None)
            if msg and chat and (int(getattr(chat, 'id', 0) or 0) == int(SUB_GROUP_ID)):
                doc = getattr(msg, 'document', None)
                video = bool(getattr(msg, 'video', None) or (doc and str(getattr(doc, 'mime_type', '') or '').startswith('video/')))
                sender = getattr(msg, 'from_user', None)
                if video and (not getattr(sender, 'is_bot', False)):
                    seen = context.bot_data.setdefault('_sg_buttons_replied_to', {})
                    mid = int(getattr(msg, 'message_id', 0) or 0)
                    if mid > 0 and mid not in seen:
                        try:
                            await context.bot.send_message(chat_id=int(SUB_GROUP_ID), text='🎁 Indian Masala — सर्व Plans, Demo आणि Payment बटणे 👇', reply_to_message_id=mid, reply_markup=_sg_post_keyboard(), disable_notification=True, disable_web_page_preview=True)
                            seen[mid] = int(time.time())
                            if len(seen) > 200:
                                for key in list(seen)[:50]:
                                    seen.pop(key, None)
                        except _host['TelegramError'] as exc:
                            logging.warning('Sub Group direct-video buttons reply failed: %s', str(exc)[:220])
                        except Exception:
                            logging.exception('Sub Group direct-video buttons unexpected failure')
        return await _SG_PARITY_BASE_CONTENT_TRACKER(update, context)

    def _private_admin(update):
        chat = getattr(update, 'effective_chat', None)
        return bool(chat and getattr(chat, 'type', None) == 'private'
                    and getattr(update, 'effective_user', None)
                    and _host['is_admin'](update))

    async def _dedicated_callback(update, context):
        q = update.callback_query
        if not _private_admin(update):
            await q.answer('Admin private chat only', show_alert=True)
            raise _host['ApplicationHandlerStop']
        try:
            await admin_button_callback(update, context)
        except Exception as exc:
            logging.exception('Video Posting callback failed')
            try:
                await update.effective_message.reply_text(
                    'Video Posting failed: '+type(exc).__name__+'. See Railway logs.')
            except Exception:
                logging.warning('Video Posting: unable to report callback error')
        raise _host['ApplicationHandlerStop']

    async def _dedicated_input(update, context):
        if not _private_admin(update):
            return
        if (context.user_data.get('ab_input') or {}).get('action') != 'subgroup_post':
            return
        msg = update.effective_message
        if not msg:
            return
        if getattr(msg, 'reply_to_message', None):
            try:
                if _host['get_mapped_user'](msg.reply_to_message.message_id):
                    # Do not use a private customer-support reply as a post.
                    return
            except Exception:
                logging.exception('Video Posting: could not verify support reply; skipped')
                return
        try:
            if not await _sg_stage_post(update, context):
                return
        except Exception as exc:
            logging.exception('Video Posting preview failed')
            try:
                await msg.reply_text('Video Posting preview failed: '+type(exc).__name__)
            except Exception:
                pass
        raise _host['ApplicationHandlerStop']

    async def _dedicated_video(update, context):
        # Only configured subgroup video updates. Leave analytics and other
        # handlers untouched; do not consume this non-private update.
        try:
            await daily_content_tracker(update, context)
        except Exception:
            logging.exception('Video Posting subgroup tracking failed')

    async def _status(update, context):
        if not _private_admin(update):
            raise _host['ApplicationHandlerStop']
        rows = [
            'VIDEO POSTING STATUS', 'Module: '+VERSION,
            'Main: '+str(_host['MAIN_CHANNEL_ID'] or 'NOT SET'),
            'Sub Group: '+str(SUB_GROUP_ID or 'NOT SET'),
            'Direct video buttons: '+('ON' if SUB_GROUP_DIRECT_VIDEO_BUTTON_REPLY else 'OFF'),
        ]
        if not SUB_GROUP_ID or not _host['MAIN_CHANNEL_ID'] or SUB_GROUP_ID == _host['MAIN_CHANNEL_ID']:
            rows.append('CONFIG ERROR: set distinct Main and Sub Group IDs')
        else:
            try:
                me = await context.bot.get_me()
                for label, cid in [('Main', _host['MAIN_CHANNEL_ID']), ('Sub Group', SUB_GROUP_ID)]:
                    try:
                        chat = await context.bot.get_chat(chat_id=int(cid))
                        member = await context.bot.get_chat_member(chat_id=int(cid), user_id=me.id)
                        state = str(getattr(member, 'status', '?'))
                        rows.append(label+' chat type: '+str(chat.type)+' | Bot: '+state)
                        if str(chat.type) == 'channel' and state == 'administrator':
                            rows.append(label+' Post Messages: '+str(bool(getattr(member,'can_post_messages',False))))
                            if label == 'Main':
                                rows.append('Main Edit Messages: '+str(bool(getattr(member,'can_edit_messages',False))))
                    except Exception as exc:
                        rows.append(label+' check failed: '+type(exc).__name__)
            except Exception as exc:
                rows.append('Bot check failed: '+type(exc).__name__)
            try:
                target = await _sg_latest_target_id(context)
                rows.append('Existing Main link post: '+str(target or 'NOT SET'))
            except Exception as exc:
                rows.append('Main link post check failed: '+type(exc).__name__)
        rows.append('Last successful Main link update video: '+str(context.bot_data.get('sg_latest_video_message_id') or 'NONE'))
        rows.append('No automatic customer DMs. No subscription changes.')
        await update.effective_message.reply_text('\n'.join(rows))
        raise _host['ApplicationHandlerStop']

    def _register(app):
        if getattr(app, 'bot_data', {}).get('_video_posting_routes_installed'):
            return
        F = _host['filters']
        app.add_handler(_host['CallbackQueryHandler'](_dedicated_callback,
            pattern=r'^ab_subgroup_(?:center|post|send|promote|promote_send|latest_status)$'), group=ROUTE_GROUP)
        app.add_handler(_host['CommandHandler']('videopoststatus', _status), group=ROUTE_GROUP)
        app.add_handler(_host['MessageHandler'](
            F.ChatType.PRIVATE & F.User(user_id=_host['ADMIN_CHAT_ID']) & ~F.COMMAND &
            (F.TEXT | F.PHOTO | F.VIDEO | F.Document.ALL), _dedicated_input), group=ROUTE_GROUP)
        if SUB_GROUP_ID and SUB_GROUP_ID != _host['MAIN_CHANNEL_ID']:
            app.add_handler(_host['MessageHandler'](
                F.Chat(chat_id=SUB_GROUP_ID) & (F.VIDEO | F.Document.ALL),
                _dedicated_video), group=ROUTE_GROUP)
        app.bot_data['_video_posting_routes_installed'] = True
        logging.info('Video Posting module %s routes installed (group=%s)', VERSION, ROUTE_GROUP)

    # Keep the original host's analytics handler. Only these posting-specific
    # wrappers and configuration values need to be exposed to other features.
    _host.update({
        'admin_panel_keyboard': admin_panel_keyboard,
        'admin_broadcast_keyboard': admin_broadcast_keyboard,
        '_ab_clear_states': _ab_clear_states,
        'SUB_GROUP_ID': SUB_GROUP_ID,
        'SUB_GROUP_INVITE_LINK': SUB_GROUP_INVITE_LINK,
        'SUB_GROUP_DIRECT_VIDEO_BUTTON_REPLY': SUB_GROUP_DIRECT_VIDEO_BUTTON_REPLY,
        '_sg_stage_post': _sg_stage_post,
        '_sg_post_keyboard': _sg_post_keyboard,
        '_sg_admin_controls': _sg_admin_controls,
        '_sg_latest_update_for_video_id': _sg_latest_update_for_video_id,
        '_sg_latest_target_id': _sg_latest_target_id,
        '_sg_latest_update_on_video': _sg_latest_update_on_video,
        'register_video_posting_handlers': _register,
        '_VIDEO_POSTING_MODULE_VERSION': VERSION,
    })
