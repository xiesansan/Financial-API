"""DingTalk private robot. Only one preconfigured staff member can interact."""
import os
import time

from . import network
from .store import dump


class Sender:
    def __init__(self):
        self.token = None
        self.expiry = 0

    def send(self, text):
        host = "api.dingtalk.com"
        if time.time() >= self.expiry:
            auth = network.https(host, "/v1.0/oauth2/accessToken", body={
                "appKey": os.environ["DING_APP_KEY"], "appSecret": os.environ["DING_APP_SECRET"]})
            self.token = auth["accessToken"]
            self.expiry = time.time() + max(0, int(auth["expireIn"]) - 120)
        result = network.https(
            host, "/v1.0/robot/oToMessages/batchSend", {"x-acs-dingtalk-access-token": self.token},
            {"robotCode": os.environ["DING_ROBOT_CODE"], "userIds": [os.environ["DING_USER_ID"]],
             "msgKey": "sampleText", "msgParam": dump({"content": text[:1800]})})
        if result.get("invalidStaffIdList") or result.get("flowControlledStaffIdList") or not result.get("processQueryKey"):
            raise network.RemoteError("消息未受理")


def receive(db, msg):
    if (msg.get("conversationType") != "1" or msg.get("msgtype") != "text"
            or msg.get("senderCorpId") != os.environ["DING_CORP_ID"]
            or msg.get("senderStaffId") != os.environ["DING_USER_ID"]
            or msg.get("robotCode") != os.environ["DING_ROBOT_CODE"]):
        return
    mid, text = msg.get("msgId"), msg.get("text", {}).get("content")
    if mid and isinstance(text, str) and len(text) <= 512:
        db.enqueue(mid, text)


def stream(db, sdk):
    class Handler(sdk.ChatbotHandler):
        async def process(self, callback):
            receive(db, callback.data)
            return sdk.AckMessage.STATUS_OK, "OK"

    credential = sdk.Credential(os.environ["DING_APP_KEY"], os.environ["DING_APP_SECRET"])
    client = sdk.DingTalkStreamClient(credential)
    client.register_callback_handler(sdk.ChatbotMessage.TOPIC, Handler())
    client.start_forever()
