"""The mic as a gear stick: which way your hand pulls it, and how the button follows. No window here, only the numbers.

One press can go up, back to the middle, left, back, up again: nothing is decided until you let go, and what counts is the
slot the stick is in at that moment. Letting go in the middle does nothing."""
from __future__ import annotations

import math
from typing import Optional

DIRS = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}


class GearStick:
    # in the bar's own units (multiplied by the screen's scale)
    DEAD = 9            # this close to the middle is the middle
    ENGAGE = 26         # pulled this far, it drops into the slot...
    HOLD = 18           # ...and stays there until it is back to here, so it never flickers at the edge
    REACH = 40          # pulling further than this is not remembered: coming back answers at once
    SLACK = 10          # sideways wobble allowed inside a slot
    TRAVEL = 13         # how far the button itself moves

    def __init__(self, x: float, y: float, scale: float = 1.0):
        self.k = scale
        self.ox, self.oy = x, y                         # where the middle is, on the screen
        self.axis: Optional[str] = None                 # "x" or "y": it only moves along the cross
        self.slot: Optional[str] = None
        self.dragged = False                            # it left the middle at least once: this is not a click
        self.held = True
        self.want = (0.0, 0.0)
        self.kx = self.ky = self.vx = self.vy = 0.0     # the button now: offset and speed

    def move(self, px: float, py: float) -> Optional[str]:
        """The hand is at (px, py). Returns the slot it is in, or None for the middle."""
        k = self.k
        dx, dy = px - self.ox, py - self.oy
        lim_x = lim_y = self.REACH * k
        if self.slot in ("up", "down") and abs(dy) >= self.HOLD * k:
            lim_x = self.SLACK * k
        elif self.slot in ("left", "right") and abs(dx) >= self.HOLD * k:
            lim_y = self.SLACK * k
        cx, cy = max(-lim_x, min(lim_x, dx)), max(-lim_y, min(lim_y, dy))
        self.ox, self.oy = px - cx, py - cy             # the middle comes along when the hand goes past the end
        ax, ay = abs(cx), abs(cy)
        if max(ax, ay) <= self.DEAD * k:
            self.axis = None
        elif self.axis is None:
            self.axis = "x" if ax > ay else "y"
        elif self.axis == "x" and ay > ax + 4 * k:
            self.axis = "y"
        elif self.axis == "y" and ax > ay + 4 * k:
            self.axis = "x"
        if self.axis is None:
            self.slot, self.want = None, (0.0, 0.0)
            return None
        self.dragged = True
        along = cx if self.axis == "x" else cy
        way = ("right" if along > 0 else "left") if self.axis == "x" else ("down" if along > 0 else "up")
        in_slot = abs(along) >= (self.HOLD if way == self.slot else self.ENGAGE) * k
        self.slot = way if in_slot else None
        # it resists a little, then drops in: that jump is the "click" of the gear
        far = self.TRAVEL * k * (1.0 if in_slot else 0.6 * min(1.0, abs(along) / (self.ENGAGE * k)))
        ux, uy = DIRS[way]
        self.want = (ux * far, uy * far)
        return self.slot

    def release(self) -> Optional[str]:
        """The hand let go: the slot that was chosen (None in the middle). The button springs back by itself."""
        slot, self.slot, self.axis, self.want, self.held = self.slot, None, None, (0.0, 0.0), False
        return slot

    def step(self, dt: float, instant: bool = False) -> bool:
        """Moves the button on by `dt` seconds. False once it is at rest in the middle after the hand let go."""
        if instant:
            (self.kx, self.ky), self.vx, self.vy = self.want, 0.0, 0.0
            return self.held
        w, z = (46.0, 0.72) if self.held else (30.0, 0.55)      # quick under the hand; a small bounce when let go
        left = min(max(dt, 0.0), 0.06)
        while left > 1e-6:
            h = min(left, 0.004)
            left -= h
            tx, ty = self.want
            near = 2.5 * self.k
            if tx and abs(self.ky) > near:                       # to change direction it goes through the middle, like a gate
                tx = 0.0
            elif ty and abs(self.kx) > near:
                ty = 0.0
            self.vx += (w * w * (tx - self.kx) - 2 * z * w * self.vx) * h
            self.vy += (w * w * (ty - self.ky) - 2 * z * w * self.vy) * h
            self.kx += self.vx * h
            self.ky += self.vy * h
        if not self.held and math.hypot(self.kx, self.ky) < 0.4 and math.hypot(self.vx, self.vy) < 12:
            self.kx = self.ky = self.vx = self.vy = 0.0
            return False
        return True
