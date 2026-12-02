"""Falling-petals effect for Sakura hardware.

Pure logic: takes a Canvas describing your devices, returns a new frame of
per-device RGB colors. No hardware writes here — testable with a fake Canvas.

A "petal" is a single zone lighting up sakura pink (#f478d7) at ~30% brightness
for one frame, then fading out over 2-3 frames. Petals spawn at random columns
on the keyboard, drift down RAM sticks zone-by-zone, and pulse once on the mouse.

Max 3 petals active across all hardware. Dim, subtle — not a strobe.
"""

import math
import random
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

# Sakura pink, dimmed
PETAL_COLOR = (244, 120, 215)
MAX_BRIGHTNESS = 0.30
FADE_FRAMES = 3
MAX_PETALS = 3


@dataclass
class Petal:
    device: str          # 'keyboard' | 'ram1' | 'ram2' | 'mouse'
    zone: int            # zone index on that device
    frame: int           # 0 = just spawned, FADE_FRAMES-1 = last visible frame
    spawn_time: float


@dataclass
class Canvas:
    """Description of your hardware layout. Zone counts come from discovery."""
    keyboard_zones: int = 10
    ram1_zones: int = 10
    ram2_zones: int = 10
    mouse_zones: int = 1


class PetalEffect:
    def __init__(self, canvas: Canvas, rng: Optional[random.Random] = None):
        self.canvas = canvas
        self.rng = rng or random.Random()
        self.petals: List[Petal] = []
        self.last_spawn: Dict[str, float] = {}
        self.color = PETAL_COLOR

    def set_color(self, color: Tuple[int, int, int]) -> None:
        self.color = tuple(max(0, min(255, int(c))) for c in color)

    def step(self, now: float) -> Dict[str, List[Tuple[int, int, int]]]:
        """Advance one frame. Returns {device: [(zone, r, g, b), ...]}."""
        frames: Dict[str, List[Tuple[int, int, int]]] = {
            "keyboard": [],
            "ram1": [],
            "ram2": [],
            "mouse": [],
        }

        # age existing petals
        alive: List[Petal] = []
        for p in self.petals:
            p.frame += 1
            if p.frame < FADE_FRAMES:
                alive.append(p)
        self.petals = alive

        # spawn new petals (they appear in this frame)
        if len(self.petals) < MAX_PETALS and self._should_spawn(now):
            self._spawn(now)

        # render all alive petals (including newly spawned)
        for p in self.petals:
            fade = 1.0 - (p.frame / FADE_FRAMES)
            brightness = MAX_BRIGHTNESS * fade
            rgb = tuple(int(c * brightness) for c in self.color)
            frames[p.device].append((p.zone, *rgb))

        return frames

    def _should_spawn(self, now: float) -> bool:
        # irregular intervals: 0.4s to 1.2s between spawns per device type
        devices = ["keyboard", "ram1", "ram2", "mouse"]
        for dev in devices:
            last = self.last_spawn.get(dev, 0.0)
            interval = self.rng.uniform(0.4, 1.2)
            if now - last >= interval:
                self.last_spawn[dev] = now
                return True
        return False

    def _spawn(self, now: float) -> None:
        choice = self.rng.choice(["keyboard", "ram1", "ram2", "mouse"])
        if choice == "keyboard":
            zone = self.rng.randrange(self.canvas.keyboard_zones)
        elif choice == "ram1":
            zone = self.rng.randrange(self.canvas.ram1_zones)
        elif choice == "ram2":
            zone = self.rng.randrange(self.canvas.ram2_zones)
        else:
            zone = 0
        self.petals.append(Petal(choice, zone, 0, now))


def blend_color(base: Tuple[int, int, int], overlay: Tuple[int, int, int], alpha: float) -> Tuple[int, int, int]:
    return tuple(int(b * (1 - alpha) + o * alpha) for b, o in zip(base, overlay))
