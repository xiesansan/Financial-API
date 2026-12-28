"""No external calls. Hand-built cases for the paired-exit replay."""
import contextlib
from datetime import date,timedelta
from io import StringIO
import unittest
from tools import weak_replay as lab


def rows(prices,phase="偏弱"):
    prev={"x":1000}
    for i,px in enumerate(prices):
        op={"x":prev["x"]} if px else {}
        if i==1:
            op={"x":1000}
        current={"x":px} if px else prev
        yield str(date(2024,1,1)+timedelta(days=i)),phase,prev,op,current,{0:"x"} if not i else {}
        prev=current


class WeakReplay(unittest.TestCase):
    def test_confirm_and_relative(self):
        p={"x":[1000]*8+[940,930,950]}
        up=[1000]*10+[1002]
        self.assertEqual(lab.pick(0,10,p,up),"x")
        self.assertIsNone(lab.pick(1,10,p,up))
        p["x"][-1]=1002
        self.assertEqual(lab.pick(1,10,p,up),"x")
        p["x"][-1]=1050
        self.assertEqual(lab.pick(2,10,p,up),"x")
        self.assertIsNone(lab.pick(0,10,p,[1000]*11))
        p["x"][3]=None
        self.assertIsNone(lab.pick(2,10,p,up))

    def test_equal_entries_next_session_different_exits(self):
        data=list(rows([1000,1040,1060,1090,1110,1160,1200,1220,1230]))
        fast,late=[lab.run(data,"偏弱",0,x,1) for x in [False,True]]
        self.assertEqual(fast["fills"][0],late["fills"][0])
        self.assertEqual(fast["fills"][0][0],"2024-01-02")
        self.assertEqual(fast["fills"][1][0],"2024-01-03")
        self.assertEqual(late["fills"][1][0],"2024-01-09")
        self.assertGreater(late["equity"],fast["equity"])
        self.assertEqual(late["withoutBest"],0)
        self.assertEqual(lab.run(data,"偏强",0,True,1)["trades"],0)

    def test_halt_and_locked_exit(self):
        data=list(rows([1000,960,None,864,830]))
        data[3][3]["x"]=864
        a=lab.run(data,"偏弱",0,False,1)
        self.assertEqual(a["missed"],2)
        self.assertEqual(a["fills"][-1][0],"2024-01-05")
        self.assertLess(a["realized"],-375)
        self.assertEqual(a["trades"],1)
        self.assertEqual(a["equity"],150000+a["realized"])

    def test_repeated_loss(self):
        data=[]
        for i in range(4):
            for d,p,prev,op,close,signal in rows([1000,960,950,1000,1000,1000,1000,1000,1000]):
                data.append((d.replace("2024-01",f"2024-0{i+1}"),p,prev,op,close,signal))
        q=lab.run(data,"偏弱",0,False,1)
        self.assertEqual(q["trades"],4)
        self.assertEqual(q["wins"],0)
        self.assertLess(q["withoutBest"],0)
        self.assertGreater(q["drawdown"],1)

    def test_no_future_dependency_and_coverage(self):
        days=[str(date(2022,1,1)+timedelta(days=i)) for i in range(400)]
        idx={d:30000-i*8+18*(i%2) for i,d in enumerate(days)}
        book={"x":{d:(1000,1000 if i%11 else 910) for i,d in enumerate(days)}}
        self.assertEqual(list(lab.feed(days,idx,book))[:80],list(lab.feed(days[:300],idx,book)))
        with contextlib.redirect_stdout(StringIO()):
            report=lab.compare(days,idx,book)
        self.assertEqual(len(report["models"]),18)
        self.assertEqual(sum(report["counts"].values()),179)
        self.assertTrue(all(a["paired"] for a,b in report["models"]))
        self.assertTrue(all(len(b["nav"])==179 for a,b in report["models"]))
