"""AudioPlayer supplies a URL, so authorise the request in its query string."""
import hashlib
import hmac

STREAM_PATH = "/live.mp3"


def signature(secret, expires):
    return hmac.new(secret.encode(), f"{STREAM_PATH}:{expires}".encode(), hashlib.sha256).hexdigest()
