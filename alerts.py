"""Threshold alerts, evaluated by the backend once per sample.

A condition must hold for SUSTAIN_S seconds before it raises (so one-second
spikes don't alert), and must fall below its threshold minus a small margin
for CLEAR_S seconds before it clears (so it doesn't flap on the boundary).
"""
import time
from collections import deque

SUSTAIN_S = 5
CLEAR_S = 10
LEVELS = {None: 0, "warning": 1, "critical": 2}
_NONE = object()   # "no pending change" (None already means "clear")


def _vram_pct(s):
    g = s.get("gpu") or {}
    tot = s.get("_vram_total")
    return g["vram_used_gb"] / tot * 100 if tot and g.get("vram_used_gb") is not None else None


# id, name, value getter, warn, crit, hysteresis margin, message format
# AMD Radeon: edge ("GPU Core") temp is the main reading; the hot spot (junction) runs
# 15-25 °C hotter by design and the card throttles at 110 °C there.
RULES = [
    ("gpu_temp", "GPU temperature", lambda s: (s.get("gpu") or {}).get("temp"), 80, 88, 2, "GPU at {v:.0f} °C"),
    ("gpu_hotspot", "GPU hot spot", lambda s: (s.get("gpu") or {}).get("hotspot"), 100, 107, 2,
     "GPU hot spot at {v:.0f} °C: it slows down at 110"),
    ("cpu_temp", "CPU temperature", lambda s: s["cpu"].get("temp"), 80, 87, 2, "CPU at {v:.0f} °C"),
    ("vram", "VRAM", _vram_pct, 95, None, 2, "VRAM {v:.0f}% full: expect stutter"),
    ("ram", "RAM", lambda s: s["mem"].get("percent"), 92, None, 2, "RAM {v:.0f}% full"),
]


class Alerts:
    def __init__(self, vram_total_gb=None):
        self.vram_total = vram_total_gb
        self.state = {r[0]: {"level": None, "cand": _NONE, "since": None, "msg": ""} for r in RULES}
        self.log = deque(maxlen=30)
        self.seq = 0

    @staticmethod
    def _level(v, warn, crit, margin=0):
        if v is None:
            return None
        if crit is not None and v >= crit - margin:
            return "critical"
        if warn is not None and v >= warn - margin:
            return "warning"
        return None

    def update(self, s, now=None):
        now = now or time.time()
        s = {**s, "_vram_total": self.vram_total}
        for rid, name, get, warn, crit, margin, fmt in RULES:
            st = self.state[rid]
            v = get(s)
            raw = self._level(v, warn, crit)
            # hysteresis: while an alert is active, measure against threshold minus margin
            held = self._level(v, warn, crit, margin) if st["level"] else raw
            target = raw if LEVELS[raw] > LEVELS[st["level"]] else held
            if target == st["level"]:
                st["cand"], st["since"] = _NONE, None
                if st["level"] and v is not None:
                    st["msg"] = fmt.format(v=v)
                continue
            if target != st["cand"]:
                st["cand"], st["since"] = target, now
            wait = SUSTAIN_S if LEVELS[target] > LEVELS[st["level"]] else CLEAR_S
            if now - st["since"] >= wait:
                rising = LEVELS[target] > LEVELS[st["level"]]
                st["level"], st["cand"], st["since"] = target, _NONE, None
                st["msg"] = fmt.format(v=v) if v is not None else name
                if rising:
                    self.seq += 1
                    self.log.append({"seq": self.seq, "t": round(now, 1), "id": rid, "name": name,
                                     "level": target, "msg": st["msg"]})
                elif target is None:
                    self.log.append({"seq": None, "t": round(now, 1), "id": rid, "name": name,
                                     "level": "cleared", "msg": f"{name} back to normal"})
        active = [{"id": rid, "level": st["level"], "msg": st["msg"]}
                  for rid, st in self.state.items() if st["level"]]
        active.sort(key=lambda a: -LEVELS[a["level"]])
        return {"active": active, "log": list(self.log)[-8:], "seq": self.seq}
