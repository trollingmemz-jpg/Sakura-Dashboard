"""Safety guards for Sakura hardware effects.

Prevents accidental strobes, runaway brightness, and error loops when running
on real hardware at 4 AM.
"""

import time


class SafetyLimiter:
    def __init__(self, max_brightness: float = 0.40, min_frame_interval_ms: float = 100.0,
                 max_write_errors: int = 3):
        self.max_brightness = max_brightness
        self.min_frame_interval_ms = min_frame_interval_ms
        self.max_write_errors = max_write_errors
        self.last_write: Dict[str, float] = {}
        self.write_errors: Dict[str, int] = {}
        self.paused: Dict[str, bool] = {}

    def clamp_brightness(self, rgb: Tuple[int, int, int]) -> Tuple[int, int, int]:
        scale = min(1.0, self.max_brightness)
        return tuple(int(c * scale) for c in rgb)

    def can_write(self, device: str, now: float) -> bool:
        if self.paused.get(device):
            return False
        last = self.last_write.get(device, 0.0)
        return (now - last) * 1000.0 >= self.min_frame_interval_ms

    def note_write(self, device: str, now: float) -> None:
        self.last_write[device] = now
        self.write_errors[device] = 0

    def note_error(self, device: str) -> None:
        self.write_errors[device] = self.write_errors.get(device, 0) + 1
        if self.write_errors[device] >= self.max_write_errors:
            self.paused[device] = True

    def reset_errors(self, device: str) -> None:
        self.write_errors[device] = 0
        self.paused[device] = False


from typing import Dict, Tuple
