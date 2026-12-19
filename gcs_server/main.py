"""A.E.R.O.S. Unified GCS v0.2 — Hardened FastAPI REST + 10Hz WebSocket Backend."""
from __future__ import annotations

import asyncio
import secrets
from pathlib import Path
from typing import List, Optional

import yaml
from fastapi import Cookie, FastAPI, HTTPException, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, PlainTextResponse
from pydantic import BaseModel

from .blackbox_logger import BlackBoxLogger
from .mavlink_manager import MavlinkManager
from .swarm_engine import SwarmEngine

ROOT = Path(__file__).resolve().parent.parent
CFG = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
HARDENED = bool(CFG.get("security", {}).get("production_hardening", True))
REQUIRE_COOKIE = bool(CFG.get("security", {}).get("require_session_cookie", True))
SESSION_TOKEN = secrets.token_urlsafe(32)

app = FastAPI(
    title="A.E.R.O.S. Unified GCS",
    version="0.2.0",
    docs_url=None if HARDENED else "/docs",
    redoc_url=None if HARDENED else "/redoc",
    openapi_url=None if HARDENED else "/openapi.json",
)

engine = SwarmEngine(home_lat=CFG["home"]["lat"], home_lon=CFG["home"]["lon"])
blackbox = BlackBoxLogger()
mavlink = MavlinkManager(
    engine,
    endpoints=CFG["mavlink"]["listen_endpoints"],
    heartbeat_timeout_s=CFG["mavlink"]["heartbeat_timeout_s"],
)


@app.middleware("http")
async def security_middleware(request: Request, call_next):
    path = request.url.path
    if REQUIRE_COOKIE and path.startswith("/api/"):
        tok = request.cookies.get("aeros_sid") or request.headers.get("X-AEROS-TOKEN")
        if tok != SESSION_TOKEN:
            return PlainTextResponse("Unauthorized", status_code=401)
    response: Response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Cache-Control"] = "no-store"
    return response


class ConnectDroneReq(BaseModel):
    sysid: int
    callsign: Optional[str] = None
    role: str = "RECON"
    group_id: str = "POOL"


class EditDroneReq(BaseModel):
    callsign: Optional[str] = None
    role: Optional[str] = None
    online: Optional[bool] = None


class CreateGroupReq(BaseModel):
    name: Optional[str] = None
    color: Optional[str] = None
    alt_min_m: Optional[float] = None
    alt_max_m: Optional[float] = None
    drone_uids: List[str] = []


class AssignReq(BaseModel):
    drone_uids: List[str]


class GotoReq(BaseModel):
    scope_group: Optional[str] = None
    drone_uids: Optional[List[str]] = None
    lat: float
    lon: float
    alt_m: float = 20.0
    spacing_m: float = 8.0
    stagger_m: float = 2.0


class ManualVelReq(BaseModel):
    uid: str
    vx: float
    vy: float
    vz: float
    yaw_rate: float


class ZoneSplitReq(BaseModel):
    scope_group: str = "ALPHA"
    min_lat: float
    min_lon: float
    max_lat: float
    max_lon: float
    stagger_m: float = 2.0


class RelayChainReq(BaseModel):
    scope_group: str = "ALPHA"
    target_lat: float
    target_lon: float
    stagger_m: float = 4.0


@app.on_event("startup")
async def _startup() -> None:
    mavlink.start()


@app.on_event("shutdown")
async def _shutdown() -> None:
    mavlink.stop()


@app.get("/", response_class=HTMLResponse)
def serve_gcs_ui():
    idx = ROOT / "frontend" / "index.html"
    if not idx.exists():
        raise HTTPException(status_code=500, detail="Frontend bundle missing")
    resp = HTMLResponse(content=idx.read_text(encoding="utf-8"))
    resp.set_cookie(
        key="aeros_sid",
        value=SESSION_TOKEN,
        httponly=True,
        samesite="strict",
    )
    return resp


@app.get("/api/fleet")
def get_fleet():
    return engine.snapshot()


@app.post("/api/drones/connect")
def connect_drone(req: ConnectDroneReq):
    return engine.register_or_update_drone(req.sysid, req.callsign, req.role, req.group_id).to_dict()


@app.patch("/api/drones/{uid}")
def edit_drone(uid: str, req: EditDroneReq):
    try:
        return engine.edit_drone(uid, req.callsign, req.role, req.online).to_dict()
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.post("/api/groups")
def create_group(req: CreateGroupReq):
    return engine.create_group(req.name, req.color, req.alt_min_m, req.alt_max_m, req.drone_uids).to_dict()


@app.post("/api/groups/{gid}/assign")
def assign_group(gid: str, req: AssignReq):
    try:
        moved = engine.assign_drones(gid, req.drone_uids)
        return {"group_id": gid, "assigned": len(moved)}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.delete("/api/groups/{gid}")
def dissolve_group(gid: str):
    try:
        return {"dissolved": gid, "returned_to_pool": engine.dissolve_group(gid)}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


def _resolve_targets(scope_group: Optional[str], drone_uids: Optional[List[str]]):
    if drone_uids:
        return [engine.drones[u] for u in drone_uids if u in engine.drones and engine.drones[u].online]
    if scope_group:
        return [d for d in engine.get_group_drones(scope_group) if d.online]
    return [d for d in engine.drones.values() if d.online]


@app.post("/api/cmd/takeoff")
def cmd_takeoff(scope_group: Optional[str] = None, alt_m: float = 18.0, stagger_m: float = 2.0):
    targets = _resolve_targets(scope_group, None)
    for idx, d in enumerate(targets):
        tgt_alt = min(120.0, alt_m + (idx % 5) * stagger_m)
        d.armed = True
        d.mode = "GUIDED"
        d.target_alt_m = tgt_alt
        mavlink.arm_and_takeoff(d.sysid, tgt_alt)
    return {"command": "TAKEOFF", "units": len(targets)}


@app.post("/api/cmd/goto")
def cmd_goto(req: GotoReq):
    targets = _resolve_targets(req.scope_group, req.drone_uids)
    plan = engine.compute_formation_targets(targets, req.lat, req.lon, req.alt_m, req.spacing_m, req.stagger_m)
    for d in targets:
        lat, lon, alt = plan[d.uid]
        d.mode = "GUIDED"
        d.target_alt_m = alt
        mavlink.goto_global(d.sysid, lat, lon, alt)
    return {"command": "GOTO", "units": len(targets), "plan": plan}


@app.post("/api/cmd/manual_vel")
def cmd_manual_vel(req: ManualVelReq):
    d = engine.drones.get(req.uid)
    if not d:
        raise HTTPException(status_code=404, detail="Drone not found")
    mavlink.send_manual_velocity(d.sysid, req.vx, req.vy, req.vz, req.yaw_rate)
    return {"status": "ok"}


@app.post("/api/cmd/rtl")
def cmd_rtl(scope_group: Optional[str] = None):
    targets = _resolve_targets(scope_group, None)
    for d in targets:
        d.mode = "RTL"
        mavlink.rtl(d.sysid)
    return {"command": "RTL", "units": len(targets)}


@app.post("/api/cmd/land")
def cmd_land(scope_group: Optional[str] = None):
    targets = _resolve_targets(scope_group, None)
    for d in targets:
        d.mode = "LAND"
        mavlink.land(d.sysid)
    return {"command": "LAND", "units": len(targets)}


@app.post("/api/cmd/emergency_kill")
def cmd_emergency_kill():
    for d in engine.drones.values():
        d.armed = False
        d.mode = "KILLED"
        mavlink.emergency_kill(d.sysid)
    return {"command": "EMERGENCY_KILL", "units": len(engine.drones)}


@app.post("/api/swarm/relay_chain")
def swarm_relay_chain(req: RelayChainReq):
    targets = _resolve_targets(req.scope_group, None)
    grp = engine.groups.get(req.scope_group)
    base_alt = grp.alt_min_m if grp else 20.0
    plan = engine.compute_relay_chain(targets, req.target_lat, req.target_lon, base_alt, req.stagger_m)
    for d in targets:
        lat, lon, alt = plan[d.uid]
        d.mode = "GUIDED"
        mavlink.goto_global(d.sysid, lat, lon, alt)
    return {"command": "RELAY_CHAIN", "units": len(targets), "plan": plan}


@app.post("/api/swarm/zone_split")
def swarm_zone_split(req: ZoneSplitReq):
    targets = _resolve_targets(req.scope_group, None)
    grp = engine.groups.get(req.scope_group)
    base_alt = grp.alt_min_m if grp else 20.0
    lanes = engine.compute_zone_split(
        targets, req.min_lat, req.min_lon, req.max_lat, req.max_lon, base_alt, req.stagger_m
    )
    for lane in lanes:
        d = engine.drones[lane["uid"]]
        wp0 = lane["waypoints"][0]
        d.mode = "GUIDED"
        mavlink.goto_global(d.sysid, wp0["lat"], wp0["lon"], wp0["alt"])
    return {"command": "ZONE_SPLIT", "lanes": lanes}


@app.get("/api/blackbox/{group_id}")
def get_blackbox_group(group_id: str):
    members = engine.get_group_drones(group_id)
    return {
        "group_id": group_id,
        "active_count": sum(1 for d in members if d.online),
        "total_count": len(members),
        "units": [
            {
                "uid": d.uid,
                "callsign": d.callsign,
                "role": d.role,
                "online": d.online,
                "battery_pct": d.battery_pct,
                "frames": blackbox.frame_count(d.uid),
            }
            for d in members
        ],
    }


@app.get("/api/blackbox/export/{uid}", response_class=PlainTextResponse)
def export_blackbox_csv(uid: str):
    return blackbox.export_csv([uid])


@app.websocket("/ws/telemetry")
async def ws_telemetry(ws: WebSocket, aeros_sid: Optional[str] = Cookie(default=None)):
    if REQUIRE_COOKIE and aeros_sid != SESSION_TOKEN:
        await ws.close(code=1008)
        return
    await ws.accept()
    try:
        while True:
            for d in engine.drones.values():
                blackbox.record(d)
            await ws.send_json(engine.snapshot())
            await asyncio.sleep(0.1)
    except WebSocketDisconnect:
        return
