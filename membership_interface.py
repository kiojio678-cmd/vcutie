"""V38 native Telegram membership catalogue for lawful, non-explicit promotions.
No payment method, access grant, media storage, broadcast or database migration.
Existing host checkout is called only after a deliberate, eligible selection.
"""
import asyncio
from collections import Counter
from contextlib import closing
import logging
import os
import re
import secrets
import time
import post_button_studio as studio

LOG = logging.getLogger(__name__)
VERSION = 'V40.5'
# Generic names; actual products and access stay in the host's entitlement code.
PLANS = {
    '150': ('Only Marathi', '30 days', 'Only Marathi group'),
    '300': ('Premium', '45 days', '12 groups, including Marathi'),
    '649': ('Premium Plus', '180 days / 6 months', 'Marathi + all regular Premium Groups, including Main, Red Light, Long Video and Viral; new-member offer'),
    '275': ('Album', 'Lifetime', 'Album collection'),
    '289': ('Mom Son', 'Lifetime (Admin confirmation required)', '2 groups'),
    '399': ('BBC', 'Lifetime', 'BBC collection'),
    '550': ('Two Collection Combo', 'Lifetime', 'Album + BBC'),
    '750': ('Three Collection Combo', 'Lifetime', '289 + Album + BBC collections'),
    '499': ('Premium Renewal', '180 days / 6 months', 'Eligible previous full-premium members'),
}
PUBLIC = ('300','150','649','275','289','399','550','750')
LIFE = ('275','289','399','550','750')
PAYLOAD = {'150':'plan150','300':'plan300','649':'offer649','275':'album275',
           '289':'single289','399':'bbc399','550':'combo550','750':'combo750'}
PREFIX = 'plan_v38_'
# Display only: these counts do not grant membership access.
GROUP_BUTTON_LABELS = {'150': 'Only Marathi · 30 Days', '300': '12 Groups · 45 Days', '649': 'Premium · 6 Months'}
PLAN_289_LABEL = '₹289 · Mom Son · 2 Groups'
GROUP_PLAN_BUTTONS = {p: studio.LABELS[PAYLOAD[p]][0] for p in PAYLOAD}
GROUP_PLAN_BUTTONS['289'] = PLAN_289_LABEL
RECOMMENDED_649 = '₹649 — Marathi + All Premium Groups'
LOCALES = {
 'en': {'title':'MEMBERSHIP LIBRARY','choose':'Choose a plan to see details and approved previews. No payment is started by browsing.',
        'monthly':'Time-limited plans','life':'Collection plans','compare':'Compare plans','all':'All plans','buy':'Continue to checkout',
        'more':'Watch more previews','demo':'Free demo','home':'Home','account':'My membership','help':'Help / support',
        'available':'Available previews','empty':'No approved previews available yet.','page':'Previews sent','unavailable':'Some previews could not be sent.',
        'expired':'This selection expired. Open the plan again.','ineligible':'This plan is not available for your account.',
        'busy':'Please wait for the current request.','pause':'Telegram rate limit. Try again later.','checkout':'Opening the existing checkout. Verify price and validity before proceeding.',
        'notready':'Preview library is temporarily unavailable.','terms':'Access is granted only after verification. Review terms before purchase.',
        'renew':'Eligible renewal only','manual':'Validity and access must be confirmed by Admin before purchase.',
        'lang':'Language','resume':'Continue previews','choose_again':'Choose another plan'},
 'mr': {'title':'MEMBERSHIP LIBRARY','choose':'प्लॅन निवडा; माहिती आणि मंजूर previews पाहा. फक्त पाहिल्याने payment सुरू होणार नाही.',
        'monthly':'कालावधी असलेले प्लॅन्स','life':'Collection प्लॅन्स','compare':'प्लॅन्सची तुलना','all':'सर्व प्लॅन्स','buy':'खरेदी पुढे सुरू करा',
        'more':'आणखी previews पाहा','demo':'Free Demo','home':'मुख्य मेनू','account':'माझी Membership','help':'मदत / Support',
        'available':'उपलब्ध previews','empty':'सध्या मंजूर previews उपलब्ध नाहीत.','page':'पाठवलेले previews','unavailable':'काही previews पाठवता आले नाहीत.',
        'expired':'हा प्लॅन पुन्हा निवडा. जुने बटन कालबाह्य झाले आहे.','ineligible':'हा प्लॅन तुमच्या खात्यासाठी उपलब्ध नाही.',
        'busy':'सध्याची विनंती पूर्ण होऊ द्या.','pause':'Telegram मर्यादा. थोड्या वेळाने पुन्हा प्रयत्न करा.','checkout':'जुना checkout उघडत आहे. किंमत आणि वैधता तपासूनच पुढे जा.',
        'notready':'Preview library तात्पुरती उपलब्ध नाही.','terms':'पडताळणी झाल्यावरच access मिळेल. खरेदीपूर्वी अटी तपासा.',
        'renew':'फक्त पात्र जुन्या सदस्यांना','manual':'खरेदीपूर्वी Admin कडून वैधता व access निश्चित करून घ्या.',
        'lang':'भाषा','resume':'पुढील previews','choose_again':'दुसरा प्लॅन निवडा'},
 'hi': {'title':'MEMBERSHIP LIBRARY','choose':'प्लान चुनें और जानकारी व स्वीकृत previews देखें। सिर्फ देखने से payment शुरू नहीं होगा।',
        'monthly':'समय-सीमित प्लान','life':'Collection प्लान','compare':'प्लान की तुलना','all':'सभी प्लान','buy':'खरीद आगे बढ़ाएं',
        'more':'और previews देखें','demo':'Free Demo','home':'मुख्य मेनू','account':'मेरी Membership','help':'मदद / Support',
        'available':'उपलब्ध previews','empty':'अभी स्वीकृत previews उपलब्ध नहीं हैं।','page':'भेजे गए previews','unavailable':'कुछ previews नहीं भेजे जा सके।',
        'expired':'यह चयन समाप्त हो गया है। फिर से प्लान चुनें।','ineligible':'यह प्लान आपके खाते के लिए उपलब्ध नहीं है।',
        'busy':'अभी की प्रक्रिया पूरी होने दें।','pause':'Telegram सीमा। बाद में दोबारा कोशिश करें।','checkout':'पुराना checkout खुल रहा है। आगे बढ़ने से पहले कीमत और वैधता जांचें।',
        'notready':'Preview library अभी उपलब्ध नहीं है।','terms':'सत्यापन के बाद ही access मिलेगा। खरीद से पहले शर्तें देखें।',
        'renew':'केवल पात्र पुराने सदस्य','manual':'खरीद से पहले Admin से वैधता और access की पुष्टि करें।',
        'lang':'भाषा','resume':'आगे previews देखें','choose_again':'दूसरा प्लान चुनें'},
}

# The current host supplies these functions. If integration is incomplete, keep V37.4.
REQUIRED = ('db','save_user','get_user_language','is_bot_blocked','is_maintenance',
            'current_paid_plan','_sxm_new_eligible','_sxm_had_full_combo','_lifetime_plan',
            '_channel_send_monthly_plan','_sxm_open_payment','_mp_open_single289','_mp_send_lifetime_plan',
            'menu_callback','plan_compare_callback','start')

class Interface:
    def __init__(self, host, cat, private_user, state_key, plan_tags, callback_plans, start_plans, lifetime_code):
        self.h=host; self.cat=cat; self.private_user=private_user; self.state_key=state_key
        self.plan_tags=plan_tags; self.callback_plans=callback_plans; self.start_plans=start_plans; self.lifetime_code=lifetime_code
        self.enabled=os.getenv('MEMBERSHIP_UI_ENABLED','1').strip().lower() not in ('0','false','no','off')
        self.stats=Counter()  # counts of user-initiated UI actions, no payment/conversion claims
        self.plan_stats=Counter()

    def safe(self, uid):
        if not uid: return False
        try: return not self.h['is_bot_blocked'](uid) and not self.h['is_maintenance']()
        except Exception: return False

    def eligible(self, uid, plan):
        if not self.safe(uid) or plan not in PLANS: return False
        try:
            if plan=='649':
                visible=self.h.get('_channel_offer649_visible')
                return bool(self.h.get('SIXMONTH_ENABLED') and (not callable(visible) or visible()) and self.h['_sxm_new_eligible'](uid))
            if plan=='499': return bool(self.h.get('SIXMONTH_ENABLED') and self.h['_sxm_had_full_combo'](uid))
            if plan=='289': return bool(self.h.get('SINGLE_289_ENABLED'))
            if plan in self.lifetime_code:
                cfg=self.h['_lifetime_plan'](self.lifetime_code[plan]); return bool(cfg and not cfg.get('admin_only'))
            return True
        except Exception:
            LOG.warning('V38 eligibility unavailable for plan %s',plan); return False

    def lang(self, uid, user=None):
        try: lang=self.h['get_user_language'](uid)
        except Exception: lang=None
        if lang not in LOCALES:
            code=str(getattr(user,'language_code','') or '').split('-')[0].lower()
            lang=code if code in LOCALES else 'mr'
        return LOCALES[lang]

    def count(self, plan):
        if not self.cat.active: return None
        tags=tuple(self.plan_tags[plan])+('COMMON',)
        args=','.join('?' for _ in tags)
        with closing(self.cat.connect()) as c:
            row=c.execute(f'''SELECT COUNT(DISTINCT message_id) FROM membership_preview_content
                WHERE source_chat_id=? AND enabled=1 AND plan_tag IN ({args})''',(self.cat.chat,*tags)).fetchone()
        return int(row[0])

    def keyboard(self, rows):
        from telegram import InlineKeyboardButton as B, InlineKeyboardMarkup as M
        return M([[studio.button(label,callback_data=action,style=('green' if action==PREFIX+'pick_300' or action.startswith(PREFIX+'buy_') else 'blue' if action in (PREFIX+'pick_649',PREFIX+'pick_750') else 'default')) for label,action in row] for row in rows])

    def menu_keyboard(self, uid, t, section='all'):
        plans=(LIFE if section=='life' else PUBLIC)
        rows=[]
        for p in plans:
            if self.eligible(uid,p):
                name,valid,_=PLANS[p]
                label = (studio.LABELS[PAYLOAD[p]][1 if t is LOCALES['hi'] else 0] if p in PAYLOAD
                         else f'₹{p} · {name} · {valid}')
                rows.append([(label,PREFIX+'pick_'+p)])
        if self.eligible(uid,'499') and section!='life': rows.append([('₹499 · '+t['renew'],PREFIX+'pick_499')])
        rows.append([(t['compare'],PREFIX+'compare'),(t['all'],PREFIX+'all')])
        rows.append([(t['account'],'menu_validity'),(t['demo'],'menu_demo')])
        rows.append([(t['help'],'menu_help'),(t['lang'],'menu_language')])
        rows.append([(t['home'],'menu_home')])
        return self.keyboard(rows)

    def selection_keyboard(self, uid, state, t, more=False, retry=False, offer=False):
        token=state['token']; p=state['plan']; rows=[]
        # Existing checkout only; user must explicitly click, and eligibility is rechecked.
        if self.eligible(uid,p):
            label=t['buy']+' · ₹'+p
            rows.append([(label,PREFIX+'buy_'+token)])
        # One optional comparison on the initial detail screen; no checkout interception.
        other={'150':'300','300':'649','550':'750'}.get(p)
        if offer and other and self.eligible(uid,other):
            rows.append([('Compare ₹'+other,PREFIX+'pick_'+other)])
        if more or retry:
            rows.append([(t['more'],'pv37_more_'+token)])
        rows.extend([[(t['compare'],PREFIX+'compare'),(t['choose_again'],PREFIX+'all')],
                     [(t['demo'],'menu_demo'),(t['account'],'menu_validity')],
                     [(t['help'],'menu_help'),(t['home'],'menu_home')]])
        return self.keyboard(rows)

    async def menu(self, update, context, section='all', answer=True):
        uid=self.private_user(update)
        if not self.safe(uid): return
        q=getattr(update,'callback_query',None)
        if q and answer: await q.answer()
        t=self.lang(uid,getattr(update,'effective_user',None))
        self.h['save_user'](update.effective_user)
        state=context.user_data.get(self.state_key)
        if state and state.get('busy'):
            await context.bot.send_message(uid,t['busy']); return
        context.user_data.pop(self.state_key,None)
        self.stats['menu_opens']+=1
        if section=='compare':
            self.stats['compare_opens']+=1
            lines=['◇  '+t['compare'].upper(),'──────────────']
            for p in (*PUBLIC,'499'):
                if self.eligible(uid,p):
                    name,valid,scope=PLANS[p]
                    title=f'₹{p} · {name}'
                    if p=='649': title='⭐ Recommended · '+title
                    lines.append(f'{title}\n{valid} | {scope}')
            lines.extend(['──────────────',t['terms']])
        else:
            lines=['◇  MEMBERSHIP LIBRARY','──────────────',t['choose'],'']
            if section!='life' and self.eligible(uid,'300'):
                lines.extend(['₹300 — 12 Groups · 45 Days', '₹150 — 1 Group · 30 Days', ''])
            if section!='life' and self.eligible(uid,'649'):
                lines.extend([RECOMMENDED_649, '6 Months · New-member offer', ''])
            lines.extend([t['monthly'],t['life'],'',t['terms']])
        await context.bot.send_message(uid,'\n'.join(lines),reply_markup=self.menu_keyboard(uid,t,'life' if section=='life' else 'all'))

    async def pick(self, update, context, plan):
        uid=self.private_user(update)
        if not self.safe(uid): return
        q=getattr(update,'callback_query',None); t=self.lang(uid,getattr(update,'effective_user',None))
        if not self.eligible(uid,plan):
            if q: await q.answer(t['ineligible'],show_alert=True)
            await self.menu(update,context,answer=False); return
        old=context.user_data.get(self.state_key)
        if old and (old.get('busy') or (old.get('v38') and old.get('plan')==plan and time.monotonic()-old['created']<3)):
            if q: await q.answer(t['busy'])
            return
        if q: await q.answer()
        self.h['save_user'](update.effective_user)
        now=time.monotonic(); state={'v38':True,'plan':plan,'before':None,'token':secrets.token_hex(6),
                                    'created':now,'last':now,'busy':True,'lang':t,'buy_started':False}
        context.user_data[self.state_key]=state
        self.stats['plan_opens']+=1; self.plan_stats[('selected',plan)]+=1
        try:
            try: n=await asyncio.to_thread(self.count,plan)
            except Exception: n=None
            name,valid,scope=PLANS[plan]
            lines=['◇  '+name.upper(),'──────────────',f'₹{plan}  |  {valid}',scope,'',t['terms']]
            if plan=='150' and self.eligible(uid,'300'):
                lines.extend(['', 'Compare ₹300: 12 Groups · 45 Days', 'Additional ₹150 · 15 more days'])
            elif plan=='300':
                lines.insert(0,'12 GROUP MEMBERSHIP')
                if self.eligible(uid,'649'): lines.extend(['','Compare ₹649: 6 months (new-member eligibility applies)'])
            elif plan=='649':
                lines.insert(0,'6 MONTH PREMIUM')
                lines.extend(['','Approx. ₹108.17 per month','New-member offer; regular Premium only'])
            elif plan=='550':
                lines.extend(['','Individual prices: ₹275 + ₹399 = ₹674',
                              'Combo price: ₹550 · Difference ₹124'])
            elif plan=='750':
                # The host grants four paid group IDs, but the standalone ₹289
                # manual fulfillment is not proven to have equivalent terms.
                lines.extend(['','3 collections · 4 paid groups',
                              'Verify collection terms before checkout.'])
            if plan in self.lifetime_code:
                # Use configured product details, not unverified marketing counts.
                cfg=self.h['_lifetime_plan'](self.lifetime_code[plan])
                if cfg:
                    lines.extend(str(detail) for detail in cfg.get('details',()) if detail)
            if plan=='289': lines.append(t['manual'])
            lines.append(f"{t['available']}: {n}" if n is not None else t['notready'])
            await context.bot.send_message(uid,'\n'.join(lines),reply_markup=self.selection_keyboard(uid,state,t,more=False,offer=True))
            if self.cat.active and n!=0:
                self.stats['initial_preview_requests']+=1
                await self.cat.send_page(context,uid,state)
        except Exception as exc:
            LOG.warning('V38 plan screen unavailable: %s',type(exc).__name__)
        finally: state['busy']=False

    async def page_controls(self, context, uid, state, sent, skipped, remaining, paused=False):
        if not self.safe(uid): return
        t=state['lang']; p=state['plan']; self.stats['preview_batches']+=1
        self.stats['previews_api_accepted']+=sent
        text=f"₹{p} · {PLANS[p][0]}\n{t['page']}: {sent}" if sent or skipped or remaining or paused else f"₹{p} · {t['empty']}"
        if skipped: text+='\n'+t['unavailable']
        if paused: text+='\n'+t['pause']
        await context.bot.send_message(uid,text,reply_markup=self.selection_keyboard(uid,state,t,more=bool(remaining),retry=paused))

    async def checkout(self, update, context, token):
        uid=self.private_user(update); q=update.callback_query
        if not self.safe(uid): return
        t=self.lang(uid,getattr(update,'effective_user',None)); state=context.user_data.get(self.state_key)
        if (not state or not state.get('v38') or state.get('token')!=token or time.monotonic()-state['created']>self.cat.sessions_ttl):
            await q.answer(t['expired'],show_alert=True); return
        p=state['plan']
        if not self.eligible(uid,p): await q.answer(t['ineligible'],show_alert=True); return
        if state.get('busy') or state.get('buy_started'):
            await q.answer(t['busy']); return
        state['buy_started']=True; state['busy']=True
        try:
            await q.answer()
            self.h['save_user'](update.effective_user)
            self.stats['checkout_requests']+=1; self.plan_stats[('checkout',p)]+=1
            # Delegate only to the existing host checkout. Never set payment success or access.
            if p in ('150','300'): await self.h['_channel_send_monthly_plan'](context,uid,int(p))
            elif p in ('649','499'): await self.h['_sxm_open_payment'](context,uid,'sixmonth_new' if p=='649' else 'sixmonth_renewal')
            elif p=='289': await self.h['_mp_open_single289'](context,uid)
            else: await self.h['_mp_send_lifetime_plan'](context,uid,self.lifetime_code[p])
        except Exception as exc:
            LOG.warning('V38 existing checkout failed: %s',type(exc).__name__)
            await context.bot.send_message(uid,t['notready']+' / '+t['help'])
        finally:
            # allow deliberate revisit after leaving the screen; no automatic retry
            state['busy']=False
            if context.user_data.get(self.state_key) is state: context.user_data.pop(self.state_key,None)

    async def callback(self, update, context):
        from telegram.ext import ApplicationHandlerStop
        q=update.callback_query; uid=self.private_user(update)
        if not self.enabled or not self.safe(uid):
            await q.answer('Open the private bot menu.',show_alert=True); raise ApplicationHandlerStop
        action=q.data[len(PREFIX):]
        if action.startswith('pick_') and action[5:] in PLANS: await self.pick(update,context,action[5:])
        elif action in ('all','compare','life'): await self.menu(update,context,action)
        elif re.fullmatch(r'buy_[0-9a-f]{12}',action): await self.checkout(update,context,action[4:])
        else: await q.answer('Invalid selection.',show_alert=True)
        raise ApplicationHandlerStop

    async def command(self, update, context):
        from telegram.ext import ApplicationHandlerStop
        uid=self.private_user(update)
        if not self.enabled or not self.safe(uid): raise ApplicationHandlerStop
        await self.menu(update,context)
        raise ApplicationHandlerStop

    async def report(self, update, context):
        from telegram.ext import ApplicationHandlerStop
        if self.private_user(update)!=self.cat.admin_id or not self.cat.admin_id: raise ApplicationHandlerStop
        lines=[VERSION+' UI ACTIONS (RAM / since restart)',f'Interface: {self.enabled}',
               'These are action counts, not unique users or verified sales.']
        for k in ('menu_opens','compare_opens','plan_opens','initial_preview_requests','preview_batches','previews_api_accepted','checkout_requests'):
            lines.append(f'{k}: {self.stats[k]}')
        lines.append('By plan: selections / checkout requests')
        for p in PLANS: lines.append(f'₹{p}: {self.plan_stats[("selected",p)]} / {self.plan_stats[("checkout",p)]}')
        await update.effective_message.reply_text('\n'.join(lines)); raise ApplicationHandlerStop

    def install(self, app):
        if not self.enabled: return
        from telegram.ext import CallbackQueryHandler, CommandHandler
        app.add_handler(CallbackQueryHandler(self.callback,pattern=r'^plan_v38_(?:all|compare|life|pick_(?:150|275|289|300|399|499|550|649|750)|buy_[0-9a-f]{12})$'))
        app.add_handler(CommandHandler('membership',self.command))
        app.add_handler(CommandHandler('membershipuistats',self.report))

    def public_keyboard(self, markup):
        """Preserve unrelated buttons. Only replace known direct monthly payment URLs.
        No bulk editing of existing channel posts. No new automatic messages.
        """
        from telegram import InlineKeyboardButton as B, InlineKeyboardMarkup as M
        url_fn=self.h.get('_channel_menu_url'); link_fn=self.h.get('_monthly_payment_link')
        if not callable(url_fn) or not callable(link_fn): return markup
        direct={}
        for p in ('150','300'):
            url=link_fn(int(p))
            if url: direct[url]=p
        if len(direct)==1 and link_fn(150)==link_fn(300): direct={}
        known={url_fn(payload):p for p,payload in PAYLOAD.items()}
        # Existing post keyboard may contain both a plan deep link and a legacy
        # direct-payment shortcut. Preserve one unambiguous plan entry point.
        present={known[getattr(b,'url',None)] for row in markup.inline_keyboard
                 for b in row if getattr(b,'url',None) in known}
        labels=GROUP_PLAN_BUTTONS
        rows=[]; seen_all=False; seen=set()
        for row in markup.inline_keyboard:
            new=[]
            for b in row:
                url=getattr(b,'url',None)
                if url==url_fn('allplans'):
                    if not seen_all: new.append(B('Compare all plans',url=url))
                    seen_all=True; continue
                if url in direct:
                    p=direct[url]
                    if p in present or p in seen: continue
                    new.append(studio.button(labels[p],url=url_fn(PAYLOAD[p]),style=studio.DEFAULT_STYLE.get(PAYLOAD[p],'default'))); seen.add(p)
                elif url in known:
                    p=known[url]
                    if p in seen: continue
                    new.append(studio.button(labels[p],url=url,style=studio.DEFAULT_STYLE.get(PAYLOAD[p],'default'))); seen.add(p)
                else: new.append(b)
            if new: rows.append(new)
        if not seen_all: rows.append([B('Compare all plans',url=url_fn('allplans'))])
        # Keep long plan labels on full-width rows; retain unrelated buttons and order.
        full_width={url_fn(PAYLOAD[p]) for p in PAYLOAD}
        layout=[]
        for row in rows:
            compact=[]
            for b in row:
                if getattr(b,'url',None) in full_width:
                    if compact: layout.append(compact); compact=[]
                    layout.append([b])
                else: compact.append(b)
            if compact: layout.append(compact)
        # Keep non-plan rows intact; place the primary comparison pair first
        # within the plan section without moving unrelated navigation rows.
        preferred=[url_fn(PAYLOAD[p]) for p in PUBLIC]
        positions=[i for i,row in enumerate(layout) if len(row)==1 and getattr(row[0],'url',None) in preferred]
        sorted_plans=sorted((layout[i] for i in positions), key=lambda row:preferred.index(row[0].url))
        for i,row in zip(positions,sorted_plans): layout[i]=row
        return M(layout)


def attach(host,cat,private_user,state_key,plan_tags,callback_plans,start_plans,lifetime_code):
    if not all(callable(host.get(n)) for n in REQUIRED): return None
    ui=Interface(host,cat,private_user,state_key,plan_tags,callback_plans,start_plans,lifetime_code)
    if not ui.enabled: return None
    # Existing v37 wrappers remain fallback for unrelated actions.
    for name in ('plan_callback','lifetime_user_callback','sixmonth_payment_callback','getpremium_649_callback','single289_payment_callback'):
        original=host.get(name)
        if not callable(original): continue
        def make(original):
            async def wrapped(update,context):
                data=str(getattr(getattr(update,'callback_query',None),'data',''))
                if ui.private_user(update) and data in callback_plans:
                    return await ui.pick(update,context,callback_plans[data])
                if ui.private_user(update) and data=='lifetime_menu': return await ui.menu(update,context,'life')
                return await original(update,context)
            return wrapped
        host[name]=make(original)
    base_start=host['start']
    async def start(update,context):
        args=getattr(context,'args',[]) or []; payload=str(args[0]).strip().lower() if args else ''
        uid=ui.private_user(update)
        if uid and payload in start_plans: return await ui.pick(update,context,start_plans[payload])
        if uid and payload=='allplans': return await ui.menu(update,context)
        # Keep legacy /start, language, demo, support and paid status routes.
        if uid and payload=='premium' and ui.safe(uid) and not host['current_paid_plan'](uid) and host['get_user_language'](uid):
            return await ui.menu(update,context)
        return await base_start(update,context)
    host['start']=start
    base_menu=host['menu_callback']
    async def menu(update,context):
        uid=ui.private_user(update); data=str(getattr(getattr(update,'callback_query',None),'data',''))
        if uid and data=='menu_payment' and ui.safe(uid) and not host['current_paid_plan'](uid) and host['get_user_language'](uid):
            return await ui.menu(update,context)
        return await base_menu(update,context)
    host['menu_callback']=menu
    base_compare=host['plan_compare_callback']
    async def compare(update,context):
        if ui.private_user(update): return await ui.menu(update,context,'compare')
        return await base_compare(update,context)
    host['plan_compare_callback']=compare
    for name in ('_main_channel_channel_keyboard','_main_channel_broadcast_keyboard'):
        original=host.get(name)
        if not callable(original): continue
        def make_public(original):
            def wrapped(*args,**kwargs):
                markup=original(*args,**kwargs)
                try: return ui.public_keyboard(markup)
                except Exception:
                    LOG.warning('V38 public keyboard fallback'); return markup
            return wrapped
        host[name]=make_public(original)
    LOG.info('%s native membership interface attached; payment and access methods unchanged',VERSION)
    return ui
