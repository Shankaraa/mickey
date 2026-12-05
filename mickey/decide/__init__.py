"""Fast typed decisions (Jev-style "System One"): pick the next action from a fixed set of on-screen options in one
forward pass, with calibrated confidence. See layer.py for how it fits into the agent."""

from .layer import DecideLayer, build_layer
from .options import Decision, Option

__all__ = ["DecideLayer", "build_layer", "Decision", "Option"]
