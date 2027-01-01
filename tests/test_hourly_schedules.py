"""Offline registration checks. No Telegram login or cloud connection required."""
import ast
import os
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import MagicMock, Mock, patch

from channel_membership_admin import ChannelAudit


class HourlySchedules(TestCase):
    def verify_hourly(self, call, name, minute):
        self.assertEqual(call.kwargs['name'], name)
        opts=call.kwargs['job_kwargs']
        self.assertEqual((opts['trigger'],opts['hour'],opts['minute'],opts['second'],opts['timezone']),
                         ('cron','*',minute,0,'Asia/Kolkata'))
        self.assertEqual(opts['id'],name)
        self.assertEqual(opts['max_instances'],1)
        self.assertTrue(opts['replace_existing'])
        self.assertTrue(opts['coalesce'])
        self.assertTrue(0 < opts['misfire_grace_time'] < 3600)

    def channels(self, enabled):
        app=NS(job_queue=Mock(),add_handler=Mock())
        ext=MagicMock()
        with patch.dict(os.environ,{'BACKUP_AUDIT_ENABLED':enabled,'BACKUP_AUDIT_INTERVAL_SECONDS':'180'}), \
                patch.dict('sys.modules',{'telegram':NS(ext=ext),'telegram.ext':ext}):
            audit=ChannelAudit(Mock(), -1001, -1002, 1)
            audit.left_group_notice=Mock()
            audit.install(app)
        return app.job_queue, audit

    def test_main_backup_hourly_even_with_legacy_180_seconds(self):
        jobs,audit=self.channels('1')
        jobs.run_repeating.assert_not_called()
        jobs.run_once.assert_not_called()
        jobs.run_custom.assert_called_once()
        call=jobs.run_custom.call_args
        self.verify_hourly(call,'main_backup_membership_audit',15)
        self.assertEqual(call.args[0],audit.tick)

    def test_disabled_main_backup_stays_disabled(self):
        jobs,_=self.channels('0')
        jobs.run_custom.assert_not_called()
        jobs.run_repeating.assert_not_called()

    @classmethod
    def setUpClass(cls):
        source=Path(__file__).resolve().parents[1]/'final_demo_bot_group_v9_final_railway.py'
        tree=ast.parse(source.read_text(encoding='utf-8'))
        cls.calls=[node for node in ast.walk(tree) if isinstance(node,ast.Call)
                   and isinstance(node.func,ast.Attribute) and node.func.attr.startswith('run_')
                   and node.args and isinstance(node.args[0],ast.Name)
                   and node.args[0].id=='lifetime_cloud_sync_job']

    def test_cloud_sync_unique_hourly_schedule(self):
        schedules=[call for call in self.calls if call.func.attr!='run_once']
        self.assertEqual(len(schedules),1)
        call=schedules[0]
        self.assertEqual(call.func.attr,'run_custom')
        kwargs={kw.arg:ast.literal_eval(kw.value) for kw in call.keywords}
        self.verify_hourly(NS(kwargs=kwargs),'lifetime_cloud_mirror',5)

    def test_payment_and_access_immediate_sync_remains(self):
        immediate=[call for call in self.calls if call.func.attr=='run_once']
        self.assertEqual(len(immediate),5)
        names=set()
        for call in immediate:
            kw={kw.arg:kw.value for kw in call.keywords}
            self.assertEqual(ast.literal_eval(kw['when']),1)
            names.add(kw['name'].values[0].value)
        self.assertEqual(names,{'lifetime_cloud_after_approve_','lifetime_cloud_after_reject_',
                                'lifetime_cloud_manual_grant_','lifetime_cloud_manual_revoke_',
                                'web_lifetime_payment_sync_'})
