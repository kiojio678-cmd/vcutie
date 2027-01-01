"""Independent, admin-only manual preview publishing via the OLD Main Bot.

No native broadcast editor state, membership, payment, database or support
routing is modified. The old bot's live public keyboard is reused for every
post. The New Demo Bot v20+ verifies the existing signed video links.
"""
from __future__ import annotations
import asyncio
import logging
import os
import re
import secrets
import time
from urllib.parse import urlsplit

from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.error import BadRequest, Forbidden, RetryAfter, TelegramError
from telegram.ext import (ApplicationHandlerStop, CallbackQueryHandler,
                          CommandHandler, MessageHandler, filters)
from signed_video_links import make_payload
import post_button_studio as studio

LOG = logging.getLogger(__name__)
DRAFT = 'permanent_video_post_v26'  # Stable state key across upgrades.
INSTALLED = 'permanent_video_post_installed'
LINK = re.compile(r'^(?:https?://)?(?:t\.me|telegram\.me)/c/', re.I)
LIFETIME = 900


def config():
    primary = (os.getenv('SUB_GROUP_ID') or '').strip()
    legacy = (os.getenv('DEMO_GROUP_POST_CHAT_ID') or '').strip()
    if primary and legacy and int(primary) != int(legacy):
        raise ValueError('SUB_GROUP_ID and DEMO_GROUP_POST_CHAT_ID disagree')
    dest = int(primary or legacy or '0')
    storage = int(os.getenv('DEMO_STORAGE_GROUP_ID', '0') or '0')
    user = os.getenv('DEMO_ASSISTANT_USERNAME', 'Newdemovideobot').strip().lstrip('@')
    secret = os.getenv('DEMO_BRIDGE_SECRET', '').strip()
    if dest >= -1000000000000 or storage >= -1000000000000 or dest == storage:
        raise ValueError('Set separate valid SUB_GROUP_ID and DEMO_STORAGE_GROUP_ID')
    if not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{4,31}', user):
        raise ValueError('Invalid DEMO_ASSISTANT_USERNAME')
    if len(secret) < 32:
        raise ValueError('Shared DEMO_BRIDGE_SECRET must have at least 32 characters')
    return dest, storage, user, secret


def storage_message_id(text, storage):
    text = text.strip()
    if not LINK.match(text) or len(text) > 300 or any(c.isspace() for c in text):
        raise ValueError('Paste one private Storage Group video Copy Link')
    p = urlsplit(text if '://' in text else 'https://' + text)
    if p.scheme not in ('https', 'http') or p.hostname not in ('t.me', 'telegram.me') or p.username or p.password or p.port:
        raise ValueError('Invalid Telegram link')
    parts = p.path.strip('/').split('/')
    if len(parts) not in (3, 4) or parts[0] != 'c' or not all(re.fullmatch(r'[0-9]+', x) for x in parts[1:]):
        raise ValueError('Invalid Telegram video post link')
    if storage >= -1000000000000 or int(parts[1]) != -storage - 1000000000000:
        raise ValueError('This link is not from the configured Storage Group')
    mid = int(parts[-1])
    if not 0 < mid < 10**12:
        raise ValueError('Invalid video message ID')
    return mid


def post_keyboard(factory, mid):
    dest, storage, user, secret = config()
    original = factory()
    if not isinstance(original, InlineKeyboardMarkup) or not original.inline_keyboard:
        raise ValueError('Current Main Channel public keyboard is unavailable')
    # Public URL buttons are copied exactly. Do not publish a private callback
    # keyboard from a changed upstream factory.
    rows = []
    for row in original.inline_keyboard:
        kept = []
        for b in row:
            if (b.text or '').strip().casefold() == '🎬 watch full demo'.casefold():
                continue
            if not b.url:
                raise ValueError('Main Channel public keyboard contains a non-URL button')
            kept.append(b)
        if kept:
            rows.append(kept)
    if not rows:
        raise ValueError('Main Channel public buttons missing')
    payload = make_payload(f'g{mid}', mid, storage, secret)
    rows.insert(0, [InlineKeyboardButton('🎬 WATCH FULL DEMO', url=f'https://t.me/{user}?start={payload}')])
    return InlineKeyboardMarkup(rows)


def install_permanent_video_post(app, *, keyboard_factory, main_admin_checker):
    """Same entrypoint, same signed links, independent admin-only post editor."""
    if app.bot_data.get(INSTALLED): return
    if not callable(keyboard_factory) or not callable(main_admin_checker):
        raise TypeError('Video Posting requires current public keyboard and admin checker')
    locks={}
    def allowed(update):
        return bool(update.effective_chat and update.effective_chat.type=='private'
                    and update.effective_user and main_admin_checker(update))
    def settings():
        mr,storage,_,_=config()
        return studio.target_config(mr,storage)
    def fresh_catalogue(mid):
        return studio.catalogue(post_keyboard(keyboard_factory,mid))
    def cb(label,action,token,style='default'):
        return studio.button(label,callback_data=f'pvp26:{action}:{token}',style=style)
    def current(draft): return draft['posts'][draft['lang']]
    def label(lang): return 'Marathi' if lang=='mr' else 'Hindi'
    def preview_kb(draft,token):
        p=current(draft)
        kb=studio.render(draft['cat'],p['selected'],p['labels'],p['styles'],draft['lang'])
        rows=[list(row) for row in kb.inline_keyboard]
        next_lang=any(k not in draft['approved'] and k!=draft['lang'] for k in draft['targets'])
        action='Approve & next group' if next_lang else ('Publish both groups' if len(draft['targets'])==2 else 'Publish '+label(draft['lang']))
        rows.extend([[cb('⚙ Customize buttons','edit',token)],
                     [cb('✅ '+action,'yes',token,'green'),cb('Cancel','no',token,'red')]])
        return InlineKeyboardMarkup(rows),kb
    def editor_kb(draft,token):
        p=current(draft); cat=draft['cat']; keys=list(cat)
        rows=[[cb('Compact','compact',token),cb('Premium','premium',token)],
              [cb('All buttons','all',token),cb('Lifetime','lifetime',token)],
              [cb('Load saved','load',token),cb('Save template','save',token)]]
        for i,k in enumerate(keys):
            mark=f'✅ {p["selected"].index(k)+1:02d} ' if k in p['selected'] else '▫ '
            name=p['labels'].get(k) or studio.default_label(cat,k,draft['lang'])
            rows.append([cb(mark+name[:40],f't{i}',token),cb('⚙',f'f{i}',token)])
        rows.append([cb('Preview', 'preview',token,'blue'),cb('Cancel','no',token,'red')])
        return InlineKeyboardMarkup(rows)
    def focus_kb(draft,token):
        p=current(draft);k=draft['focus'];cat=draft['cat'];i=list(cat).index(k)
        name=p['labels'].get(k) or studio.default_label(cat,k,draft['lang'])
        color=p['styles'].get(k,studio.DEFAULT_STYLE.get(k,'default'))
        pos=f'{p["selected"].index(k)+1}/{len(p["selected"])}' if k in p['selected'] else 'Not selected'
        rows=[[cb(name[:32]+' · '+pos,f'f{i}',token)],
              [cb('↑ Move up','up',token),cb('↓ Move down','down',token)],
              [cb('Rename','rename',token),cb('Reset name','reset',token)]]
        rows.extend([[cb(('✓ ' if color==v else '')+v.title(),f'c_{v}',token,v) for v in pair]
                     for pair in [('default','blue'),('green','red')]])
        rows.append([cb('Back to buttons','edit',token),cb('Cancel','no',token,'red')])
        return InlineKeyboardMarkup(rows)
    async def edit_view(q,draft,stage):
        token=secrets.token_hex(10)
        if stage=='preview':
            kb,public=preview_kb(draft,token)
        elif stage=='focus': kb=focus_kb(draft,token)
        else: kb=editor_kb(draft,token)
        await q.edit_message_reply_markup(reply_markup=kb)
        draft.update(stage=stage,token=token,at=time.monotonic())
        if stage=='preview': current(draft)['markup']=public.to_dict()
    async def ask_caption(msg,draft,lang,initial=False):
        prompt=await msg.reply_text((f'✅ Video Link selected (Post #{draft["mid"]}).\n' if initial else '')+
             f'{label(lang)}: Photo + Caption किंवा Caption पाठवा.\nCancel: /cancelvideopost')
        draft.update(lang=lang,stage='caption',at=time.monotonic(),prompt_id=prompt.message_id)
    async def begin(update,context,mid):
        if any(context.user_data.get(k) for k in ('ab_input','sg_post_pending','sg_promo_pending')):
            raise ValueError('Another Admin operation is open. Finish it or use /cancel, then paste the Video Link.')
        cat=fresh_catalogue(mid); targets=settings();msg=update.effective_message
        draft={'mid':mid,'cat':cat,'configured':targets,'targets':['mr'],'posts':{},'approved':[],
               'lang':'mr','at':time.monotonic()}
        if 'hi' in targets:
            token=secrets.token_hex(10)
            prompt=await msg.reply_text(f'✅ Video Link selected (Post #{mid}). Choose posting group:',
                reply_markup=InlineKeyboardMarkup([[cb('Marathi','dest_mr',token)],[cb('Hindi','dest_hi',token)],
                    [cb('Both (separate captions)','dest_both',token,'blue')],[cb('Cancel','no',token,'red')]]))
            draft.update(stage='target',token=token,preview_id=prompt.message_id,prompt_id=prompt.message_id)
        else: await ask_caption(msg,draft,'mr',True)
        context.user_data[DRAFT]=draft
    async def input_handler(update,context):
        if not allowed(update) or not update.effective_message or getattr(update,'edited_message',None) is not None: return
        msg=update.effective_message;uid=update.effective_user.id;text=(msg.text or '').strip()
        async with locks.setdefault(uid,asyncio.Lock()):
            draft=context.user_data.get(DRAFT);reply=msg.reply_to_message
            if reply and (not draft or reply.message_id!=draft.get('prompt_id')): return
            if LINK.match(text):
                try:
                    _,storage,_,_=config();await begin(update,context,storage_message_id(text,storage))
                except (ValueError,TypeError) as exc: await msg.reply_text(f'❌ {exc}')
                except TelegramError: LOG.warning('Could not send video posting prompt')
                raise ApplicationHandlerStop
            if not draft:return
            if time.monotonic()-draft['at']>LIFETIME:
                context.user_data.pop(DRAFT,None);await msg.reply_text('Posting draft expired. Paste the Video Link again.');raise ApplicationHandlerStop
            if draft['stage']=='rename':
                if not msg.text:
                    await msg.reply_text('Send a short text label.');raise ApplicationHandlerStop
                try:
                    p=current(draft);new=studio.validate_label(text);old=p['labels'].get(draft['focus'])
                    p['labels'][draft['focus']]=new;token=secrets.token_hex(10)
                    try:
                        await context.bot.edit_message_reply_markup(chat_id=uid,message_id=draft['preview_id'],reply_markup=focus_kb(draft,token))
                    except TelegramError:
                        if old is None:p['labels'].pop(draft['focus'],None)
                        else:p['labels'][draft['focus']]=old
                        raise
                    draft.update(stage='focus',token=token,at=time.monotonic())
                    await msg.reply_text('Button name updated. Use Back to buttons → Preview.')
                except (ValueError,TelegramError) as exc: await msg.reply_text('Cannot rename: '+(str(exc) if isinstance(exc,ValueError) else type(exc).__name__))
                raise ApplicationHandlerStop
            if draft['stage']!='caption':
                await msg.reply_text('Use the current posting buttons or /cancelvideopost.');raise ApplicationHandlerStop
            if not ((msg.photo and (msg.caption or '').strip()) or (msg.text and text)):
                await msg.reply_text('फक्त Photo + Caption किंवा Caption पाठवा. Full Video नको.');raise ApplicationHandlerStop
            try:
                lang=draft['lang'];p={'source_id':msg.message_id,'selected':studio.preset(draft['cat'],'premium'),'labels':{},'styles':{}}
                draft['posts'][lang]=p
                token=secrets.token_hex(10);markup,public=preview_kb(draft,token)
                preview=await context.bot.copy_message(chat_id=uid,from_chat_id=msg.chat_id,message_id=msg.message_id,reply_markup=markup)
                p['markup']=public.to_dict()
                draft.update(stage='preview',token=token,preview_id=preview.message_id,at=time.monotonic())
            except (ValueError,TelegramError) as exc:
                await msg.reply_text('❌ Preview failed: '+(str(exc) if isinstance(exc,ValueError) else type(exc).__name__))
            raise ApplicationHandlerStop
    async def confirm(update,context):
        q=update.callback_query
        if not q or not allowed(update):
            if q: await q.answer('Admin only',show_alert=True)
            raise ApplicationHandlerStop
        uid=update.effective_user.id
        async with locks.setdefault(uid,asyncio.Lock()):
            draft=context.user_data.get(DRAFT);_,action,token=q.data.split(':')
            if (not draft or draft.get('token')!=token or not q.message or q.message.message_id!=draft.get('preview_id')
                    or time.monotonic()-draft['at']>LIFETIME):
                await q.answer('Expired or already processed. Paste a new link.',show_alert=True);raise ApplicationHandlerStop
            if action=='no':
                context.user_data.pop(DRAFT,None);await q.answer('Cancelled')
                try:await q.edit_message_reply_markup(reply_markup=None)
                except TelegramError:pass
                raise ApplicationHandlerStop
            stage=draft['stage'];answered=False
            try:
                if stage=='target' and action in ('dest_mr','dest_hi','dest_both'):
                    choices=['mr','hi'] if action=='dest_both' else [action[5:]]
                    if any(k not in draft['configured'] for k in choices):raise ValueError('Destination unavailable')
                    draft['targets']=choices;await q.answer();answered=True
                    await ask_caption(q.message,draft,choices[0])
                    try:await q.edit_message_reply_markup(reply_markup=None)
                    except TelegramError:pass
                elif stage=='preview' and action=='yes':
                    if settings()!=draft['configured'] or fresh_catalogue(draft['mid'])!=draft['cat']:
                        raise ValueError('Public links or destination settings changed. Start a fresh post.')
                    p=current(draft)
                    if studio.render(draft['cat'],p['selected'],p['labels'],p['styles'],draft['lang']).to_dict()!=p['markup']:
                        raise ValueError('Buttons changed. Preview again.')
                    remaining=[k for k in draft['targets'] if k not in draft['approved'] and k!=draft['lang']]
                    if remaining:
                        await q.answer('Approved; not published yet');answered=True
                        draft['approved'].append(draft['lang'])
                        await ask_caption(q.message,draft,remaining[0])
                        try:await q.edit_message_reply_markup(reply_markup=None)
                        except TelegramError:pass
                    else:
                        if set(draft['approved']+[draft['lang']])!=set(draft['targets']):raise ValueError('Approve each group preview before publishing')
                        prepared=[]
                        for lang in draft['targets']:
                            post=draft['posts'][lang];kb=studio.render(draft['cat'],post['selected'],post['labels'],post['styles'],lang)
                            if kb.to_dict()!=post['markup']:raise ValueError('Approved preview changed. Start a fresh post.')
                            prepared.append((lang,post,kb))
                        await q.answer('Publishing...');answered=True
                        draft['stage']='sending';sent=[]
                        try:
                            for lang,post,kb in prepared:
                                result=await context.bot.copy_message(chat_id=draft['configured'][lang],from_chat_id=uid,message_id=post['source_id'],reply_markup=kb)
                                sent.append(f'{label(lang)}: message #{result.message_id}')
                        except (BadRequest,Forbidden,RetryAfter) as exc:
                            if not sent and len(prepared)==1:
                                draft['stage']='preview';await q.message.reply_text(f'❌ Post failed ({type(exc).__name__}). Check permissions and retry when safe.')
                            else:
                                context.user_data.pop(DRAFT,None);await q.message.reply_text('Partial/failed publication. Sent: '+('; '.join(sent) or 'none')+'\nCheck both groups; create a new draft only for unsent groups.')
                            raise ApplicationHandlerStop
                        except TelegramError:
                            context.user_data.pop(DRAFT,None);await q.message.reply_text('⚠️ Delivery uncertain. Confirmed: '+('; '.join(sent) or 'none')+'\nCheck groups before retrying.');raise ApplicationHandlerStop
                        context.user_data.pop(DRAFT,None)
                        try:
                            await q.edit_message_reply_markup(reply_markup=None)
                            await q.message.reply_text('✅ Posted by OLD Main Bot.\n'+'\n'.join(sent))
                        except TelegramError:LOG.warning('Post published; acknowledgement failed')
                elif stage in ('preview','editor','focus') and action=='edit':
                    await q.answer();answered=True;await edit_view(q,draft,'editor')
                elif stage=='editor' and action in ('compact','premium','all','lifetime','load','save','preview'):
                    p=current(draft);newstage='editor'
                    if action=='save':studio.save_template(uid,draft['lang'],p['selected'],p['labels'],p['styles'])
                    elif action=='load':p['selected'],p['labels'],p['styles']=studio.load_template(uid,draft['lang'],draft['cat'])
                    elif action=='preview':
                        if not p['selected']:raise ValueError('Select at least one button')
                        newstage='preview'
                    else:p['selected']=studio.preset(draft['cat'],action);p['labels']={};p['styles']={}
                    await q.answer('Template saved' if action=='save' else '');answered=True
                    await edit_view(q,draft,newstage)
                elif stage=='editor' and re.fullmatch(r'[tf][0-9]{1,2}',action):
                    keys=list(draft['cat']);i=int(action[1:]);p=current(draft)
                    if i>=len(keys):raise ValueError('Button unavailable')
                    k=keys[i];newstage='editor'
                    if action.startswith('t'):
                        if k in p['selected']:p['selected'].remove(k)
                        else:p['selected'].append(k)
                    else:draft['focus']=k;newstage='focus'
                    await q.answer();answered=True;await edit_view(q,draft,newstage)
                elif stage=='focus' and (action in ('up','down','rename','reset') or action.startswith('c_') or re.fullmatch(r'f[0-9]{1,2}',action)):
                    p=current(draft);k=draft['focus']
                    if action in ('up','down'):
                        if k not in p['selected']:raise ValueError('Select this button first')
                        i=p['selected'].index(k);j=i+(-1 if action=='up' else 1)
                        if 0<=j<len(p['selected']):p['selected'][i],p['selected'][j]=p['selected'][j],p['selected'][i]
                    elif action=='reset':p['labels'].pop(k,None)
                    elif action.startswith('c_'):
                        c=action[2:]
                        if c not in studio.STYLES:raise ValueError('Invalid colour')
                        p['styles'][k]=c
                    elif action=='rename':
                        await q.answer();answered=True
                        prompt=await q.message.reply_text('Send the new button name (1–44 characters). /cancelvideopost cancels the draft.')
                        draft.update(stage='rename',prompt_id=prompt.message_id,at=time.monotonic())
                        raise ApplicationHandlerStop
                    await q.answer();answered=True;await edit_view(q,draft,'focus')
                else:await q.answer('Use the current menu',show_alert=True)
            except (ValueError,TypeError,OSError,KeyError,TelegramError) as exc:
                msg=str(exc)[:180] if isinstance(exc,(ValueError,TypeError)) else type(exc).__name__
                if not answered: await q.answer(msg,show_alert=True)
                else:await q.message.reply_text('Editor: '+msg)
            raise ApplicationHandlerStop
    async def status(update,context):
        if not allowed(update):return
        lines=['🎬 Permanent Video Posting V40.5: REGISTERED']
        try:
            targets=settings();_,storage,user,_=config();cat=fresh_catalogue(1)
            lines.extend([f'Storage: {storage}',f'Delivery bot: @{user}',f'Available buttons: {len(cat)}'])
            for lang,dest in targets.items():
                try:
                    member=await context.bot.get_chat_member(dest,context.bot.id)
                    ok=str(member.status) in ('administrator','creator')
                except TelegramError:ok=False
                lines.append(f'{label(lang)}: {dest} | '+('Admin OK' if ok else 'Check permissions'))
            if 'hi' not in targets:lines.append('Hindi disabled: set HINDI_SUB_GROUP_ID when ready.')
        except (ValueError,TypeError) as exc:lines.append('Settings: '+str(exc))
        lines.append('Storage link → Caption → Customize/Preview → Publish')
        await update.effective_message.reply_text('\n'.join(lines));raise ApplicationHandlerStop
    async def open_post(update,context):
        if not allowed(update):return
        context.user_data.pop(DRAFT,None)
        await update.effective_message.reply_text('Storage Group मधील Video ची Copy Link इथे Paste करा.');raise ApplicationHandlerStop
    async def select_legacy(update,context):
        if not allowed(update):return
        args=context.args or []
        try:
            if len(args)!=1 or not re.fullmatch(r'g[0-9]{1,12}',args[0]):raise ValueError('Paste the Storage Copy Link instead, or use /demoselect g140')
            await begin(update,context,int(args[0][1:]))
        except (ValueError,TypeError) as exc:await update.effective_message.reply_text(f'❌ {exc}')
        raise ApplicationHandlerStop
    async def cancel(update,context):
        if not allowed(update):return
        context.user_data.pop(DRAFT,None);await update.effective_message.reply_text('✅ Video posting cancelled.');raise ApplicationHandlerStop
    pattern=r'^pvp26:[a-z0-9_]{1,18}:[0-9a-f]{20}$'
    async def leave_posting_on_navigation(update,context):
        if not allowed(update) or not context.user_data.get(DRAFT):return
        q=getattr(update,'callback_query',None)
        if q:
            if not re.fullmatch(pattern,q.data or ''):context.user_data.pop(DRAFT,None)
            return
        text=(getattr(update.effective_message,'text','') or '').strip()
        if text.startswith('/') and text.split()[0].split('@',1)[0].lower() not in {'/videopost','/videopoststatus','/demopatchstatus','/demoselect','/cancelvideopost','/democlear'}:
            context.user_data.pop(DRAFT,None)
    group=-80
    app.add_handler(MessageHandler(filters.ChatType.PRIVATE & filters.COMMAND,leave_posting_on_navigation),group=group-1)
    app.add_handler(CallbackQueryHandler(leave_posting_on_navigation),group=group-1)
    app.add_handler(CommandHandler('videopost',open_post,filters=filters.ChatType.PRIVATE),group=group)
    app.add_handler(CommandHandler(['videopoststatus','demopatchstatus'],status,filters=filters.ChatType.PRIVATE),group=group)
    app.add_handler(CommandHandler('demoselect',select_legacy,filters=filters.ChatType.PRIVATE),group=group)
    app.add_handler(CommandHandler(['cancelvideopost','democlear'],cancel,filters=filters.ChatType.PRIVATE),group=group)
    app.add_handler(MessageHandler(filters.ChatType.PRIVATE & ~filters.COMMAND,input_handler),group=group)
    app.add_handler(CallbackQueryHandler(confirm,pattern=pattern),group=group)
    app.bot_data[INSTALLED]=True
    LOG.warning('Permanent Video Posting V40.5 REGISTERED. /videopoststatus')
