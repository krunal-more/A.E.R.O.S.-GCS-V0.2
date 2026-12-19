"""Per-drone Black Box telemetry ring buffer and CSV exporter."""
from __future__ import annotations

import csv
import io
import time
from collections import defaultdict, deque
from typing import Deque, Dict, List

from .swarm_engine import DroneState


class BlackBoxLogger:
    def __init__(self, max_frames_per_drone: int = 2000):
        self._logs: Dict[str, Deque[dict]] = defaultdict(lambda: deque(maxlen=max_frames_per_drone))

    def record(self, d: DroneState) -> None:
        self._logs[d.uid].append({
            "ts": round(time.time(), 2),
            "callsign": d.callsign,
            "group_id": d.group_id,
            "role": d.role,
            "lat": round(d.lat, 6),
            "lon": round(d.lon, 6),
            "alt_m": round(d.alt_m, 2),
            "speed_ms": round(d.speed_ms, 2),
            "battery_pct": round(d.battery_pct, 1),
            "signal_pct": d.signal_pct,
            "mode": d.mode,
            "online": d.online,
        })

    def frame_count(self, uid: str) -> int:
        return len(self._logs[uid])

    def export_csv(self, uids: List[str]) -> str:
        buf = io.StringIO()
        fields = [
            "ts", "callsign", "group_id", "role", "lat", "lon",
            "alt_m", "speed_ms", "battery_pct", "signal_pct", "mode", "online"
        ]
        writer = csv.DictWriter(buf, fieldnames=fields)
        writer.writeheader()
        for uid in uids:
            for row in self._logs.get(uid, []):
                writer.writerow(row)
        return buf.getvalue()
