"""Feishu internal app bot. Only one app-scoped Open ID can receive or issue messages."""
import asyncio
import json
import os
import re
import time

from .store import dump

HOST = "open.feishu.cn"


def app_id(value):
    match = re.fullmatch(r"(?:https://open\.feishu\.cn/app/)?(cli_[a-zA-Z0-9]+)(?:/event/?)?", value)
    if not match:
        raise ValueError("请填写 cli_ 开头的飞书 App ID 或应用事件页链接")
    return match.group(1)


def validate(values):
    if values.get("WATCH_FEISHU") != "1":
        if values.get("WATCH_FEISHU_STREAM") == "1":
            raise ValueError("接收飞书指令需要先启用飞书推送")
        return
    if values.get("WATCH_DING") == "1" or values.get("WATCH_STREAM") == "1":
        raise ValueError("请只启用飞书或钉钉中的一个渠道")
    app_id(values.get("FEISHU_APP_ID", ""))
    if not values.get("FEISHU_APP_SECRET"):
        raise ValueError("请填写飞书应用的 App Secret")
    if not re.fullmatch(r"ou_[a-zA-Z0-9_-]+", values.get("FEISHU_OPEN_ID", "")):
        raise ValueError("请填写该应用下接收人的 Open ID（ou_ 开头）")


class Sender:
    def __init__(self):
        self.token = None
        self.expires = 0

    def send(self, text):
        from . import network

        if time.monotonic() >= self.expires:
            auth = network.https(HOST, "/open-apis/auth/v3/tenant_access_token/internal", body={
                "app_id": app_id(os.environ["FEISHU_APP_ID"]),
                "app_secret": os.environ["FEISHU_APP_SECRET"]})
            if auth.get("code") != 0 or not auth.get("tenant_access_token"):
                raise network.RemoteError("飞书应用鉴权失败", auth.get("code"))
            self.token = auth["tenant_access_token"]
            self.expires = time.monotonic() + max(0, int(auth["expire"]) - 120)
        try:
            result = network.https(
                HOST, "/open-apis/im/v1/messages?receive_id_type=open_id",
                {"Authorization": "Bearer " + self.token},
                {"receive_id": os.environ["FEISHU_OPEN_ID"], "msg_type": "text",
                 "content": dump({"text": text[:3500]})})
        except network.RemoteError:
            self.expires = 0
            raise
        if result.get("code") != 0:
            self.expires = 0
            raise network.RemoteError("飞书消息未受理", result.get("code"))
        if not (result.get("data") or {}).get("message_id"):
            raise ValueError("飞书未返回消息回执")


def receive(db, event):
    header = getattr(event, "header", None)
    data = getattr(event, "event", None)
    sender = getattr(data, "sender", None)
    msg = getattr(data, "message", None)
    if (getattr(header, "app_id", None) != app_id(os.environ["FEISHU_APP_ID"])
            or getattr(sender, "sender_type", None) != "user"
            or getattr(getattr(sender, "sender_id", None), "open_id", None) != os.environ["FEISHU_OPEN_ID"]
            or getattr(msg, "chat_type", None) != "p2p"
            or getattr(msg, "message_type", None) != "text"):
        return
    try:
        content = json.loads(getattr(msg, "content", None))
    except (ValueError, TypeError):
        return
    text = content.get("text") if isinstance(content, dict) else None
    if getattr(msg, "message_id", None) and isinstance(text, str) and 0 < len(text) <= 512:
        db.enqueue("fs:" + msg.message_id, text)


def stream(db):
    # Import the optional WebSocket SDK on the thread owning its event loop.
    asyncio.set_event_loop(asyncio.new_event_loop())
    try:
        import lark_oapi as lark

        handler = (lark.EventDispatcherHandler.builder("", "")
                   .register_p2_im_message_receive_v1(lambda data: receive(db, data)).build())
        client = lark.ws.Client(app_id(os.environ["FEISHU_APP_ID"]), os.environ["FEISHU_APP_SECRET"],
                                event_handler=handler, log_level=lark.LogLevel.ERROR)
        client.start()
    except Exception:
        with db.tx():
            db.health("feishu_stream", "飞书长连接启动失败，请检查 SDK、网络及应用授权")
