"""A.E.R.O.S. Onboard Radxa Companion Agent.

Bridges Flight Controller (Hardware UART MAVLink2 @ 921600 baud) <-> GCS over B.A.T.M.A.N. Mesh (bat0),
monitors GCS heartbeat failsafe (auto-RTL if link drops > timeout), and provides RKNN AI / RTSP hooks.
"""
from __future__ import annotations

import argparse
import logging
import time

logging.basicConfig(level=logging.INFO, format="%(asctime)s [RADXA] %(message)s")
log = logging.getLogger("radxa")

try:
    from pymavlink import mavutil
except ImportError:
    mavutil = None


def run_agent(serial_dev: str, baud: int, gcs_ip: str, gcs_port: int, failsafe_s: float) -> None:
    if mavutil is None:
        raise RuntimeError("Install pymavlink on Radxa: pip install pymavlink pyserial")

    log.info("Opening Flight Controller UART %s @ %d baud (MAVLink2)...", serial_dev, baud)
    fc = mavutil.mavlink_connection(serial_dev, baud=baud)
    fc.wait_heartbeat()
    log.info("Connected to FC SYSID=%d COMPID=%d", fc.target_system, fc.target_component)

    gcs = mavutil.mavlink_connection(f"udpout:{gcs_ip}:{gcs_port}")
    log.info("Forwarding MAVLink2 over bat0 mesh -> %s:%d", gcs_ip, gcs_port)

    last_gcs_rx = time.time()
    failsafe_triggered = False

    while True:
        # 1. FC -> GCS telemetry forwarding
        fc_msg = fc.recv_match(blocking=False)
        if fc_msg:
            gcs.write(fc_msg.get_msgbuf())

        # 2. GCS -> FC command forwarding
        gcs_msg = gcs.recv_match(blocking=False)
        if gcs_msg:
            last_gcs_rx = time.time()
            failsafe_triggered = False
            fc.write(gcs_msg.get_msgbuf())

        # 3. Link-Loss Autonomous Failsafe on Radxa
        if (time.time() - last_gcs_rx) > failsafe_s and not failsafe_triggered:
            log.warning("GCS link lost for >%.1fs — commanding FC RTL failsafe!", failsafe_s)
            mode_map = fc.mode_mapping()
            if "RTL" in mode_map:
                fc.mav.set_mode_send(
                    fc.target_system,
                    mavutil.mavlink.MAV_MODE_FLAG_CUSTOM_MODE_ENABLED,
                    mode_map["RTL"],
                )
            failsafe_triggered = True

        time.sleep(0.002)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description="A.E.R.O.S. Radxa Companion UART<->Mesh Agent")
    p.add_argument("--serial", default="/dev/ttyS2", help="Radxa UART device connected to FC TELEM2")
    p.add_argument("--baud", type=int, default=921600)
    p.add_argument("--gcs-ip", default="10.42.0.1", help="GCS IP on B.A.T.M.A.N. bat0 interface")
    p.add_argument("--gcs-port", type=int, default=14550)
    p.add_argument("--failsafe-s", type=float, default=8.0)
    args = p.parse_args()
    run_agent(args.serial, args.baud, args.gcs_ip, args.gcs_port, args.failsafe_s)
