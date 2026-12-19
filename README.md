# A.E.R.O.S. Unified GCS v0.2 (All-in-One Hardened Release)

Unzip into a single folder and run immediately with **ArduPilot SITL**, **ROS 2**, and **Radxa** hardware.

## One-Command Launch (Local / SITL Testing)
```bash
# Terminal 1: Start 3 ArduPilot SITL drones at Leh/Ladakh Grid 43S
chmod +x scripts/*.sh
./scripts/launch_sitl_swarm.sh 3

# Terminal 2: Start A.E.R.O.S. Unified GCS (Frontend + Hardened Backend)
./scripts/run_gcs.sh
```
Open `http://127.0.0.1:8765` in Chrome/Edge.

## Production Security & Export Hardening Included
- **Hidden API Docs:** `/docs`, `/redoc`, and `/openapi.json` are disabled when `production_hardening: true`.
- **HttpOnly Session Cookie Auth:** Every `/api/*` and `/ws/telemetry` call requires the server-issued per-boot session token.
- **Strict Security Headers:** `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, `Cache-Control: no-store`.
- **Minified Frontend Bundle:** `frontend/index.html` is stripped of comments/whitespace with context-menu & DevTools shortcut deterrence.
- **Closed Binary Export:** Run `./scripts/build_binary.sh` to compile the backend into a single native executable (`dist/aeros_gcs_server`) with zero readable Python source.
