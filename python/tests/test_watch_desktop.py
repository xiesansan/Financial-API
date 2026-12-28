"""Local-only checks for the SSH read-only strategy window."""
import json
from unittest import TestCase
from unittest.mock import Mock, patch
from tools.strategy_desktop import Desktop, stream
from watch_alerts.strategy_view import Viewer


class DesktopTest(TestCase):
    req = {"action": "strategy_status"}
    data = {"time": "2026-12-26T12:00:00+08:00", "registry": []}

    def test_incomplete_stale_and_disconnected(self):
        viewer = Desktop()
        for cmd in ("settings", "dashboard", "save_settings", "fuyi_positions"):
            with self.assertRaises(ValueError):
                viewer.command(None, {"action": cmd})
        with self.assertRaises(ValueError):
            viewer.command(None, self.req)
        with self.assertRaises(ValueError):
            viewer.accept(b'["bad"]')
        with patch("tools.strategy_desktop.time.monotonic", side_effect=[0, 17, 26]):
            viewer.accept(json.dumps(self.data))
            self.assertEqual(viewer.command(None, self.req), self.data)
            with self.assertRaises(ValueError):
                viewer.command(None, self.req)
        viewer.disconnected.set()
        with self.assertRaises(ValueError):
            viewer.command(None, self.req)
        with self.assertRaisesRegex(ValueError,"Windows SSH"):
            viewer.command(None,{"action":"strategy_connect"})
        self.assertTrue(viewer.retry.is_set())

    @patch("watch_alerts.strategy_view.subprocess.run")
    def test_reconnect_uses_only_fixed_host_and_identity(self, run):
        reader = Viewer("nas", "local-identity")
        run.return_value = Mock(returncode=0, stdout=json.dumps(self.data).encode())
        for action in ("strategy_connect","strategy_status"):
            self.assertEqual(reader.command(None,{"action":action}), self.data)
        self.assertEqual(run.call_count, 2)
        args=run.call_args.args[0]
        self.assertEqual(args[-3:],["--","nas","watch-portal-snapshot"])
        for value in ("BatchMode=yes","StrictHostKeyChecking=yes","IdentitiesOnly=yes",
                      "IdentityAgent=none","ClearAllForwardings=yes","local-identity"):
            self.assertIn(value,args)
        with self.assertRaises(ValueError):
            reader.command(None,{"action":"strategy_connect","host":"other"})
        self.assertEqual(run.call_count,2)

    @patch("watch_alerts.strategy_view.subprocess.run")
    def test_failure_does_not_expose_ssh_stderr(self, run):
        reader=Viewer("nas","local-identity")
        for reason,label in [(b"Host key verification failed","主机身份"),
                             (b"Permission denied","认证"), (b"Connection timed out","局域网")]:
            run.return_value=Mock(returncode=255, stderr=reason+b" private detail")
            with self.assertRaisesRegex(ValueError,label) as error:
                reader.command(None,self.req)
            self.assertNotIn("private",str(error.exception))

    @patch("tools.strategy_desktop.subprocess.Popen")
    def test_session_and_restrictions(self, popen):
        process = popen.return_value.__enter__.return_value
        process.stdout = [json.dumps(self.data).encode()] * 2
        viewer = Desktop()
        ready = Mock()
        stream("trusted-nas", viewer, ready)
        self.assertTrue(viewer.disconnected.is_set())
        ready.assert_called_once()
        self.assertNotIn("stdin", popen.call_args.kwargs)
        cmd = popen.call_args.args[0]
        for option in ("StrictHostKeyChecking=yes", "ForwardAgent=no", "ClearAllForwardings=yes"):
            self.assertIn(option, cmd)
        self.assertIn("strategy_view --snapshot", cmd[-1])
        self.assertNotIn("password", " ".join(cmd))
