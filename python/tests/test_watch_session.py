"""Exercise the UI stop conditions with in-memory substitutes only."""
import importlib.util
import os
import sys
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock, patch

spec = importlib.util.spec_from_file_location("fuyi_session", Path(__file__).parents[1]/"tools/fuyi/session.py")
session = importlib.util.module_from_spec(spec)
with patch.dict(sys.modules, {"resource":Mock(),"fcntl":Mock()}):
    spec.loader.exec_module(session)


class ToolbarTests(TestCase):
    def setUp(self):
        adapter = importlib.util.spec_from_file_location("fy", Path(spec.origin).with_name("fy.py"))
        self.fy = importlib.util.module_from_spec(adapter)
        with patch.dict(sys.modules, {"fcntl": Mock(), "PIL": Mock(), "openpyxl": Mock()}), \
                patch.dict(os.environ), patch.object(sys, "path", sys.path.copy()), \
                patch.object(os, "getuid", return_value=1000, create=True):
            adapter.loader.exec_module(self.fy)
        self.fy.time = Mock()
        self.fy.client = Mock()
        self.fy.x = Mock(side_effect=["", "123", "Position: 0,0 (screen: 0)", "Geometry: 1067x800"])

    def test_compact_toolbar_with_verified_footer(self):
        self.fy.match = Mock(side_effect=["fb2669259e1ab8d31654", "e1ea34a9f1bfc710339d"])
        self.assertEqual(self.fy.page(), 436)
        self.fy.client.assert_called_once_with("123")

    def test_standard_toolbar(self):
        self.fy.match = Mock(side_effect=["other", "e1b599d2c9e1f2a7d1f5"])
        self.assertEqual(self.fy.page(), 502)

    def test_live_toolbar_footer(self):
        self.fy.match = Mock(side_effect=["fb2669259e1ab8d31654", "c4ae350d8a2043ec8fee"])
        self.assertEqual(self.fy.page(),436)

    def test_disputed_totals_never_expose_amounts(self):
        start=1700000000
        self.fy.time.time.return_value=start
        self.fy.digest=Mock(return_value="dcb5da7f6ea25b8b36af")
        sheet=[[],[],["","123"],["","2023-11-15 06:13:20"],[],
               ["",0,0,0,1000,1000],[],[],["600000","example",100,10,10,5,1000],["",0,0,0,0,"持仓合计",0]]
        self.fy.rows=Mock(return_value=sheet)
        sheet[-1][6]=1000
        self.assertEqual(self.fy.parse(None,start)["market"],"1000")
        sheet[-1][6]=991
        result=self.fy.parse(None,start)
        self.assertTrue(result["quantity_only"])
        self.assertNotIn("market",result)
        self.assertEqual(set(result["positions"][0]),{"code","name","shares","available"})
        sheet[-1][6]=990
        self.assertRaises(ValueError,self.fy.parse,None,start)
        sheet[-1][6]=1000
        sheet.append(["",0,0,0,0,"合计(含今日清仓)",""])
        self.assertEqual(self.fy.parse(None,start)["market"],"1000")
        sheet[-1][5]="other"
        self.assertRaises(ValueError,self.fy.parse,None,start)

    def test_unknown_footer_stops_compact_export(self):
        self.fy.match = Mock(side_effect=["fb2669259e1ab8d31654", "unknown", "unknown"])
        with self.assertRaises(ValueError):
            self.fy.page()
        self.assertFalse(any("click" in c.args for c in self.fy.x.call_args_list))


class SessionTests(TestCase):
    def setUp(self):
        self.fy=Mock()

    def test_cash_identity_and_cost_confirmed_independently(self):
        def facts(cash,assets,cost):
            sheet=[[]]*5+[["",cash,0,0,assets,"1000"]]
            return session.independent_fields(sheet,[["600000","example",10,0,100,cost]])
        first=facts("150","1150","10")
        for second, funds, cost in [(first,True,True),(facts("150","1151","10"),False,True),
                                    (facts("151","1151","11"),False,False),
                                    (facts("150","1150","11"),True,False)]:
            result=dict(positions=[dict(code="600000")])
            session.confirm_fields(result,[first,second])
            self.assertEqual("confirmed_cash" in result,funds)
            self.assertEqual("confirmed_cost" in result["positions"][0],cost)

    def test_two_distinct_matching_exports_for_quantity_only(self):
        self.fy.rt.glob.return_value=[]
        def sample(second=1,shares=100):
            return dict(asof=f"2026-12-25 09:30:{second:02}",quantity_only=True,
                        positions=[dict(code="600000",name="example",shares=shares,available=10)])
        self.fy.query.side_effect=[sample(),sample(8)]
        self.assertEqual(session.run(self.fy,{})["confirmed_from"],sample()["asof"])
        for second in [sample(),sample(9,90)]:
            self.fy.query.side_effect=[sample(),second]
            self.assertRaises(ValueError,session.run,self.fy,{})
        self.fy.query.side_effect=[sample(),session.message("settlement")]
        self.assertEqual(session.run(self.fy,{})["status"],"settlement")

    def test_partial_exports_pass_only_verified_fields_to_service(self):
        fy=self.fy
        fy.rt.glob.return_value=[]
        fy.query.side_effect=lambda:fy.parse(Mock(),1)
        fy.parse.side_effect=[dict(asof=f"2026-12-25 09:30:{s:02}",quantity_only=True,
                                   positions=[dict(code="600000",name="example",shares=100,available=60)])
                              for s in (1,9)]
        fy.rows.side_effect=[[[]]*5+[["",100,0,0,m+100,m]] for m in (1000,1001)]
        fy.position_rows.return_value=[["600000","example",100,60,"10.02","9.45"]+[None]*12+["沪A"]]
        result=session.run(fy,{})
        self.assertEqual(result["confirmed_cash"],"100")
        row=result["positions"][0]
        self.assertEqual((row["symbol"],row["confirmed_cost"]),("600000.SH","9.45"))
        self.assertNotIn("assets",result)
        self.assertNotIn("price",row)

    def test_no_click_when_settling(self):
        self.fy.match.return_value=session.CLEARING
        self.assertEqual(session.run(self.fy,{"unlock":True})["status"],"settlement")
        self.fy.x.assert_not_called()
        self.fy.query.assert_not_called()

    def test_credentials_not_used_on_wrong_dialog(self):
        self.fy.match.return_value=session.LOCK_BAR
        self.fy.x.side_effect=["5\n6","6","Geometry: 1x1"]
        with patch.object(session.subprocess,"run") as send:
            self.assertEqual(session.run(self.fy,{"unlock":True})["status"],"auth")
            send.assert_not_called()
        self.fy.query.assert_not_called()

    def test_auth_opt_out(self):
        self.fy.match.return_value=session.LOCK_BAR
        self.assertEqual(session.run(self.fy,{})["status"],"auth")
        self.fy.x.assert_not_called()

    def test_no_retries_after_password_submission(self):
        gate=Mock()
        gate.exists.return_value=True
        gate.read_text.return_value="pending"
        self.assertFalse(session.unlock(self.fy,gate))
        self.fy.x.assert_not_called()

    def test_unknown_page_stops_before_query(self):
        self.fy.page.side_effect=ValueError
        self.assertEqual(session.run(self.fy,{})["status"],"auth")
        self.fy.query.assert_not_called()

    def test_no_automatic_signin_on_ambiguous_window(self):
        gate=Mock()
        gate.exists.return_value=False
        self.fy.match.return_value="unknown"
        session.login(self.fy,gate,False)
        self.fy.x.assert_not_called()
        self.fy.x.side_effect=["1","wrong geometry"]
        with patch.object(session,"credentials") as secret:
            self.assertRaises(ValueError,session.login,self.fy,gate,True)
            secret.assert_not_called()
        gate.write_text.assert_not_called()

    def test_login_once_and_no_secrets_on_command_line(self):
        gate=Mock()
        gate.exists.return_value=False
        self.fy.libs=Path("runtime")
        self.fy.match.side_effect=["startup","c2505768f64452e9fe8b","da8bd87b411e3e939939",
                                   "0b2857826ab4d6844b21","8262bda9c4b8a7311c2e","0b2857826ab4d6844b21"]
        with patch.object(session,"login_box",return_value="1"), patch.object(session.time,"sleep"), \
                patch.object(session,"credentials",return_value=("exampleID","examplePW")), \
                patch.object(session.subprocess,"run") as send:
            session.login(self.fy,gate,True)
            self.assertEqual(send.call_count,2)
            self.assertNotIn("examplePW",str(send.call_args.args))
            gate.write_text.assert_called_once_with("pending")
            gate.exists.return_value=True
            gate.read_text.return_value="pending"
            session.login(self.fy,gate,True)
            self.assertEqual(send.call_count,2)

    def test_export_ownership_and_market_suffix(self):
        fy=self.fy
        fy.rt.glob.return_value=[]
        path=Mock()
        path.parent=fy.rt
        path.name="verify.xlsx"
        path.is_symlink.return_value=False
        fy.position_rows.return_value=[["600000"]+[None]*17+["沪A"],["000001"]+[None]*17+["深A"]]
        fy.query.side_effect=lambda:fy.parse(path,1)
        fy.parse.side_effect=lambda *args:{"positions":[{"code":"600000","shares":100},{"code":"000001","shares":0}]}
        result=session.run(fy,{"cleanup":True})
        self.assertEqual(len(result["positions"]),1)
        self.assertEqual(result["positions"][0]["symbol"],"600000.SH")
        path.unlink.assert_not_called()
        path.name="1"*20+".xlsx"
        path.stat.return_value.st_uid=77
        with patch.object(session.os,"getuid",return_value=77,create=True):
            session.run(fy,{"cleanup":True})
        path.unlink.assert_called_once()
