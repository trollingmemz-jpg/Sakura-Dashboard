"""Hardware runner: wires sakura_effects to native_engine.Engine.

Reuses the existing native engine for actual RGB writes. No second hardware
backend — if native_engine can't reach a device, the effect pauses that device
and keeps running elsewhere.
"""

import time
import importlib.util
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from .state_machine import EffectStateMachine, Mode
from .petal_effect import PetalEffect, Canvas, PETAL_COLOR
from .safety import SafetyLimiter

try:
    from native_engine import Engine, Device
except ImportError:  # pragma: no cover - normal dashboard install keeps the engine outside this repo
    _engine_path = Path.home() / ".local/share/sakura-lighting/native_engine.py"
    if _engine_path.is_file():
        _spec = importlib.util.spec_from_file_location("sakura_native_engine", _engine_path)
        _module = importlib.util.module_from_spec(_spec)
        assert _spec.loader is not None
        _spec.loader.exec_module(_module)
        Engine = _module.Engine
        Device = getattr(_module, "Device", object)
    else:
        Engine = None  # type: ignore
        Device = None  # type: ignore


class HardwareRunner:
    def __init__(self, engine: Optional[Engine] = None, status_path: str | Path | None = None):
        if engine is None and Engine is not None:
            engine = Engine()
        self.engine = engine
        self.state_machine = EffectStateMachine(status_path)
        self.canvas = Canvas()
        self.effect = PetalEffect(self.canvas)
        self.safety = SafetyLimiter()
        self.device_map: Dict[str, object] = {}  # mode name -> Engine device object
        self._discover_devices()

    def _discover_devices(self) -> None:
        if self.engine is None:
            return
        # populate canvas from discovered devices so zone counts are real
        for d in self.engine.devices:
            if d.kind == "USB HID" and d.identifier == "1B1C:1BFE":
                self.device_map["keyboard"] = d
                self.canvas.keyboard_zones = 10
            elif d.kind == "USB HID" and d.identifier == "1B1C:1B3C":
                self.device_map["mouse"] = d
                self.canvas.mouse_zones = 1
            elif d.kind == "RAM RGB":
                key = "ram1" if len(self.device_map) % 2 == 0 else "ram2"
                self.device_map[key] = d
                if key == "ram1":
                    self.canvas.ram1_zones = 10
                else:
                    self.canvas.ram2_zones = 10
        # rebuild effect with real canvas
        self.effect = PetalEffect(self.canvas)

    def set_color(self, color: Tuple[int, int, int]) -> None:
        self.effect.set_color(color)

    def step(self, now: Optional[float] = None) -> Mode:
        """Run one frame. Returns the current mode."""
        if now is None:
            now = time.monotonic()
        mode = self.state_machine.poll(now)

        if mode == Mode.AUDIO:
            # existing hardware_visualiser owns the hardware; effect does nothing
            return mode

        # IDLE or TRANSITION: run petal effect
        frames = self.effect.step(now)

        if mode == Mode.TRANSITION:
            # fade petals out over transition; visualiser fades in separately
            alpha = self._transition_alpha()
            for device, zone_frames in frames.items():
                faded = [(z, int(r * alpha), int(g * alpha), int(b * alpha)) for z, r, g, b in zone_frames]
                self._write(device, faded, now)
        else:
            self._write_multi(frames, now)

        return mode

    def _transition_alpha(self) -> float:
        if self.state_machine.transition_start is None:
            return 1.0
        elapsed = (time.monotonic() - self.state_machine.transition_start) * 1000.0
        progress = max(0.0, min(1.0, elapsed / self.state_machine.transition_ms))
        # Audio -> petals: stay black until the visualiser has handed off.
        # Petals -> audio: fade the petals smoothly to black.
        return progress if self.state_machine.last_audio else 1.0 - progress

    def _write_multi(self, frames: Dict[str, List[Tuple[int, int, int]]], now: float) -> None:
        for device, zone_frames in frames.items():
            self._write(device, zone_frames, now)

    def _write(self, device: str, zone_frames: List[Tuple[int, int, int]], now: float) -> None:
        if not zone_frames:
            return
        if not self.safety.can_write(device, now):
            return
        eng_dev = self.device_map.get(device)
        if eng_dev is None or self.engine is None:
            return
        if self.safety.paused.get(device):
            return

        # build full-device color array: default black, apply petal zones
        zone_count = {
            "keyboard": self.canvas.keyboard_zones,
            "ram1": self.canvas.ram1_zones,
            "ram2": self.canvas.ram2_zones,
            "mouse": self.canvas.mouse_zones,
        }[device]
        colors = [(0, 0, 0)] * zone_count
        for zone, r, g, b in zone_frames:
            if 0 <= zone < zone_count:
                colors[zone] = self.safety.clamp_brightness((r, g, b))

        try:
            if device == "keyboard":
                self.engine.keyboard_zones(eng_dev, colors)
            elif device == "mouse":
                self.engine.write_mouse(eng_dev, colors[0] if colors else (0, 0, 0))
            elif device in ("ram1", "ram2"):
                self.engine.ram_zones(eng_dev, colors)
            self.safety.note_write(device, now)
        except Exception as exc:  # noqa: BLE001 — hardware is flaky, note and pause
            self.safety.note_error(device)
