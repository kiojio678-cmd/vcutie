"""Offline handler tests: real module source, mocked Telegram API only."""
import ast
import os
import unittest
import sys
import tempfile
from types import ModuleType
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, patch
from signed_video_links import parse_payload
from install_permanent_video_post import patch as integrate, verify

ROOT = Path(__file__).resolve().parents[1]
TREE = ast.parse((ROOT/'permanent_video_post.py').read_text(encoding='utf-8'))
TREE.body = [n for n in TREE.body if not (isinstance(n,ast.ImportFrom) and n.module.startswith('telegram'))]
class Stop(Exception): pass
class TelegramError(Exception): pass
class BadRequest(TelegramError): pass
class Forbidden(TelegramError): pass
class RetryAfter(TelegramError): pass
class Filter:
    def __and__(self,o): return self
    def __invert__(self): return self
class Handler:
    def __init__(self,*args,**kw): self.args=args;self.kw=kw
class Button:
    def __init__(self,text,url=None,callback_data=None,style=None): self.text=text;self.url=url;self.callback_data=callback_data;self.style=style
    def to_dict(self): return {k:v for k,v in vars(self).items() if v is not None}
class Markup:
    def __init__(self,rows): self.inline_keyboard=rows
    def to_dict(self): return {'inline_keyboard':[[b.to_dict() for b in r] for r in self.inline_keyboard]}
F=Filter()
ENV=dict(InlineKeyboardButton=Button,InlineKeyboardMarkup=Markup,TelegramError=TelegramError,
    BadRequest=BadRequest,Forbidden=Forbidden,RetryAfter=RetryAfter,ApplicationHandlerStop=Stop,
    CallbackQueryHandler=Handler,CommandHandler=Handler,MessageHandler=Handler,
    filters=NS(ChatType=NS(PRIVATE=F),COMMAND=F),__name__='tested_posting')
telegram_fake=ModuleType('telegram')
telegram_fake.InlineKeyboardButton=Button
telegram_fake.InlineKeyboardMarkup=Markup
with patch.dict(sys.modules,{'telegram':telegram_fake}):
    exec(compile(TREE,'permanent_video_post.py','exec'),ENV)
    import membership_interface as membership
studio=ENV['studio']
G=-1004430701682;T=-1004399323204;S='test-'+'x'*40
TEST_ENV={'SUB_GROUP_ID':str(T),'DEMO_GROUP_POST_CHAT_ID':'','DEMO_STORAGE_GROUP_ID':str(G),
          'DEMO_ASSISTANT_USERNAME':'ExampleDemoBot','DEMO_BRIDGE_SECRET':S,'HINDI_SUB_GROUP_ID':''}

class Posting(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.p=patch.dict(os.environ,TEST_ENV);self.p.start();self.addCleanup(self.p.stop)
        self.rows=[[Button('Plan A',url='https://t.me/MainExampleBot?start=planA')],
                   [Button('Other',url='https://example.org')]]
        self.app=NS(bot_data={},handlers=[])
        self.app.add_handler=lambda h,group=0:self.app.handlers.append((h,group))
        ENV['install_permanent_video_post'](self.app,keyboard_factory=lambda:Markup(self.rows),main_admin_checker=lambda u:u.effective_user.id==123)
        self.input=self.app.handlers[-2][0].args[1]
        self.confirm=self.app.handlers[-1][0].args[0]
        self.bot=NS(copy_message=AsyncMock(side_effect=[NS(message_id=101),NS(message_id=202)]),edit_message_reply_markup=AsyncMock())
        self.ctx=NS(user_data={},bot=self.bot)
    def u(self,text=None,photo=False,caption=None,reply=None,user=123,mid=11):
        m=NS(text=text,photo=[1] if photo else [],caption=caption,reply_to_message=reply,
             chat_id=user,message_id=mid,reply_text=AsyncMock(return_value=NS(message_id=99)))
        return NS(effective_user=NS(id=user),effective_chat=NS(type='private',id=user),effective_message=m),m
    async def consume(self,fn,u):
        with self.assertRaises(Stop): await fn(u,self.ctx)
    async def begin(self):
        u,m=self.u('https://t.me/c/4430701682/140')
        await self.consume(self.input,u)
        self.assertIn('Post #140',m.reply_text.call_args.args[0])
    async def preview(self,photo=True):
        await self.begin()
        u,m=self.u(photo=photo,caption='Teaser' if photo else None,text=None if photo else 'Teaser text',mid=44)
        await self.consume(self.input,u)
        kwargs=self.bot.copy_message.call_args.kwargs
        self.assertEqual(kwargs['chat_id'],123)
        self.assertEqual(kwargs['message_id'],44)
        markup=kwargs['reply_markup'].inline_keyboard
        self.assertEqual(parse_payload(markup[0][0].url.split('start=')[1],G,S),('g140',140))
        self.assertEqual(markup[1][0].to_dict(),self.rows[0][0].to_dict())
        draft=self.ctx.user_data[ENV['DRAFT']]
        q=NS(data='pvp26:yes:'+draft['token'],message=NS(message_id=101,reply_text=AsyncMock(return_value=NS(message_id=99))),answer=AsyncMock(),edit_message_reply_markup=AsyncMock())
        return NS(effective_user=NS(id=123),effective_chat=NS(type='private'),callback_query=q),q
    async def test_photo_and_exact_buttons(self):
        u,q=await self.preview()
        await self.consume(self.confirm,u)
        args=self.bot.copy_message.call_args.kwargs
        self.assertEqual(args['chat_id'],T)
        self.assertEqual(args['message_id'],44)
        self.assertEqual(len(args['reply_markup'].inline_keyboard),3)
        self.assertEqual(args['reply_markup'].inline_keyboard[-1][0].to_dict(),self.rows[-1][0].to_dict())
        await self.consume(self.confirm,u)
        self.assertEqual(self.bot.copy_message.call_count,2)
    async def test_caption_only(self):
        u,q=await self.preview(False)
        await self.consume(self.confirm,u)
        self.assertEqual(self.bot.copy_message.call_args.kwargs['chat_id'],T)
    async def test_wrong_group_and_nonadmin(self):
        u,m=self.u('https://t.me/c/4430701682/140',user=456)
        await self.input(u,self.ctx);self.assertFalse(self.ctx.user_data)
        u,m=self.u('https://t.me/c/999/140');await self.consume(self.input,u)
        self.assertFalse(self.ctx.user_data);self.bot.copy_message.assert_not_called()
    async def test_support_reply_and_original_video_not_stolen(self):
        await self.begin()
        u,m=self.u('Hi customer',reply=NS(message_id=42));await self.input(u,self.ctx)
        m.reply_text.assert_not_called()
        u,m=self.u();await self.consume(self.input,u)
        self.bot.copy_message.assert_not_called()
    async def test_existing_admin_operation_not_overwritten(self):
        self.ctx.user_data['ab_input']={'action':'mg_user'}
        u,m=self.u('https://t.me/c/4430701682/140')
        await self.consume(self.input,u)
        self.assertIn('Another Admin operation',m.reply_text.call_args.args[0])
        self.assertNotIn(ENV['DRAFT'],self.ctx.user_data)
        self.assertEqual(self.ctx.user_data['ab_input']['action'],'mg_user')
    async def test_native_navigation_releases_draft(self):
        await self.begin()
        observe=self.app.handlers[0][0].args[1]
        u,m=self.u('/panel')
        await observe(u,self.ctx)
        self.assertNotIn(ENV['DRAFT'],self.ctx.user_data)
        m.reply_text.assert_not_called()
        await self.begin()
        u=NS(effective_user=NS(id=123),effective_chat=NS(type='private'),callback_query=NS(data='ab_mg_grant'))
        await observe(u,self.ctx)
        self.assertNotIn(ENV['DRAFT'],self.ctx.user_data)
    async def test_cancel(self):
        u,q=await self.preview();q.data=q.data.replace(':yes:',':no:')
        await self.consume(self.confirm,u);self.assertNotIn(ENV['DRAFT'],self.ctx.user_data)
        self.assertEqual(self.bot.copy_message.call_count,1)
    async def test_keyboard_changed(self):
        u,q=await self.preview();self.rows[0][0]=Button('Changed',url='https://example.com')
        await self.consume(self.confirm,u);self.assertEqual(self.bot.copy_message.call_count,1)
    async def test_ambiguous_failure(self):
        u,q=await self.preview();self.bot.copy_message.side_effect=TelegramError()
        await self.consume(self.confirm,u);self.assertNotIn(ENV['DRAFT'],self.ctx.user_data)
        await self.consume(self.confirm,u);self.assertEqual(self.bot.copy_message.call_count,2)
    def test_same_registration_once(self):
        n=len(self.app.handlers)
        ENV['install_permanent_video_post'](self.app,keyboard_factory=lambda:Markup(self.rows),main_admin_checker=lambda u:True)
        self.assertEqual(n,len(self.app.handlers))

    def use_known(self):
        self.rows[:]=[[Button(k,url='https://t.me/MainExampleBot?start='+k)] for k in
                      ('plan150','plan300','offer649','album275','bbc399','single289','combo550','combo750','allplans','getdemo','language','websitebuy')]
    async def action(self,action,mid=None,token=None,user=123):
        d=self.ctx.user_data[ENV['DRAFT']]
        q=NS(data=f"pvp26:{action}:{token or d['token']}",message=NS(message_id=mid or d['preview_id'],reply_text=AsyncMock(return_value=NS(message_id=99))),answer=AsyncMock(),edit_message_reply_markup=AsyncMock())
        u=NS(effective_user=NS(id=user),effective_chat=NS(type='private'),callback_query=q)
        await self.consume(self.confirm,u);return q
    async def test_known_buttons_order_and_styles(self):
        self.use_known();await self.begin()
        u,m=self.u(text='Preview',mid=44);await self.consume(self.input,u)
        d=self.ctx.user_data[ENV['DRAFT']];p=d['posts']['mr']
        self.assertEqual(p['selected'][:4],['demo','plan300','plan150','offer649'])
        self.assertEqual(p['markup']['inline_keyboard'][1][0]['style'],'success')
        self.assertNotIn('websitebuy',p['selected'])
        self.assertIn('combo750',p['selected'])
        await self.action('yes');self.assertEqual(self.bot.copy_message.call_args.kwargs['chat_id'],T)
    async def test_customize_toggle_rename_order_colour(self):
        self.use_known();await self.begin();u,m=self.u(text='Preview',mid=44);await self.consume(self.input,u)
        d=self.ctx.user_data[ENV['DRAFT']];p=d['posts']['mr'];old=d['token']
        await self.action('edit');await self.action('all');i=list(d['cat']).index('plan300')
        await self.action('f'+str(i));await self.action('down');await self.action('c_blue');await self.action('rename')
        self.assertEqual(d['stage'],'rename')
        u,m=self.u('My short plan',reply=NS(message_id=99));await self.consume(self.input,u)
        self.assertEqual(p['labels']['plan300'],'My short plan')
        self.assertEqual(p['styles']['plan300'],'blue')
        self.assertNotEqual(p['selected'][1],'plan300')
        await self.action('edit');i=list(d['cat']).index('websitebuy');await self.action('t'+str(i));await self.action('preview')
        self.assertNotIn('websitebuy',p['selected'])
        await self.action('yes',token=old);self.assertEqual(self.bot.copy_message.call_count,1)
        await self.action('yes');self.assertEqual(self.bot.copy_message.call_count,2)
        kb=self.bot.copy_message.call_args.kwargs['reply_markup']
        chosen=[b for row in kb.inline_keyboard for b in row if b.url.endswith('start=plan300')][0]
        self.assertEqual((chosen.text,chosen.style),('My short plan','primary'))
    async def test_both_separate_captions_and_confirmations(self):
        self.use_known();h=-1009876543210;os.environ['HINDI_SUB_GROUP_ID']=str(h)
        self.bot.copy_message.side_effect=[NS(message_id=x) for x in (101,102,201,202)]
        await self.begin();await self.action('dest_both')
        u,m=self.u(text='Marathi caption',mid=44);await self.consume(self.input,u)
        await self.action('yes');self.assertEqual(self.bot.copy_message.call_count,1)
        u,m=self.u(text='Hindi caption',mid=55);await self.consume(self.input,u)
        self.assertEqual(self.bot.copy_message.call_count,2)
        d=self.ctx.user_data[ENV['DRAFT']];self.assertEqual(d['approved'],['mr'])
        self.assertIn('पूरा',d['posts']['hi']['markup']['inline_keyboard'][0][0]['text'])
        await self.action('yes');self.assertEqual(self.bot.copy_message.call_count,4)
        calls=self.bot.copy_message.call_args_list
        self.assertEqual([(c.kwargs['chat_id'],c.kwargs['message_id']) for c in calls[-2:]],[(T,44),(h,55)])
        self.assertNotIn(ENV['DRAFT'],self.ctx.user_data)
    async def test_hindi_failure_no_duplicate_marathi(self):
        self.use_known();h=-1009876543210;os.environ['HINDI_SUB_GROUP_ID']=str(h)
        self.bot.copy_message.side_effect=[NS(message_id=x) for x in (101,102,201)]+[Forbidden()]
        await self.begin();await self.action('dest_both')
        u,m=self.u(text='MR',mid=44);await self.consume(self.input,u);await self.action('yes')
        u,m=self.u(text='HI',mid=55);await self.consume(self.input,u);d=self.ctx.user_data[ENV['DRAFT']];token=d['token']
        q=await self.action('yes');self.assertNotIn(ENV['DRAFT'],self.ctx.user_data)
        self.assertIn('Marathi: message #201',q.message.reply_text.call_args.args[0]);self.assertEqual(self.bot.copy_message.call_count,4)
        q.data='pvp26:yes:'+token
        await self.consume(self.confirm,NS(effective_user=NS(id=123),effective_chat=NS(type='private'),callback_query=q))
        self.assertEqual(self.bot.copy_message.call_count,4)
    async def test_destination_changed_before_confirm(self):
        await self.preview();os.environ['SUB_GROUP_ID']='-1009876543210';await self.action('yes')
        self.assertEqual(self.bot.copy_message.call_count,1)
    async def test_nonadmin_cannot_publish(self):
        await self.preview();await self.action('yes',user=456);self.assertEqual(self.bot.copy_message.call_count,1)
    def test_saved_template_keeps_no_secret_or_urls(self):
        self.use_known();cat=studio.catalogue(ENV['post_keyboard'](lambda:Markup(self.rows),140))
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'templates.json'
            studio.save_template(123,'mr',['demo','plan300'],{'plan300':'Custom 300'},{'plan300':'blue'},path)
            self.assertNotIn('https://',path.read_text());self.assertNotIn(S,path.read_text())
            self.assertEqual(studio.load_template(123,'mr',cat,path),(['demo','plan300'],{'plan300':'Custom 300'},{'plan300':'blue'}))
            with self.assertRaises(ValueError):studio.load_template(123,'hi',cat,path)
    def test_bad_hindi_target(self):
        for dest in (str(T),str(G),'abc','0'):
            with patch.dict(os.environ,{'HINDI_SUB_GROUP_ID':dest}):
                with self.assertRaises(ValueError):studio.target_config(T,G)
    def test_public_menu_preserves_links_and_full_rows(self):
        self.use_known()
        host={'_channel_menu_url':lambda k:'https://t.me/MainExampleBot?start='+k,'_monthly_payment_link':lambda p:'https://pay.example/'+str(p)}
        ui=membership.Interface(host,None,None,'test',{}, {}, {}, {})
        self.rows.append([Button('Other',url='https://example.org')]);self.rows.append([Button('Pay',url='https://pay.example/300')])
        with patch.dict(sys.modules,{'telegram':telegram_fake}): kb=ui.public_keyboard(Markup(self.rows))
        urls=[b.url for row in kb.inline_keyboard for b in row]
        self.assertEqual(urls[0],host['_channel_menu_url']('plan300'))
        self.assertNotIn('https://pay.example/300',urls);self.assertIn('https://example.org',urls)
        self.assertEqual(len(urls),len(set(urls)))
        for row in kb.inline_keyboard:
            if any(studio.payload_key(b.url) in studio.PLAN_KEYS for b in row):self.assertEqual(len(row),1)
    def test_upgrade_optional_and_original_checkout_retained(self):
        ui=membership.Interface({},None,None,'test',{}, {}, {}, {})
        ui.eligible=lambda u,p:p in ('150','300')
        state={'plan':'150','token':'012345678901'}
        with patch.dict(sys.modules,{'telegram':telegram_fake}):
            kb=ui.selection_keyboard(123,state,membership.LOCALES['en'],offer=True)
            normal=ui.selection_keyboard(123,state,membership.LOCALES['en'])
        actions=[b.callback_data for row in kb.inline_keyboard for b in row]
        self.assertIn('plan_v38_buy_012345678901',actions);self.assertIn('plan_v38_pick_300',actions)
        self.assertNotIn('plan_v38_pick_300',[b.callback_data for r in normal.inline_keyboard for b in r])
        ui.eligible=lambda u,p:p=='150'
        with patch.dict(sys.modules,{'telegram':telegram_fake}): kb=ui.selection_keyboard(123,state,membership.LOCALES['en'],offer=True)
        self.assertNotIn('plan_v38_pick_300',[b.callback_data for r in kb.inline_keyboard for b in r])

class Installer(unittest.TestCase):
    SOURCE='''def is_admin(update): return True\ndef _sg_post_keyboard(): pass\ndef main():\n    app = object()\n    from old_main_demo_link import install_simple_demo_link\n    install_simple_demo_link(\n        app, subgroup_keyboard_factory=_sg_post_keyboard,\n    )\n    install_main_bot_bridge(app)\n    install_special_group_access(app, db_provider=db, main_admin_id=ADMIN_CHAT_ID)\n    app.run_polling(allowed_updates=Update.ALL_TYPES)\n'''
    def test_preserve_and_check(self):
        fixed=integrate(self.SOURCE)
        self.assertTrue(verify(fixed));self.assertEqual(integrate(fixed),fixed)
        self.assertNotIn('install_simple_demo_link',fixed)
        self.assertIn('    install_main_bot_bridge(app)\n',fixed)
        self.assertIn('    install_special_group_access(app, db_provider=db, main_admin_id=ADMIN_CHAT_ID)\n',fixed)
    def test_actual_entrypoint_registration(self):
        self.assertTrue(verify((ROOT/'final_demo_bot_group_v9_final_railway.py').read_text(encoding='utf-8-sig')))
    def test_guard_missing_and_unsupported(self):
        with self.assertRaises(ValueError):verify(self.SOURCE)
        with self.assertRaises(ValueError):integrate(self.SOURCE.replace('_sg_post_keyboard','unknown_factory'))

if __name__=='__main__':unittest.main()
