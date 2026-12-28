"""Narrow model preferences. No broker, ledger, messaging, arbitrary URL or shell access."""
import json
import os
import sys
from .settings import PROVIDERS,Settings
from .portfolio import check

ACTIONS=("model_status","model_save","model_test")
FIELDS={"WATCH_AI","WATCH_AI_PROVIDER","WATCH_MONTHLY_YUAN","DEEPSEEK_API_KEY","OPENAI_API_KEY"}


def validate(req):
    action=req.get("action")
    check(action in ACTIONS,"不支持此操作")
    keys={"action"}
    if action=="model_save":
        keys.update(("revision","values"))
        values=req.get("values")
        check(isinstance(values,dict) and values and set(values)<=FIELDS,"只允许修改模型设置")
        check(isinstance(req.get("revision"),str),"请先读取配置")
    if action=="model_test":
        keys.add("provider")
        check(req.get("provider") in PROVIDERS,"未知服务")
    check(set(req)==keys,"配置请求无效")


def command(req,prefs=None):
    validate(req)
    prefs=prefs or Settings()
    if req["action"]=="model_save":
        check(prefs.revision==req["revision"],"配置已变化，请重新加载")
        prefs.save(req["values"])
    if req["action"]=="model_test":
        from .network import https
        provider=req["provider"]
        field,model=PROVIDERS[provider]
        key=(prefs.base|prefs.saved).get(field)
        check(key,"请先保存此服务的密钥")
        try:
            headers={"Authorization":"Bearer "+key}
            if provider=="openai":
                valid=https("api.openai.com","/v1/models/"+model,headers)["id"]==model
            else:
                valid=any(v.get("id")==model for v in https("api.deepseek.com","/models",headers)["data"])
        except Exception:
            raise ValueError("验证未通过，请检查网络、密钥或模型读取权限") from None
        check(valid,"未找到指定模型，请核对模型权限")
        return {"verified":True}
    info=prefs.public()
    return dict(fields={k:v for k,v in info["fields"].items() if k in FIELDS},
                configured={k:v for k,v in info["configured"].items() if k in FIELDS},
                brief=bool(info["fields"]["WATCH_AI_BRIEF"]),protected=info["protected"],
                revision=prefs.revision)


if __name__=="__main__":
    os.umask(0o077)
    if os.getenv("SSH_ORIGINAL_COMMAND")!="watch-model-settings":
        sys.exit(1)
    try:
        buf=sys.stdin.buffer.read(8193)
        if len(buf)>8192:
            sys.exit(1)
        result=command(json.loads(buf))
    except (ValueError,TypeError,AttributeError):
        result={"error":"请求未通过，请检查密钥、模型权限、预算或重新加载配置"}
    except Exception:
        result={"error":"模型配置服务暂不可用"}
    print(json.dumps(result))
