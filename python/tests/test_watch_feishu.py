"""Feishu integration tests. No external credentials, messages or network calls."""
import json
import os
import unittest
from pathlib import Path
from types import SimpleNamespace as Obj
from unittest.mock import Mock, patch

from watch_alerts import delivery, feishu, network
from watch_alerts.__main__ import start_workers
from watch_alerts.portal import Console
from watch_alerts.settings import Settings
from watch_alerts.store import Store, dump, now


APP = {"WATCH_FEISHU": "1", "FEISHU_APP_ID": "cli_demo",
       "FEISHU_APP_SECRET": "fixture-secret", "FEISHU_OPEN_ID": "ou_me"}
AUTH = {"code": 0, "tenant_access_token": "fixture-token", "expire": 7200}
RECEIPT = {"code": 0, "data": {"message_id": "om_1"}}


class FeishuTest(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, dict(APP, HITHINK_FINANCE_API_KEY="fixture"), clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.db = self.store()

    def store(self):
        db = Store(":memory:", notify=True)
        self.addCleanup(db.conn.close)
        return db

    def test_settings_switch_and_secret(self):
        with patch.dict(os.environ, {"HITHINK_FINANCE_API_KEY": "fixture",
                                     "WATCH_DING": "1", "WATCH_STREAM": "1"}, clear=True):
            settings = Settings(Path(":memory:"))
        settings.has_feishu_stream = False
        values = dict(APP, WATCH_FEISHU=True, FEISHU_APP_ID="https://open.feishu.cn/app/cli_demo/event")
        for change in [{"FEISHU_APP_SECRET": ""}, {"FEISHU_OPEN_ID": "oc_group"},
                       {"WATCH_DING": True}, {"WATCH_FEISHU_STREAM": True},
                       {"FEISHU_APP_ID": "https://example.org/app/cli_demo/event"}]:
            with self.assertRaises(ValueError):
                settings.save(values | change)
        with patch("watch_alerts.settings.protect", return_value=b"blob"):
            settings.save(values)
            settings.save({"FEISHU_APP_SECRET": ""})
        cfg = settings.public()
        self.assertNotIn(APP["FEISHU_APP_SECRET"], dump(cfg))
        self.assertTrue(cfg["configured"]["FEISHU_APP_SECRET"])
        self.assertEqual(cfg["fields"]["FEISHU_APP_ID"], "cli_demo")
        self.assertFalse(cfg["fields"]["WATCH_DING"])
        self.assertFalse(cfg["fields"]["WATCH_STREAM"])
        self.assertEqual(settings.saved["FEISHU_APP_SECRET"], APP["FEISHU_APP_SECRET"])

    @patch.object(network, "https")
    def test_private_push_and_token_cache(self, post):
        post.side_effect = [AUTH, RECEIPT, RECEIPT, AUTH, RECEIPT]
        sender = feishu.Sender()
        sender.send("风险线")
        sender.send("简报")
        sender.expires = 0
        sender.send("回复")
        self.assertEqual(post.call_count, 5)
        auth, send = post.call_args_list[:2]
        self.assertEqual(auth.args, ("open.feishu.cn", "/open-apis/auth/v3/tenant_access_token/internal"))
        self.assertEqual(auth.kwargs["body"], {"app_id": "cli_demo", "app_secret": "fixture-secret"})
        self.assertEqual(send.args[:3], ("open.feishu.cn", "/open-apis/im/v1/messages?receive_id_type=open_id",
                                         {"Authorization": "Bearer fixture-token"}))
        self.assertEqual(send.args[3], {"receive_id": "ou_me", "msg_type": "text",
                                        "content": dump({"text": "风险线"})})

    @patch.object(network, "https")
    def test_explicit_portal_test(self, post):
        console = Console(Settings(Path(":memory:")))
        req = {"action": "test_feishu", "version": console.version}
        with self.assertRaises(ValueError):
            console.command(self.db, dict(req, version="stale"))
        self.db.notify = False
        with self.assertRaises(ValueError):
            console.command(self.db, req)
        self.db.notify = True
        self.assertEqual(console.command(self.db, req), {"queued": True})
        post.assert_not_called()
        post.side_effect = [AUTH, RECEIPT]
        delivery.deliver(self.db, feishu.Sender())
        text = json.loads(post.call_args.args[3]["content"])["text"]
        self.assertIn("连接测试", text)
        self.assertNotIn("持仓", text)
        self.assertEqual(self.db.get("health")["feishu"]["status"], "accepted")

    @patch.object(network, "https")
    def test_error_redaction_and_uncertain_receipt(self, post):
        with self.db.tx():
            self.db.alert("风险线", "测试")
        post.side_effect = [{"code": 123, "msg": "secret"}, AUTH, {"code": 0, "data": {}}]
        sender = feishu.Sender()
        delivery.deliver(self.db, sender)
        self.assertEqual(self.db.get("health")["feishu"]["status"], "pending · 飞书错误码 123")
        with self.db.tx():
            self.db.conn.execute("UPDATE alerts SET retry=0")
        delivery.deliver(self.db, sender)
        self.assertEqual(self.db.get("health")["feishu"]["status"], "unknown")
        delivery.deliver(self.db, sender)
        self.assertEqual(post.call_count, 3)

    @patch("watch_alerts.network.http.client.HTTPSConnection")
    def test_http_error_keeps_only_numeric_code(self, connect):
        response = connect.return_value.getresponse.return_value
        response.status = 400
        response.read.return_value = b'{"code":230001,"msg":"fixture-secret"}'
        with self.assertRaises(network.RemoteError) as caught:
            feishu.Sender().send("test")
        self.assertEqual(caught.exception.code, 230001)
        self.assertNotIn("fixture-secret", str(caught.exception))
        connect.return_value.close.assert_called_once()

    @patch.object(network, "https")
    def test_push_only_worker(self, post):
        post.side_effect = [AUTH, RECEIPT]
        with self.db.tx():
            self.db.alert("风险线", "测试")
        # Run the registered worker once, synchronously.
        with patch.object(feishu, "stream") as stream, patch("watch_alerts.__main__.threading.Thread") as worker:
            stop = start_workers(self.db, False)
            stop.set()
            worker.return_value.start.assert_called_once()
            stream.assert_not_called()
            db, task, _ = worker.call_args.kwargs["args"]
            task(db, now())
        self.assertEqual(post.call_args.args[0], "open.feishu.cn")
        self.assertEqual(self.db.get("health")["feishu"]["status"], "accepted")

    def test_single_user_text_only_and_dedup(self):
        def receive(app="cli_demo", user="ou_me", chat="p2p", kind="text", sender="user",
                    content='{"text":"状态"}'):
            data = Obj(sender=Obj(sender_type=sender, sender_id=Obj(open_id=user)),
                       message=Obj(chat_type=chat, message_type=kind, content=content, message_id="om_1"))
            feishu.receive(self.db, Obj(header=Obj(app_id=app), event=data))
        receive(app="cli_other")
        receive(user="ou_other")
        receive(chat="group")
        receive(kind="image")
        receive(sender="app")
        receive(content="broken")
        self.assertIsNone(self.db.conn.execute("SELECT * FROM inbox").fetchone())
        receive()
        receive()
        with patch.object(delivery, "chat", return_value="OK") as chat:
            delivery.process(self.db, now())
            delivery.process(self.db, now())
            chat.assert_called_once_with(self.db, "状态", "fs:om_1")
        self.assertEqual(self.db.conn.execute("SELECT channel FROM alerts").fetchone()[0], "feishu")

    def test_queues_never_cross_recipients_or_platforms(self):
        with self.db.tx():
            self.db.alert("持仓", "私密")
            self.db.conn.execute("INSERT INTO alerts(status) VALUES('pending')")
        self.db.enqueue("fs:1", "持仓")
        for changed in ({"FEISHU_OPEN_ID": "ou_other"}, {"FEISHU_APP_ID": "cli_other"},
                        {"WATCH_FEISHU": "0", "WATCH_DING": "1"}):
            with patch.dict(os.environ, changed):
                other = self.store()
                self.db.conn.backup(other.conn)
                sender = Mock()
                delivery.deliver(other, sender)
                sender.send.assert_not_called()
                other.prepare_delivery()
                for table in ("inbox", "alerts"):
                    rows = other.conn.execute(f"SELECT status FROM {table}").fetchall()
                    self.assertEqual({row[0] for row in rows}, {"expired"})
