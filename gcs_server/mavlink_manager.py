"""Multi-UAV MAVLink2 Manager for ArduPilot SITL and Live Radxa B.A.T.M.A.N. Mesh."""
from __future__ import annotations

import logging
import threading
import time
from typing import Dict, List, Optional

from .swarm_engine import SwarmEngine

logger = logging.getLogger("aeros.mavlink")

try:
    from pymavlink import mavutil
    HAS_PYMAVLINK = True
except ImportError:
    mavutil = None
    HAS_PYMAVLINK = False


class MavlinkManager:
    """Listens on UDP endpoints, auto-discovers drones by SYSID, and dispatches ArduPilot commands."""

    def __init__(self, engine: SwarmEngine, endpoints: List[str], heartbeat_timeout_s: float = 5.0):
        self.engine = engine
        self.endpoints = endpoints
        self.heartbeat_timeout_s = heartbeat_timeout_s
        self._conns: Dict[int, object] = {}  # sysid -> mavutil connection
        self._listeners: List[object] = []
        self._running = False
        self._threads: List[threading.Thread] = []

    def start(self) -> None:
        if not HAS_PYMAVLINK:
            logger.warning("pymavlink not installed — running in dry-run command mode (install pymavlink for SITL/Hardware).")
            return
        self._running = True
        for ep in self.endpoints:
            t = threading.Thread(target=self._listen_loop, args=(ep,), daemon=True)
            t.start()
            self._threads.append(t)

    def stop(self) -> None:
        self._running = False

    def _listen_loop(self, endpoint: str) -> None:
        try:
            conn = mavutil.mavlink_connection(endpoint, autoreconnect=True)
            self._listeners.append(conn)
            logger.info("Listening for MAVLink2 heartbeats on %s", endpoint)
        except Exception as exc:
            logger.error("Failed opening MAVLink endpoint %s: %s", endpoint, exc)
            return

        while self._running:
            msg = conn.recv_match(blocking=True, timeout=0.5)
            if msg is None:
                self._check_timeouts()
                continue
            sysid = msg.get_srcSystem()
            if sysid == 0 or sysid == 255:
                continue
            self._conns[sysid] = conn
            d = self.engine.register_or_update_drone(sysid=sysid)
            mtype = msg.get_type()
            if mtype == "HEARTBEAT":
                d.armed = bool(msg.base_mode & mavutil.mavlink.MAV_MODE_FLAG_SAFETY_ARMED)
                d.mode = mavutil.mode_string_v10(msg)
                d.last_heartbeat = time.time()
                d.online = True
            elif mtype == "GLOBAL_POSITION_INT":
                d.lat = msg.lat / 1e7
                d.lon = msg.lon / 1e7
                d.alt_m = msg.relative_alt / 1000.0
                d.heading_deg = msg.hdg / 100.0
            elif mtype == "VFR_HUD":
                d.speed_ms = float(msg.groundspeed)
            elif mtype == "SYS_STATUS":
                if msg.battery_remaining >= 0:
                    d.battery_pct = float(msg.battery_remaining)

    def _check_timeouts(self) -> None:
        now = time.time()
        for d in self.engine.drones.values():
            if d.online and (now - d.last_heartbeat) > self.heartbeat_timeout_s:
                d.online = False
                d.mode = "OFFLINE"

    def _conn_for(self, sysid: int):
        return self._conns.get(sysid)

    # --- ArduPilot Copter MAVLink2 Command Primitives ---
    def set_mode(self, sysid: int, mode_name: str) -> bool:
        conn = self._conn_for(sysid)
        if not conn or not HAS_PYMAVLINK:
            return False
        mode_map = conn.mode_mapping()
        if mode_name not in mode_map:
            return False
        conn.mav.set_mode_send(sysid, mavutil.mavlink.MAV_MODE_FLAG_CUSTOM_MODE_ENABLED, mode_map[mode_name])
        return True

    def arm_and_takeoff(self, sysid: int, alt_m: float) -> bool:
        conn = self._conn_for(sysid)
        if not conn or not HAS_PYMAVLINK:
            return False
        self.set_mode(sysid, "GUIDED")
        conn.mav.command_long_send(
            sysid, 1, mavutil.mavlink.MAV_CMD_COMPONENT_ARM_DISARM,
            0, 1, 0, 0, 0, 0, 0, 0
        )
        conn.mav.command_long_send(
            sysid, 1, mavutil.mavlink.MAV_CMD_NAV_TAKEOFF,
            0, 0, 0, 0, 0, 0, 0, float(alt_m)
        )
        return True

    def goto_global(self, sysid: int, lat: float, lon: float, alt_m: float) -> bool:
        conn = self._conn_for(sysid)
        if not conn or not HAS_PYMAVLINK:
            return False
        self.set_mode(sysid, "GUIDED")
        type_mask = 0b0000111111111000  # position only
        conn.mav.set_position_target_global_int_send(
            0, sysid, 1,
            mavutil.mavlink.MAV_FRAME_GLOBAL_RELATIVE_ALT_INT,
            type_mask,
            int(lat * 1e7), int(lon * 1e7), float(alt_m),
            0, 0, 0, 0, 0, 0, 0, 0
        )
        return True

    def send_manual_velocity(self, sysid: int, vx: float, vy: float, vz: float, yaw_rate: float) -> bool:
        """Maps GCS Mode-2 joysticks / WASD+Arrows to MAVLink BODY_NED velocity setpoints."""
        conn = self._conn_for(sysid)
        if not conn or not HAS_PYMAVLINK:
            return False
        type_mask = 0b0000011111000111  # velocity + yaw_rate
        conn.mav.set_position_target_local_ned_send(
            0, sysid, 1,
            mavutil.mavlink.MAV_FRAME_BODY_OFFSET_NED,
            type_mask,
            0, 0, 0,
            float(vx), float(vy), float(vz),
            0, 0, 0, 0, float(yaw_rate)
        )
        return True

    def rtl(self, sysid: int) -> bool:
        return self.set_mode(sysid, "RTL")

    def land(self, sysid: int) -> bool:
        return self.set_mode(sysid, "LAND")

    def emergency_kill(self, sysid: int) -> bool:
        """Force motor disarm (MAV_CMD_COMPONENT_ARM_DISARM with magic param2=21196)."""
        conn = self._conn_for(sysid)
        if not conn or not HAS_PYMAVLINK:
            return False
        conn.mav.command_long_send(
            sysid, 1, mavutil.mavlink.MAV_CMD_COMPONENT_ARM_DISARM,
            0, 0, 21196, 0, 0, 0, 0, 0
        )
        return True
