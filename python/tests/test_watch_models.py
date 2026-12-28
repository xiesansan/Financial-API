import json
import os
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch,Mock

from watch_alerts import settings,network,model_config as m,strategy_view as view,store


class Models(TestCase):
    def setUp(self):
        env=patch.dict(os.environ,dict(HITHINK_FINANCE_API_KEY="data-sample",USERPROFILE="C:/mock",HOME="/mock"),clear=True)
        env.start()
        self.addCleanup(env.stop)
        path=patch.object(settings,"_active_path",None)
        path.start()
        self.addCleanup(path.stop)
        self.db=store.Store(":memory:")
        self.addCleanup(self.db.conn.close)
        self.p=settings.Settings(Path(":memory:"))

    def save(self,**changes):
        return m.command(dict(action="model_save",revision=self.p.revision,values=changes),self.p)

    def test_no_key_echo_or_implicit_activation(self):
        a=self.save(OPENAI_API_KEY="openai-sample",DEEPSEEK_API_KEY="deepseek-sample")
        self.assertFalse(a["fields"]["WATCH_AI"])
        self.assertTrue(all(a["configured"].values()))
        self.assertNotIn("sample",json.dumps(a))
        self.assertNotIn("HITHINK_FINANCE_API_KEY",json.dumps(a))
        self.assertNotIn("openai-sample",json.dumps(self.p.public()))
        b=self.save(OPENAI_API_KEY="",WATCH_AI_PROVIDER="openai",WATCH_AI=True)
        self.assertNotEqual(a["revision"],b["revision"])
        self.assertEqual(self.p.saved["OPENAI_API_KEY"],"openai-sample")
        with self.assertRaises(ValueError):
            m.command(dict(action="model_save",revision=a["revision"],values=dict(WATCH_AI=False)),self.p)

    def test_allowlist(self):
        for bad in (dict(WATCH_FEISHU=True),dict(WATCH_AI_BRIEF=True),dict(WATCH_LIVE=False),
                    dict(WATCH_AI_PROVIDER="http://invalid"),dict(OPENAI_API_KEY="bad key"),
                    dict(WATCH_AI=True,WATCH_AI_PROVIDER="openai"),dict(WATCH_MONTHLY_YUAN="-10")):
            with self.assertRaises(ValueError):
                self.save(**bad)
        for req in [dict(action="save_settings"),dict(action="model_status",include_keys=True),
                    dict(action="model_test",provider="thirdparty")]:
            with self.assertRaises(ValueError):
                m.command(req,self.p)

    def test_model_isolation_and_budget(self):
        self.save(OPENAI_API_KEY="sample-o",DEEPSEEK_API_KEY="sample-d",WATCH_AI=True)
        self.p.apply()
        response=dict(usage=dict(prompt_tokens=1000,completion_tokens=100),
                      choices=[dict(finish_reason="stop",message=dict(content='{"analysis":"ok","refs":[1]}'))])
        with patch.object(network,"https",return_value=response) as call:
            network.explain(self.db,["public"])
            self.assertEqual(call.call_args.args[0],"api.deepseek.com")
            self.save(WATCH_AI_PROVIDER="openai")
            self.p.apply()
            network.explain(self.db,["public"])
            self.assertEqual(call.call_count,2)
            host,path,headers,body=call.call_args.args
            self.assertEqual((host,path),("api.openai.com","/v1/chat/completions"))
            self.assertEqual(headers["Authorization"],"Bearer sample-o")
            self.assertEqual(body["model"],"gpt-5-mini")
            self.assertNotIn("thinking",body)
            self.assertFalse(body["store"])
            self.assertEqual(self.db.get("cost:"+store.now().strftime("%Y-%m")),6400)
            self.save(WATCH_MONTHLY_YUAN="0")
            self.p.apply()
            with self.assertRaises(ValueError):
                network.explain(self.db,["new"])
            self.assertEqual(call.call_count,2)

    def test_probe_only_model_endpoint(self):
        self.save(OPENAI_API_KEY="openai-sample")
        req=dict(action="model_test",provider="openai")
        with patch.object(network,"https",return_value={"id":"gpt-5-mini"}) as get:
            self.assertEqual(m.command(req,self.p),dict(verified=True))
            self.assertEqual(get.call_args.args[:2],("api.openai.com","/v1/models/gpt-5-mini"))
            self.assertEqual(len(get.call_args.args),3)
            get.side_effect=Exception("openai-sample")
            with self.assertRaises(ValueError) as err:
                m.command(req,self.p)
            self.assertNotIn("openai-sample",str(err.exception))

    @patch.object(view.subprocess,"run")
    @patch.object(Path,"exists",return_value=True)
    def test_forced_model_channel(self,exists,run):
        os.environ["WATCH_MODEL_NAS_SSH"]="research-nas"
        reader=view.Viewer("research-nas","original")
        req=dict(action="model_save",revision="",values=dict(OPENAI_API_KEY="openai-sample"))
        run.return_value=Mock(returncode=0,stdout=json.dumps(m.command(req,self.p)).encode())
        self.assertTrue(reader.command(None,req)["configured"]["OPENAI_API_KEY"])
        args=run.call_args.args[0]
        self.assertEqual(args[-1],"watch-model-settings")
        self.assertNotIn("original",args)
        self.assertIn("StrictHostKeyChecking=yes",args)
        self.assertNotIn("openai-sample",str(args))
        self.assertEqual(json.loads(run.call_args.kwargs["input"]),req)
        with self.assertRaises(ValueError):
            view.Viewer("other").command(None,req)
        with self.assertRaises(ValueError):
            reader.command(None,dict(req,values=dict(WATCH_DING=True)))
        exists.return_value=False
        with self.assertRaises(ValueError):
            reader.command(None,req)
        self.assertEqual(run.call_count,1)
