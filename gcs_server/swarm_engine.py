"""A.E.R.O.S. Dynamic Swarm Partitioning & Tactical Geometry Engine."""
from __future__ import annotations

import math
import time
from dataclasses import dataclass, field, asdict
from typing import Dict, List, Optional, Tuple


NATO_CALLSIGNS = [
    "ALPHA", "BRAVO", "CHARLIE", "DELTA", "ECHO",
    "FOXTROT", "GOLF", "HOTEL", "INDIA", "JULIET",
]
GROUP_COLORS = ["#38BDF8", "#10B981", "#F59E0B", "#A855F7", "#F43F5E", "#14B8A6"]


@dataclass
class DroneState:
    uid: str
    sysid: int
    callsign: str
    role: str = "RECON"          # RECON | RELAY | STRIKE | EW-JAM | HEAVY
    group_id: str = "POOL"       # POOL or SwarmGroup.group_id
    is_leader: bool = False
    online: bool = True
    armed: bool = False
    mode: str = "LOITER"
    lat: float = 34.1650
    lon: float = 77.5840
    alt_m: float = 0.0
    target_alt_m: float = 0.0
    speed_ms: float = 0.0
    heading_deg: float = 0.0
    battery_pct: float = 100.0
    signal_pct: int = 100
    last_heartbeat: float = field(default_factory=time.time)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class SwarmGroup:
    group_id: str
    name: str
    color: str
    alt_min_m: float
    alt_max_m: float
    leader_uid: Optional[str] = None

    def to_dict(self) -> dict:
        return asdict(self)


class SwarmEngine:
    """Manages exclusive drone->group membership, leader election, and tactical macros."""

    def __init__(self, home_lat: float = 34.1650, home_lon: float = 77.5840):
        self.home_lat = home_lat
        self.home_lon = home_lon
        self.drones: Dict[str, DroneState] = {}
        self.groups: Dict[str, SwarmGroup] = {}
        self._seq = 1

    # --- Fleet Discovery & Management ---
    def register_or_update_drone(
        self,
        sysid: int,
        callsign: Optional[str] = None,
        role: str = "RECON",
        group_id: str = "POOL",
        lat: Optional[float] = None,
        lon: Optional[float] = None,
    ) -> DroneState:
        uid = f"sysid_{sysid}"
        if uid in self.drones:
            d = self.drones[uid]
            d.online = True
            d.last_heartbeat = time.time()
            return d

        name = (callsign or f"AERO-{sysid:02d}").upper()
        offset = self._seq
        self._seq += 1
        d = DroneState(
            uid=uid,
            sysid=sysid,
            callsign=name,
            role=role,
            group_id=group_id if (group_id == "POOL" or group_id in self.groups) else "POOL",
            lat=lat if lat is not None else self.home_lat + offset * 0.00012,
            lon=lon if lon is not None else self.home_lon + offset * 0.00012,
        )
        self.drones[uid] = d
        if d.group_id != "POOL":
            self.elect_leader(d.group_id)
        return d

    def edit_drone(
        self,
        uid: str,
        callsign: Optional[str] = None,
        role: Optional[str] = None,
        online: Optional[bool] = None,
    ) -> DroneState:
        if uid not in self.drones:
            raise KeyError(f"Unknown drone uid: {uid}")
        d = self.drones[uid]
        if callsign:
            d.callsign = callsign.strip().upper()
        if role:
            d.role = role.strip().upper()
        if online is not None:
            d.online = online
            if not online:
                d.mode = "OFFLINE"
                d.speed_ms = 0.0
        if d.group_id != "POOL":
            self.elect_leader(d.group_id)
        return d

    # --- Dynamic 2-Step Group Partitioning ---
    def create_group(
        self,
        name: Optional[str] = None,
        color: Optional[str] = None,
        alt_min_m: Optional[float] = None,
        alt_max_m: Optional[float] = None,
        drone_uids: Optional[List[str]] = None,
    ) -> SwarmGroup:
        used = {g.name for g in self.groups.values()}
        chosen_name = (name or next((n for n in NATO_CALLSIGNS if n not in used), f"SWARM-{len(self.groups)+1}")).upper()
        gid = chosen_name
        if alt_min_m is None:
            max_ceil = max((g.alt_max_m for g in self.groups.values()), default=10.0)
            alt_min_m = min(100.0, max_ceil + 5.0)
        if alt_max_m is None or alt_max_m <= alt_min_m:
            alt_max_m = min(120.0, alt_min_m + 15.0)
        chosen_color = color or GROUP_COLORS[len(self.groups) % len(GROUP_COLORS)]

        grp = SwarmGroup(
            group_id=gid,
            name=chosen_name,
            color=chosen_color,
            alt_min_m=alt_min_m,
            alt_max_m=alt_max_m,
        )
        self.groups[gid] = grp
        if drone_uids:
            self.assign_drones(gid, drone_uids)
        return grp

    def assign_drones(self, group_id: str, drone_uids: List[str]) -> List[DroneState]:
        if group_id != "POOL" and group_id not in self.groups:
            raise KeyError(f"Unknown group: {group_id}")
        touched_groups = set()
        moved: List[DroneState] = []
        for uid in drone_uids:
            d = self.drones.get(uid)
            if not d:
                continue
            if d.group_id != "POOL":
                touched_groups.add(d.group_id)
            d.group_id = group_id
            if group_id == "POOL":
                d.is_leader = False
            moved.append(d)
        for old_gid in touched_groups:
            self.elect_leader(old_gid)
        if group_id != "POOL":
            self.elect_leader(group_id)
        return moved

    def dissolve_group(self, group_id: str) -> int:
        if group_id not in self.groups:
            raise KeyError(f"Unknown group: {group_id}")
        members = self.get_group_drones(group_id)
        for d in members:
            d.group_id = "POOL"
            d.is_leader = False
        del self.groups[group_id]
        return len(members)

    def get_group_drones(self, group_id: str) -> List[DroneState]:
        if group_id == "ALL":
            return list(self.drones.values())
        return [d for d in self.drones.values() if d.group_id == group_id]

    def elect_leader(self, group_id: str) -> Optional[str]:
        grp = self.groups.get(group_id)
        if not grp:
            return None
        members = self.get_group_drones(group_id)
        for d in members:
            d.is_leader = False
        online_members = [d for d in members if d.online]
        if not online_members:
            grp.leader_uid = None
            return None
        best = max(online_members, key=lambda d: (d.signal_pct + d.battery_pct))
        best.is_leader = True
        grp.leader_uid = best.uid
        return best.uid

    # --- Tactical Geometry Computations ---
    def compute_formation_targets(
        self,
        drones: List[DroneState],
        center_lat: float,
        center_lon: float,
        base_alt_m: float,
        spacing_m: float = 8.0,
        stagger_m: float = 2.0,
    ) -> Dict[str, Tuple[float, float, float]]:
        """Grid formation around target coordinate with vertical altitude stagger."""
        if not drones:
            return {}
        deg_lat = spacing_m / 111320.0
        deg_lon = spacing_m / (111320.0 * max(0.2, math.cos(math.radians(center_lat))))
        cols = math.ceil(math.sqrt(len(drones)))
        rows = math.ceil(len(drones) / cols)
        plan: Dict[str, Tuple[float, float, float]] = {}
        for idx, d in enumerate(drones):
            r = (idx // cols) - (rows - 1) / 2.0
            c = (idx % cols) - (cols - 1) / 2.0
            alt = min(120.0, base_alt_m + (idx % 5) * stagger_m)
            plan[d.uid] = (center_lat + r * deg_lat, center_lon + c * deg_lon, alt)
        return plan

    def compute_relay_chain(
        self,
        drones: List[DroneState],
        target_lat: float,
        target_lon: float,
        base_alt_m: float = 20.0,
        stagger_m: float = 4.0,
    ) -> Dict[str, Tuple[float, float, float]]:
        """Linear multi-hop RF relay chain from GCS Home to target coordinate."""
        if not drones:
            return {}
        n = len(drones)
        plan: Dict[str, Tuple[float, float, float]] = {}
        for idx, d in enumerate(drones):
            frac = (idx + 1) / n
            lat = self.home_lat + (target_lat - self.home_lat) * frac
            lon = self.home_lon + (target_lon - self.home_lon) * frac
            alt = min(120.0, base_alt_m + idx * stagger_m)
            plan[d.uid] = (lat, lon, alt)
        return plan

    def compute_zone_split(
        self,
        drones: List[DroneState],
        min_lat: float,
        min_lon: float,
        max_lat: float,
        max_lon: float,
        base_alt_m: float = 20.0,
        stagger_m: float = 2.0,
    ) -> List[dict]:
        """Splits an operator-drawn bounding box into N non-overlapping parallel lanes."""
        if not drones:
            return []
        lo_lat, hi_lat = min(min_lat, max_lat), max(min_lat, max_lat)
        lo_lon, hi_lon = min(min_lon, max_lon), max(min_lon, max_lon)
        lane_w = max(0.0001, (hi_lon - lo_lon) / len(drones))
        lanes = []
        for idx, d in enumerate(drones):
            l1 = lo_lon + idx * lane_w
            l2 = l1 + lane_w
            mid_lon = (l1 + l2) / 2.0
            alt = min(120.0, base_alt_m + (idx % 5) * stagger_m)
            lanes.append({
                "uid": d.uid,
                "callsign": d.callsign,
                "lane_index": idx + 1,
                "bounds": [[lo_lat, l1], [hi_lat, l2]],
                "waypoints": [
                    {"lat": lo_lat, "lon": mid_lon, "alt": alt},
                    {"lat": hi_lat, "lon": mid_lon, "alt": alt},
                ],
            })
        return lanes

    def check_proximity_status(self, min_safe_m: float = 4.0) -> str:
        """Checks 3D inter-drone separation across all online armed drones."""
        active = [d for d in self.drones.values() if d.online and d.armed]
        for i in range(len(active)):
            for j in range(i + 1, len(active)):
                a, b = active[i], active[j]
                dy = (a.lat - b.lat) * 111320.0
                dx = (a.lon - b.lon) * 111320.0 * math.cos(math.radians(a.lat))
                dz = a.alt_m - b.alt_m
                if math.sqrt(dx * dx + dy * dy + dz * dz) < min_safe_m:
                    return "WARN_PROXIMITY"
        return "SAFE"

    def snapshot(self) -> dict:
        return {
            "timestamp": time.time(),
            "proximity": self.check_proximity_status(),
            "groups": [g.to_dict() for g in self.groups.values()],
            "drones": [d.to_dict() for d in self.drones.values()],
        }
