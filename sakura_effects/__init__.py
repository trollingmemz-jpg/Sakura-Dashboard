"""Sakura effects: music/idle state machine and falling-petals hardware effect.

Experimental. Lives on the linux branch only. main is untouched.

Reuses native_engine.Engine for actual hardware writes. The effect logic itself
is pure and testable without any RGB hardware attached.
"""

from .state_machine import EffectStateMachine, Mode
from .petal_effect import PetalEffect, Canvas
from .safety import SafetyLimiter

__all__ = ["EffectStateMachine", "Mode", "PetalEffect", "Canvas", "SafetyLimiter"]
