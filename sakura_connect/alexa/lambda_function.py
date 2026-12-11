"""Alexa-hosted Python entry point for Sakura Connect."""
import hashlib
import hmac
import os
import time
import uuid
from urllib.parse import urlsplit

# For Alexa-hosted console deployment, set these in a private local_config.py.
try:
    from local_config import STREAM_ORIGIN, SIGNING_KEY
except ImportError:
    STREAM_ORIGIN = os.getenv("SAKURA_STREAM_ORIGIN", "")
    SIGNING_KEY = os.getenv("SAKURA_SIGNING_KEY", "")


def reply(**response):
    return {"version": "1.0", "response": response}


def speech(text):
    return reply(outputSpeech={"type": "PlainText", "text": text}, shouldEndSession=True)


def lambda_handler(event, context):
    request = event["request"]
    kind = request["type"]
    name = request.get("intent", {}).get("name", "")
    if kind.startswith("AudioPlayer."):
        error = request.get("error", {})
        print(kind, error.get("type", ""), request.get("offsetInMilliseconds", ""))
        return reply()
    if name in {"AMAZON.StopIntent", "AMAZON.CancelIntent", "AMAZON.PauseIntent"} or kind == "PlaybackController.PauseCommandIssued":
        return reply(directives=[{"type": "AudioPlayer.Stop"}], shouldEndSession=True)
    if kind in {"LaunchRequest", "PlaybackController.PlayCommandIssued"} or name in {"PlayIntent", "AMAZON.ResumeIntent"}:
        origin = urlsplit(STREAM_ORIGIN)
        if origin.scheme != "https" or not origin.hostname or origin.port not in (None, 443) or origin.username or origin.path not in ("", "/") or origin.query or origin.fragment or len(SIGNING_KEY) < 32:
            if kind == "PlaybackController.PlayCommandIssued":
                return reply()
            return speech("Sakura Connect is ready. The live stream endpoint still needs to be configured.")
        expires = int(time.time()) + 900
        path = "/live.mp3"
        signed = hmac.new(SIGNING_KEY.encode(), f"{path}:{expires}".encode(), hashlib.sha256).hexdigest()
        stream = {
            "url": f"{STREAM_ORIGIN.rstrip('/')}{path}?exp={expires}&sig={signed}",
            "token": uuid.uuid4().hex,
            "offsetInMilliseconds": 0,
        }
        response = {"directives": [{"type": "AudioPlayer.Play", "playBehavior": "REPLACE_ALL", "audioItem": {"stream": stream}}]}
        if kind != "PlaybackController.PlayCommandIssued":
            response["shouldEndSession"] = True
        return reply(**response)
    if kind == "SessionEndedRequest" or kind.startswith("PlaybackController."):
        return reply()
    return speech("Say Alexa, open Sakura Connect, to play the live stream.")
