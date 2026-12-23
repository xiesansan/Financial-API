"""Loopback portal tests. All local settings, keys and balances are isolated."""
import http.client
import json
import os
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from watch_alerts import reopen
from watch_alerts.portal import Console, LocalServer, main, open_browser, portal_handler
from watch_alerts.settings import Settings
from watch_alerts.store import Store


class PortalTest(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {"HITHINK_FINANCE_API_KEY": "fixture-key"}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        db = Store(":memory:")
        self.addCleanup(db.conn.close)
        self.settings = Settings(Path(":memory:"))
        self.console = Console(self.settings)
        self.server = LocalServer(("127.0.0.1", 0), portal_handler(db, "portal-session", self.console))
        self.addCleanup(self.server.server_close)
        thread = threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        self.addCleanup(self.server.shutdown)

    def request(self, data=None, path="/command", **headers):
        client = http.client.HTTPConnection(*self.server.server_address, timeout=3)
        try:
            client.request("GET" if data is None else "POST", path,
                           json.dumps(data) if data is not None else None,
                           {"Authorization": "Bearer portal-session", **headers})
            r = client.getresponse()
            return r.status, r.read().decode()
        finally:
            client.close()

    def test_static_allowlist_auth_origin_and_redaction(self):
        for path in ["/", "/portal.css", "/portal.js"]:
            self.assertEqual(self.request(path=path)[0], 200)
        self.assertEqual(self.request(path="/../store.py")[0], 404)
        req = {"action": "settings"}
        self.assertEqual(self.request(req, Authorization="")[0], 401)
        self.assertEqual(self.request(req, Origin="https://example.org")[0], 403)
        self.assertEqual(self.request(req, Host="localhost")[0], 403)
        status, body = self.request(req)
        self.assertEqual(status, 200)
        self.assertNotIn("fixture-key", body)
        self.assertTrue(json.loads(body)["configured"]["HITHINK_FINANCE_API_KEY"])
        self.assertEqual(json.loads(body)["fields"]["WATCH_QPS"], "5")
        self.assertEqual(json.loads(body)["fields"]["WATCH_DAILY_CALLS"], "10000")

    def test_validation_and_reloading(self):
        req = {"action": "save_settings", "version": self.console.version}
        for change in ({"WATCH_AI": True}, {"WATCH_DAILY_CALLS": "-3"}, {"WATCH_DAILY_CALLS": "10001"},
                       {"WATCH_QPS": "6"}, {"WATCH_QPS": "0"},
                       {"WATCH_DING": True}, {"PATH": "untrusted"}, {"WATCH_LIVE": "yes"}):
            self.assertEqual(self.request(dict(req, values=change))[0], 400)
        self.assertFalse(self.console.reload.is_set())
        with patch("watch_alerts.settings.protect", return_value=b"fixture-blob"):
            status, body = self.request(dict(req, values={
                "DEEPSEEK_API_KEY": "sample-secret", "WATCH_AI": True, "WATCH_LIVE": False}))
            self.assertTrue(self.console.reload.is_set())
            self.assertEqual(status, 200)
            self.assertNotIn("sample-secret", body)
            self.settings.save({"DEEPSEEK_API_KEY": "", "WATCH_MONTHLY_YUAN": "4.25",
                                "WATCH_DAILY_CALLS": "1500", "WATCH_QPS": "2"})
        self.assertNotIn("sample-secret", str(self.settings.public()))
        self.settings.apply()
        self.assertEqual(os.environ["DEEPSEEK_API_KEY"], "sample-secret")
        self.assertEqual(os.environ["WATCH_MONTHLY_YUAN"], "4.25")
        self.assertEqual(os.environ["WATCH_DAILY_CALLS"], "1500")
        self.assertEqual(os.environ["WATCH_QPS"], "2")

    def test_memory_settings_do_not_access_a_literal_file(self):
        with patch.object(Path, "exists", return_value=True) as exists, \
                patch.object(Path, "touch") as touch, patch.object(Path, "chmod") as chmod, \
                patch("watch_alerts.settings.protect", return_value=b"fixture"):
            settings = Settings(Path(":memory:"))
            settings.save({"WATCH_QPS": "2"})
        exists.assert_not_called()
        touch.assert_not_called()
        chmod.assert_not_called()
        self.assertEqual(settings.saved["WATCH_QPS"], "2")

    def test_dashboard(self):
        self.assertFalse(self.console.opened.is_set())
        self.request({"action": "dashboard"}, Authorization="")
        self.assertFalse(self.console.opened.is_set())
        self.request({"action": "watch", "symbol": "000001.SZ", "target": 12})
        status, body = self.request({"action": "dashboard"})
        self.assertEqual(status, 200)
        self.assertTrue(self.console.opened.is_set())
        state = json.loads(body)
        self.assertEqual(state["watch"]["000001.SZ"]["target"], 1200)
        self.assertIsNone(state["quotes"]["000001.SZ"])
        self.assertEqual(state["portfolio"]["version"], 0)

    def test_port_is_exclusive_and_original_session_stays_valid(self):
        with self.assertRaises(OSError):
            with LocalServer(self.server.server_address, None):
                self.fail("second server was allowed to bind the same port")
        self.assertEqual(self.request({"action": "dashboard"})[0], 200)

    def test_reopen_skips_second_ledger_and_workers(self):
        with patch.dict(os.environ, WATCH_PORTAL_TOKEN="second-session"), patch(
                "sys.argv", ["start.py"]), patch.object(reopen, "request", return_value=True) as request, patch(
                "watch_alerts.portal.Store") as store, patch("watch_alerts.portal.start_workers") as workers, patch(
                "builtins.print") as output:
            self.assertEqual(main(), 0)
        request.assert_called_once_with(8765, Path("data/watch-alerts.sqlite3"))
        store.assert_not_called()
        workers.assert_not_called()
        self.assertNotIn("second-session", str(output.call_args_list))

    @unittest.skipUnless(os.name == "nt", "Windows desktop event")
    def test_reopen_only_same_port_and_database(self):
        port = self.server.server_port
        stop, opened = threading.Event(), threading.Event()
        worker = reopen.listen(port, Path("first.sqlite3"), stop, opened.set)
        try:
            self.assertFalse(reopen.request(port, Path("other.sqlite3")))
            self.assertFalse(reopen.request(port + 1, Path("first.sqlite3")))
            self.assertTrue(reopen.request(port, Path("first.sqlite3").absolute()))
            self.assertTrue(opened.wait(2))
        finally:
            stop.set()
            worker.join(2)
        self.assertFalse(reopen.request(port, Path("first.sqlite3")))

    def test_browser_fallback_only_if_dashboard_never_loaded(self):
        opened = Mock()
        opened.wait.side_effect = [True, False, True]
        link = "http://127.0.0.1:8765/#test"
        with patch("watch_alerts.portal.sys.platform", "win32"), patch.dict(
                os.environ, {"ProgramFiles(x86)": "programs"}), patch.object(
                Path, "is_file", return_value=True), patch(
                "watch_alerts.portal.webbrowser.open_new_tab", return_value=True), patch(
                "watch_alerts.portal.subprocess.Popen") as launch:
            open_browser(link, opened)
            launch.assert_not_called()
            open_browser(link, opened)
            self.assertEqual(launch.call_count, 1)
            self.assertEqual(launch.call_args.args[0][-2:], ["--new-window", link])
