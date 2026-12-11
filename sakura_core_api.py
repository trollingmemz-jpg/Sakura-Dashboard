"""Sakura Core API - embedded HTTP server inside the Sakura Dashboard process.

Runs in the same process as the dashboard so it can use the existing
HardwareRunner / native_engine (sole RGB hardware owner) and the existing
Spotify Connect worker. No second HID instance, no separate visualiser.

Endpoints:
    GET  /v1/health
    GET  /v1/status
    GET  /v1/query/<topic>
    POST /v1/command   {"action": "play|pause|next|previous|volume|lighting", ...}

Bound to 127.0.0.1:8779 only. Bearer-token authenticated.
"""

import hashlib
import hmac
import http.server
import ipaddress
import json
import os
import re
import secrets
import threading
import time
from pathlib import Path

import psutil


class SakuraCoreAPI:
    """Embedded HTTP API for the Sakura Dashboard.

    Commands execute in-process using the dashboard's existing
    HardwareRunner (RGB) and Spotify Connect worker. The dashboard
    remains the sole owner of RGB hardware.
    """

    def __init__(self, dashboard, port=8779, host='127.0.0.1'):
        self.dashboard = dashboard
        self.port = port
        self.host = host
        self.token = self._ensure_token()
        self.server = None
        self.thread = None

    # ------------------------------------------------------------------
    # lifecycle
    # ------------------------------------------------------------------
    def _ensure_token(self):
        root = Path.home() / '.config/sakura-core-api'
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        token_file = root / 'token'
        if not token_file.exists():
            token_file.write_text(secrets.token_urlsafe(32))
        token_file.chmod(0o600)
        return token_file.read_text().strip()

    def start(self):
        api = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def reply(self, code, data=None):
                payload = json.dumps(data).encode() if data is not None else b''
                self.send_response(code)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(payload)))
                self.end_headers()
                if payload:
                    self.wfile.write(payload)

            def authorized(self):
                return hmac.compare_digest(
                    self.headers.get('Authorization', '').encode(),
                    ('Bearer ' + api.token).encode(),
                )

            def do_GET(self):
                if not self.authorized():
                    return self.reply(401, {'error': 'unauthorized'})
                if self.path == '/v1/health':
                    return self.reply(200, {'ok': True, 'service': 'sakura-core-api'})
                if self.path == '/v1/status':
                    try:
                        return self.reply(200, api.get_status())
                    except Exception as e:  # pragma: no cover - defensive
                        return self.reply(503, {'error': str(e)[:300]})
                if self.path.startswith('/v1/query/'):
                    topic = self.path[len('/v1/query/'):]
                    try:
                        return self.reply(200, api.get_query(topic))
                    except ValueError as e:
                        return self.reply(400, {'error': str(e)})
                    except Exception as e:  # pragma: no cover - defensive
                        return self.reply(503, {'error': str(e)[:300]})
                return self.reply(404, {'error': 'not found'})

            def do_POST(self):
                if not self.authorized():
                    return self.reply(401, {'error': 'unauthorized'})
                if self.path != '/v1/command':
                    return self.reply(404, {'error': 'not found'})
                try:
                    n = int(self.headers.get('Content-Length', '0'))
                    if not 0 < n <= 8192:
                        return self.reply(400, {'error': 'invalid body length'})
                    data = json.loads(self.rfile.read(n))
                    if not isinstance(data, dict):
                        return self.reply(400, {'error': 'expected object'})
                    result = api.run_command(data)
                    return self.reply(200, result)
                except (ValueError, TypeError):
                    return self.reply(400, {'error': 'invalid json'})
                except RuntimeError as e:
                    return self.reply(503, {'error': str(e)[:300]})

        class ReusableHTTPServer(http.server.ThreadingHTTPServer):
            allow_reuse_address = True

        self.server = ReusableHTTPServer((self.host, self.port), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def stop(self):
        if self.server:
            self.server.shutdown()
            self.server.server_close()
        if self.thread:
            self.thread.join(timeout=2)

    # ------------------------------------------------------------------
    # helpers
    # ------------------------------------------------------------------
    def _read_json(self, path, default=None):
        if default is None:
            default = {}
        try:
            return json.loads(path.read_text())
        except (OSError, ValueError):
            return default

    def _state(self):
        return self.dashboard.connect.state

    # ------------------------------------------------------------------
    # endpoints
    # ------------------------------------------------------------------
    def get_status(self):
        d = self.dashboard
        state = self._state()
        player = state.get('player', {}) or {}
        item = player.get('item') or {}
        dev = player.get('device') or {}
        profile = self._read_json(d.sync_root / 'dashboard-rgb.json')
        sync_status = self._read_json(d.sync_root / 'dashboard-status.json')
        available = []
        for d2 in state.get('devices', []):
            if d2.get('id') and not d2.get('is_restricted'):
                available.append(d2.get('name', ''))
        return {
            'service': 'sakura-core-api',
            'playing': bool(player.get('is_playing')),
            'track': item.get('name', ''),
            'artist': ', '.join(a.get('name', '') for a in item.get('artists', [])),
            'device': dev.get('name', ''),
            'device_id': dev.get('id', ''),
            'volume': dev.get('volume_percent'),
            'devices': available,
            'spotify_error': state.get('device_error') or state.get('player_error'),
            'lighting': {
                'mode': profile.get('mode'),
                'brightness': profile.get('brightness'),
                'devices': {k: profile.get(k) for k in ('keyboard', 'ram', 'mouse')},
            },
            'game': sync_status.get('detected_game', 'Desktop'),
            'system': {
                'cpu': psutil.cpu_percent(),
                'memory': psutil.virtual_memory().percent,
            },
        }

    def get_query(self, topic):
        d = self.dashboard
        state = self._state()
        player = state.get('player', {}) or {}
        item = player.get('item') or {}
        dev = player.get('device') or {}
        profile = self._read_json(d.sync_root / 'dashboard-rgb.json')
        sync_status = self._read_json(d.sync_root / 'dashboard-status.json')

        topic = topic.lower()
        if topic == 'track':
            return {
                'track': item.get('name', ''),
                'artist': ', '.join(a.get('name', '') for a in item.get('artists', [])),
                'playing': bool(player.get('is_playing')),
                'device': dev.get('name', ''),
                'device_id': dev.get('id', ''),
                'volume': dev.get('volume_percent'),
            }
        if topic == 'lighting':
            return {
                'mode': profile.get('mode'),
                'brightness': profile.get('brightness'),
                'devices': {k: profile.get(k) for k in ('keyboard', 'ram', 'mouse')},
            }
        if topic in ('lighting/keyboard', 'lighting/ram', 'lighting/mouse'):
            device = topic.split('/')[1]
            return {
                'device': device,
                'enabled': bool(profile.get(device)),
                'brightness': profile.get('brightness'),
            }
        if topic == 'devices':
            available = []
            for d2 in state.get('devices', []):
                if d2.get('id') and not d2.get('is_restricted'):
                    available.append(d2.get('name', ''))
            return {'devices': available}
        if topic == 'game':
            return {'game': sync_status.get('detected_game', 'Desktop')}
        if topic == 'system':
            return {
                'cpu': psutil.cpu_percent(),
                'memory': psutil.virtual_memory().percent,
            }
        if topic == 'status':
            return self.get_status()
        if topic == 'volume':
            return {
                'volume': dev.get('volume_percent'),
                'device': dev.get('name', ''),
            }
        raise ValueError(f'unknown query topic: {topic}')

    def run_command(self, data):
        action = data.get('action')
        if action not in ('play', 'pause', 'next', 'previous', 'volume', 'lighting'):
            raise ValueError('unknown action')
        if action == 'volume':
            return self.cmd_volume(data)
        if action == 'lighting':
            return self.cmd_lighting(data)
        # Spotify playback commands route through dashboard.command()
        # which uses the existing Connect worker (or playerctl for local).
        self.dashboard.command(action)
        return {'ok': True, 'action': action}

    def cmd_volume(self, data):
        value = data.get('value')
        if type(value) is not int or not 0 <= value <= 100:
            raise ValueError('value must be an integer 0-100')
        device = data.get('device')
        self.dashboard.command('volume', value=value, device=device)
        return {'ok': True, 'action': 'volume', 'value': value, 'device': device}

    def cmd_lighting(self, data):
        device = data.get('device')
        color = data.get('color')
        brightness = data.get('brightness')
        if device not in ('keyboard', 'ram', 'mouse', 'all'):
            raise ValueError('device must be one of keyboard, ram, mouse, or all')
        if type(brightness) is not int or not 0 <= brightness <= 100:
            raise ValueError('brightness must be an integer 0-100')
        if color is None:
            profile = self._read_json(self.dashboard.sync_root / 'dashboard-rgb.json')
            if isinstance(profile, dict) and isinstance(profile.get('manual'), list):
                color = '#%02x%02x%02x' % tuple(profile['manual'])
            else:
                color = '#000000'
        if not isinstance(color, str) or not re.fullmatch(r'#[0-9a-fA-F]{6}', color):
            raise ValueError('color must be a hex string like #f478d7')
        rgb = [int(color[i:i + 2], 16) for i in (1, 3, 5)]

        # Apply immediately via the dashboard's existing HardwareRunner /
        # native_engine path - the same path normal Sakura lighting uses.
        hw_result = self.dashboard.apply_lighting(rgb, brightness, device)

        if device == 'all':
            return {'ok': True, 'action': 'lighting', 'device': 'all',
                    'color': color, 'brightness': brightness,
                    'devices': hw_result.get('applied', ['keyboard', 'ram', 'mouse'])}
        return {'ok': True, 'action': 'lighting', 'device': device,
                'color': color, 'brightness': brightness}
