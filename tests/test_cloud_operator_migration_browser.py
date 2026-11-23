"""运营端固定使用新地址，仅恢复已加密保存的登录令牌。"""
import json
import threading
import unittest
from http.server import ThreadingHTTPServer
from tests.test_cloud_operator_layout import Handler, responses, sync_playwright


class OperatorMigrationTest(unittest.TestCase):
    def test_saved_server_preference_is_ignored_but_session_is_preserved(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(channel="msedge", headless=True)
                page = browser.new_page()
                fixture = json.dumps(responses, ensure_ascii=False)
                page.add_init_script("""localStorage.setItem('operator-server-url','https://115.231.35.105:8443');
window.__calls=[];window.__TAURI__={core:{invoke:async(name,args={})=>{
 window.__calls.push({name,args});
 if(name==='operator_get_close_behavior')return 'tray';
 if(name==='operator_load_session')return {base_url:'https://115.231.35.105:8443',refresh_token:'old-saved-refresh'};
 if(name==='operator_http')return {status:200,body:("""+fixture+""")[args.path]||("""+fixture+""")[args.path.split('?')[0]]||{}};
 return null;
}}};""")
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.goto(f"http://127.0.0.1:{server.server_port}/")
                page.locator('#main[data-page="revenue"]').wait_for()
                page.locator('.rev-metrics').wait_for()
                self.assertEqual(page.locator('#dock [data-page=overview]').count(),0)
                calls = page.evaluate("window.__calls")
                http = [row["args"] for row in calls if row["name"] == "operator_http"]
                self.assertTrue(http)
                self.assertTrue(all(row["baseUrl"] == "https://129.204.32.182:8443" for row in http))
                first = http[0]
                self.assertEqual(first["path"], "/auth/refresh")
                self.assertEqual(json.loads(first["body"])["refresh_token"], "old-saved-refresh")
                saved = [row["args"] for row in calls if row["name"] == "operator_save_session"]
                self.assertEqual(saved[-1], {"baseUrl": "https://129.204.32.182:8443", "refreshToken": "refresh"})
                self.assertEqual(page.evaluate("localStorage.getItem('operator-server-url')"), "https://115.231.35.105:8443")
                self.assertEqual(errors, [])
                browser.close()
        finally:
            server.shutdown()
            server.server_close()
