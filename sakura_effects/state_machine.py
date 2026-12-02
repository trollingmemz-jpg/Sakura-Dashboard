"""Music / idle state machine for Sakura effects.

Modes:
    IDLE        - no music playing. Petal effect owns the hardware.
    AUDIO       - music playing. Existing hardware_visualiser owns the hardware.
    TRANSITION  - crossfade between the two (500ms). No hard blink.

Triggered by polling dashboard-status.json for audio_status / is_playing.
Pure logic — no hardware writes here.
"""

from enum import Enum
from typing import Optional
import time
import json
from pathlib import Path


class Mode(Enum):
    IDLE = "idle"
    AUDIO = "audio"
    TRANSITION = "transition"


class EffectStateMachine:
    def __init__(self, status_path: str | Path | None = None, transition_ms: float = 500.0):
        self.status_path = Path(status_path) if status_path else Path.home() / ".config/sakura-game-sync/dashboard-status.json"
        self.transition_ms = transition_ms
        self.mode = Mode.IDLE
        self.transition_start: float | None = None
        self.last_audio = False
        self.audio_override: bool | None = None
        self.last_poll = 0.0

    def poll(self, now: Optional[float] = None) -> Mode:
        """Return the current mode. Call regularly (e.g. every 250ms)."""
        if now is None:
            now = time.monotonic()
        audio = self._read_audio()
        changed = audio != self.last_audio

        if changed:
            if audio and self.mode != Mode.AUDIO:
                # music started -> begin fade to audio
                self.mode = Mode.TRANSITION
                self.transition_start = now
            elif not audio and self.mode != Mode.IDLE:
                # music stopped -> begin fade to idle
                self.mode = Mode.TRANSITION
                self.transition_start = now
            self.last_audio = audio

        if self.mode == Mode.TRANSITION and self.transition_start is not None:
            elapsed = (now - self.transition_start) * 1000.0
            if elapsed >= self.transition_ms:
                self.mode = Mode.AUDIO if audio else Mode.IDLE
                self.transition_start = None

        self.last_poll = now
        return self.mode

    def set_audio_playing(self, playing: bool) -> None:
        """Use the dashboard's live playback state when embedded in Sakura."""
        self.audio_override = bool(playing)

    def _read_audio(self) -> bool:
        if self.audio_override is not None:
            return self.audio_override
        try:
            data = json.loads(self.status_path.read_text())
        except (OSError, ValueError):
            return self.last_audio  # don't flip on a blip
        return bool(data.get("is_playing") or data.get("audio_status") == "playing")

    def force_mode(self, mode: Mode) -> None:
        self.mode = mode
        self.transition_start = None
        self.last_audio = mode == Mode.AUDIO
