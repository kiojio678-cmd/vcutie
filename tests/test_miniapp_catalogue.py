import ast
import io
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from wsgiref.util import setup_testing_defaults
from wsgiref.validate import validator
from hashlib import sha256
from base64 import b64encode
import re
from miniapp_catalogue import CatalogueMiddleware, install, HTML_FILE
from install_miniapp_v39_1 import patch_source, BLOCK

class TestCatalogue(unittest.TestCase):
    def setUp(self):
        self.calls=[]
        def old(env, start):
            self.calls.append(env['PATH_INFO'])
            start('302 Found',[('Location','/login'),('Content-Type','text/plain'),('Content-Length','0')])
            return [b'']
        self.host=SimpleNamespace(wsgi_app=old)
        self.assertTrue(install(self.host))

    def request(self, path, method='GET', query=''):
        env={};setup_testing_defaults(env)
        env.update(PATH_INFO=path,REQUEST_METHOD=method,QUERY_STRING=query,
                   HTTP_COOKIE='session=fake-test-cookie')
        result={}
        def start(status,headers,exc_info=None):
            result.update(status=status,headers=dict(headers))
        it=validator(self.host.wsgi_app)(env,start)
        try: result['body']=b''.join(it)
        finally: it.close()
        return result

    def test_catalogue(self):
        r=self.request('/miniapp');self.assertEqual(r['status'],'200 OK')
        self.assertEqual(r['body'],HTML_FILE.read_bytes()); self.assertEqual(self.calls,[])

    def test_trailing_slash(self):
        self.assertEqual(self.request('/miniapp/')['status'],'200 OK')

    def test_head(self):
        r=self.request('/miniapp','HEAD');self.assertEqual(r['body'],b'');self.assertEqual(int(r['headers']['Content-Length']),HTML_FILE.stat().st_size)

    def test_post_denied(self):
        r=self.request('/miniapp','POST');self.assertTrue(r['status'].startswith('405')); self.assertEqual(r['headers']['Allow'],'GET, HEAD')

    def test_admin_routes_unmodified(self):
        for path in ('/','/login','/healthz','/admin','/user','/portal','/miniapp/other','/miniappx','/static/admin.js'):
            self.assertEqual(self.request(path)['headers']['Location'],'/login')
        self.assertEqual(len(self.calls),9)

    def test_security_headers(self):
        h=self.request('/miniapp')['headers']; self.assertNotIn('Set-Cookie',h);self.assertNotIn('X-Frame-Options',h)
        self.assertEqual(h['Referrer-Policy'],'no-referrer');self.assertIn("connect-src 'none'",h['Content-Security-Policy']);self.assertIn("form-action 'none'",h['Content-Security-Policy'])

    def test_query_not_reflected(self):
        r=self.request('/miniapp',query='plan=%3Cscript%3Eunique_test_payload');self.assertNotIn(b'unique_test_payload',r['body'])

    def test_script_hash(self):
        r=self.request('/miniapp');csp=r['headers']['Content-Security-Policy']
        self.assertNotIn("script-src 'unsafe-inline'",csp)
        for s in re.findall(rb'<script\b[^>]*>(.*?)</script\s*>',r['body'],re.S|re.I):
            if s.strip(): self.assertIn(b64encode(sha256(s).digest()).decode(),csp)

    def test_install_idempotent(self):
        before=self.host.wsgi_app;self.assertTrue(install(self.host));self.assertIs(before,self.host.wsgi_app)

    def test_missing_html_preserves_old_app(self):
        old=self.host.wsgi_app.downstream;host=SimpleNamespace(wsgi_app=old)
        with patch('miniapp_catalogue.HTML_FILE',Path('/missing-catalogue-file')):
            with self.assertLogs('miniapp_catalogue',level='ERROR'):
                self.assertFalse(install(host))
        self.assertIs(host.wsgi_app,old)

    def test_installer_preserves_source(self):
        s='from flask import Flask\napp = Flask(__name__)\n# keep existing logic\nif __name__ == "__main__":\n    app.run()\n'
        result=patch_source(s);self.assertEqual(result.replace('\n'+BLOCK,''),s);ast.parse(result);self.assertEqual(patch_source(result),result)

    def test_installer_rejects_unknown_source(self):
        with self.assertRaises(ValueError):patch_source('x = 1\n')

    def test_installer_rejects_partial_marker(self):
        with self.assertRaises(ValueError):patch_source('# V39.1 MINI APP CATALOGUE - BEGIN\n')

if __name__=='__main__':unittest.main()
