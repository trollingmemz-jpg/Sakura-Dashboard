#!/usr/bin/env python3
"""Sakura Voice Bridge.

Separate process that converts a natural-language transcript into a single
validated Sakura Core API command via Groq.

Hard security boundary:
  * Reads GROQ_API_KEY from the environment only (never logged, never persisted).
  * Reads the Sakura Core API bearer token from ~/.config/sakura-core-api/token.
  * Talks ONLY to http://127.0.0.1:8779 (loopback).
  * Never imports Sakura internals (no spotify_connect, source_volume, dashboard).
  * Never uses subprocess or shell access.
  * No audio/STT implementation.

Flow:
    transcript -> Groq (strict JSON, system prompt) -> local schema validation
    -> optional state resolution (GET /v1/status) -> POST /v1/command
"""

import argparse
import json
import os
import re
import ssl
import sys
import urllib.error
import urllib.request
from pathlib import Path

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
GROQ_API_KEY = os.environ.get("GROQ_API_KEY")
# Explicit user model choice (None = auto-discover from /v1/models below).
GROQ_MODEL = os.environ.get("GROQ_MODEL")
GROQ_MODELS_URL = "https://api.groq.com/openai/v1/models"
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"

# Cached after first resolution; never the API key.
_resolved_model = None

# User-Agent that Groq accepts (Python-urllib's default is sometimes blocked).
GROQ_HEADERS = {
    "User-Agent": "Sakura-Voice-Bridge/1.0",
}

CORE_API_HOST = "127.0.0.1"
CORE_API_PORT = 8779
CORE_API_BASE = f"http://{CORE_API_HOST}:{CORE_API_PORT}"

TOKEN_FILE = Path.home() / ".config/sakura-core-api" / "token"

ACTIONS = ("play", "pause", "next", "previous", "volume", "lighting", "query")
DEVICES = ("keyboard", "ram", "mouse")
ALL_DEVICES = ("all",) + DEVICES
QUERY_TOPICS = ("track", "lighting", "lighting/keyboard", "lighting/ram",
                "lighting/mouse", "devices", "game", "system", "status", "volume")
COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
BRIGHTNESS_DELTA = 12  # bounded delta for "a little brighter/dimmer"
ALLOWED_FIELDS = {"action", "value", "device", "color", "brightness", "topic"}

SYSTEM_PROMPT_TEMPLATE = """You are a voice-command parser for Sakura, a desktop dashboard.
Convert the user's utterance into exactly ONE JSON command object. Output ONLY valid JSON,
no markdown, no explanation, no extra text.

Current Sakura state:
{state_json}

Rules:
- action must be one of: play, pause, next, previous, volume, lighting, query.
- volume requires "value" (integer 0-100). For relative phrases ("louder", "quieter"),
  compute an absolute value from current volume using a small bounded delta (+-12),
  clamped to 0-100.
- query requires "topic" (track/lighting/devices/game/system/status/volume).
  "track" returns current song. "lighting" returns current lighting state.
  "devices" returns Spotify devices. "game" returns detected game.
  "system" returns CPU/memory. "status" returns full status.
- lighting requires "device" (keyboard/ram/mouse/all).
- To turn ALL lights off or on: device "all" with "brightness": 0 (off) or
  "brightness": 100 (on), optionally with "color".
- To turn a single device off: device "keyboard"/"ram"/"mouse" with
  "brightness": 0 and omit "color".
- lighting "color" (#RRGGBB): optional. If omitted, the current color from
  state is preserved. Include it only when changing color.
- lighting "brightness" (integer 0-100): include ONLY when the user asks to
  change brightness or turn lights off. brightness=0 turns the device off.
  Otherwise omit it; the bridge preserves current brightness.
- Examples:
  * "turn off all the lights" -> {{"action": "lighting", "device": "all",
    "brightness": 0}}
  * "turn off the ram" -> {{"action": "lighting", "device": "ram", "brightness": 0}}
  * "change keyboard to green" -> {{"action": "lighting", "device": "keyboard",
    "color": "#00FF00"}}
  * "what song is playing" -> {{"action": "query", "topic": "track"}}
  * "what is my lighting" -> {{"action": "query", "topic": "lighting"}}
  * "what game is detected" -> {{"action": "query", "topic": "game"}}
- Never emit shell commands, lock, sleep, or direct device access.
- No fields beyond action, value, device, color, brightness.
- Exactly one command per utterance. Valid devices: keyboard, ram, mouse, all.
"""

# ---------------------------------------------------------------------------
# Sakura Core API client (loopback HTTP, stdlib only)
# ---------------------------------------------------------------------------

def core_get(path, token):
    req = urllib.request.Request(
        CORE_API_BASE + path,
        headers={"Authorization": "Bearer " + token},
    )
    try:
        with urllib.request.urlopen(req, timeout=8) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"Core API HTTP {e.code}: {e.read().decode(errors=chr(114)+chr(101)+chr(112)+chr(108)+chr(97)+chr(99)+chr(101))[:300]}")


def core_post(path, token, payload):
    data = json.dumps(payload).encode()
    req = urllib.request.Request(
        CORE_API_BASE + path,
        data=data,
        headers={
            "Authorization": "Bearer " + token,
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=8) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"Core API HTTP {e.code}: {e.read().decode(errors=chr(114)+chr(101)+chr(112)+chr(108)+chr(97)+chr(99)+chr(101))[:300]}")


def fetch_state(token):
    """GET /v1/status. Needed to resolve relative terms and preserve brightness."""
    return core_get("/v1/status", token)


# ---------------------------------------------------------------------------
# Groq client (stdlib only)
# ---------------------------------------------------------------------------

def _pick_available(available, preferred):
    for name in preferred:
        if name in available:
            return name
    for name in sorted(available):
        if any(bad in name for bad in ("whisper", "tts", "embed", "orpheus", "canopylabs")):
            continue
        return name
    return None


def _chat_model(api_key):
    """Resolve a chat-capable model currently available on this Groq account.

    Respects an explicit GROQ_MODEL only when it is actually available; otherwise
    picks a model from /v1/models. If /v1_models is unreachable, falls back to the
    configured GROQ_MODEL (if any). Never logs or persists the API key.
    """
    global _resolved_model
    if _resolved_model is not None:
        return _resolved_model

    available = set()
    models_error = None
    try:
        headers = dict(GROQ_HEADERS)
        headers["Authorization"] = "Bearer " + api_key
        req = urllib.request.Request(
            GROQ_MODELS_URL,
            headers=headers,
        )
        with urllib.request.urlopen(req, timeout=10) as r:
            listing = json.loads(r.read().decode())
        available = {
            m.get("id")
            for m in listing.get("data", [])
            if isinstance(m, dict) and m.get("id")
        }
    except Exception as e:
        models_error = str(e)[:200]

    preferred = ("openai/gpt-oss-20b", "llama-3.1-8b-instant", "llama-3.1-70b-versatile",
                 "gemma2-9b-it", "mixtral-8x7b-32768", "qwen/qwen3.8-27b")

    if GROQ_MODEL:
        if GROQ_MODEL in available:
            _resolved_model = GROQ_MODEL
        elif available:
            print(f"warning: configured model {GROQ_MODEL!r} not available on Groq; "
                  f"auto-selecting an available model", file=sys.stderr)
            _resolved_model = _pick_available(available, preferred)
        else:
            # Cannot reach /v1/models; fall back to the configured model and let
            # Groq accept or reject it.
            _resolved_model = GROQ_MODEL
    else:
        if available:
            _resolved_model = _pick_available(available, preferred)
        else:
            detail = models_error or "no models returned"
            raise RuntimeError(f"could not discover Groq chat models: {detail}")

    if _resolved_model is None:
        raise RuntimeError("no chat-capable model available on this Groq account")
    return _resolved_model


def groq_chat(transcript, system_prompt):
    if not GROQ_API_KEY:
        raise RuntimeError("GROQ_API_KEY is not set in the environment")
    payload = {
        "model": _chat_model(GROQ_API_KEY),
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": transcript},
        ],
        "temperature": 0,
        "response_format": {"type": "json_object"},
    }
    data = json.dumps(payload).encode()
    headers = dict(GROQ_HEADERS)
    headers["Authorization"] = "Bearer " + GROQ_API_KEY
    headers["Content-Type"] = "application/json"
    req = urllib.request.Request(
        GROQ_URL,
        data=data,
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            body = r.read().decode()
    except urllib.error.HTTPError as e:
        detail = e.read().decode(errors="replace")[:300]
        raise RuntimeError(f"Groq HTTP {e.code}: {detail}")
    except urllib.error.URLError as e:
        raise RuntimeError(f"Groq connection error: {e}")
    try:
        obj = json.loads(body)
    except ValueError:
        raise RuntimeError("Groq returned invalid JSON")
    choices = obj.get("choices")
    if not isinstance(choices, list) or not choices:
        raise RuntimeError("Groq returned no choices")
    content = choices[0].get("message", {}).get("content", "")
    if not content:
        raise RuntimeError("Groq returned empty content")
    return content


# ---------------------------------------------------------------------------
# Validation + resolution (no Sakura internals)
# ---------------------------------------------------------------------------

def _coerce_int(value):
    """Coerce an integer-valued float (e.g. 100.0) to int; reject anything else."""
    if type(value) is int:
        return value
    if type(value) is float and value.is_integer():
        return int(value)
    return value


def validate_command(cmd):
    if not isinstance(cmd, dict):
        raise ValueError("command must be a JSON object")
    # Drop null-valued fields: the model may emit null for fields that don't
    # apply to this action (e.g. "value": null on a lighting command).
    cmd = {k: v for k, v in cmd.items() if v is not None}
    action = cmd.get("action")
    if action not in ACTIONS:
        raise ValueError(f"invalid action: {action!r}")
    extra = set(cmd) - ALLOWED_FIELDS
    if extra:
        raise ValueError(f"unsupported fields: {sorted(extra)}")
    for key in ("value", "brightness"):
        if key in cmd:
            cmd[key] = _coerce_int(cmd[key])
            if type(cmd[key]) is not int or not 0 <= cmd[key] <= 100:
                raise ValueError(f"{key} must be an integer 0-100")
    if "device" in cmd and cmd["device"] not in ALL_DEVICES:
        raise ValueError(f"device must be one of {ALL_DEVICES}")
    if "color" in cmd and not COLOR_RE.match(str(cmd["color"])):
        raise ValueError("color must be #RRGGBB")
    if action == "volume" and "value" not in cmd:
        raise ValueError("volume requires value")
    if action == "lighting":
        if "device" not in cmd:
            raise ValueError("lighting requires device")
        if cmd.get("brightness") == 0:
            # Turning off: color optional; resolve preserves current color.
            pass
        # color is optional when turning on too; resolve preserves current color.
    if action == "query":
        if "topic" not in cmd:
            raise ValueError("query requires topic")
        if cmd["topic"] not in QUERY_TOPICS:
            raise ValueError(
                f"topic must be one of {QUERY_TOPICS}"
            )
    return cmd


def resolve_command(cmd, state):
    """Fill state-dependent defaults without changing user-specified values.

    Changing colour never implicitly sets brightness to 100: brightness is
    preserved from current state unless the user asked to change it.
    Turning off (brightness=0) preserves the current color.
    """
    resolved = dict(cmd)
    lighting = state.get("lighting", {}) if isinstance(state, dict) else {}
    current_brightness = lighting.get("brightness")
    if type(current_brightness) is not int:
        current_brightness = 100
    current_color = lighting.get("color") or "#000000"

    if resolved["action"] == "lighting":
        if "brightness" not in resolved:
            # Preserve current brightness unless the user asked to change it.
            resolved["brightness"] = max(0, min(100, current_brightness))
        if resolved["brightness"] == 0 and "color" not in resolved:
            # Turning off: keep the current color.
            resolved["color"] = current_color
        elif resolved["brightness"] > 0 and "color" not in resolved:
            # Turning on without a color: preserve current color.
            resolved["color"] = current_color
    elif resolved["action"] == "query":
        # Query actions don't need state resolution; pass topic through.
        pass
    return resolved


# ---------------------------------------------------------------------------
# Top-level command pipeline
# ---------------------------------------------------------------------------

def run(transcript, token):
    state = fetch_state(token)
    system_prompt = SYSTEM_PROMPT_TEMPLATE.format(
        state_json=json.dumps(state, indent=2)
    )
    raw = groq_chat(transcript, system_prompt)
    try:
        cmd = json.loads(raw)
    except (ValueError, TypeError) as e:
        raise ValueError(f"Groq did not return valid JSON: {e}")
    try:
        cmd = validate_command(cmd)
    except ValueError as e:
        print(f"debug: Groq returned: {raw}", file=sys.stderr)
        raise
    cmd = resolve_command(cmd, state)
    if cmd["action"] == "query":
        result = core_get(f"/v1/query/{cmd['topic']}", token)
    else:
        result = core_post("/v1/command", token, cmd)
    return cmd, result


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Sakura Voice Bridge: Groq natural-language -> Sakura Core API command"
    )
    parser.add_argument(
        "--transcript",
        required=True,
        help="user utterance to convert and dispatch to the Core API",
    )
    parser.add_argument(
        "--token-file",
        default=str(TOKEN_FILE),
        help="path to the Sakura Core API bearer token file",
    )
    args = parser.parse_args(argv)

    if not GROQ_API_KEY:
        print("error: GROQ_API_KEY environment variable is required", file=sys.stderr)
        return 2

    try:
        token = Path(args.token_file).read_text().strip()
    except OSError as e:
        print(f"error: cannot read Core API token: {e}", file=sys.stderr)
        return 2

    try:
        cmd, result = run(args.transcript, token)
    except Exception as e:
        print(f"error: {e}", file=sys.stderr)
        return 1

    print(json.dumps({"command": cmd, "result": result}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
