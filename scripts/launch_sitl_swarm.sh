#!/usr/bin/env bash
# Launch N ArduPilot Copter SITL instances at Leh/Ladakh Grid 43S (34.1650, 77.5840, 3524m)
# Usage: ./scripts/launch_sitl_swarm.sh 3
set -euo pipefail
COUNT="${1:-3}"
HOME_LOC="34.1650,77.5840,3524,0"

echo "Launching ${COUNT} ArduPilot Copter SITL instances on Leh/Ladakh (${HOME_LOC})..."
for i in $(seq 0 $((COUNT - 1))); do
  SYSID=$((i + 1))
  PORT=$((14550 + i * 10))
  echo "  -> AERO-0${SYSID} (Instance ${i}, SYSID=${SYSID}, UDP -> 127.0.0.1:${PORT})"
  sim_vehicle.py -v ArduCopter -I "${i}" --sysid "${SYSID}"     --custom-location="${HOME_LOC}"     --out="udp:127.0.0.1:${PORT}" --no-mavproxy &
  sleep 2
done
echo "All ${COUNT} SITL drones launched. Start backend: uvicorn gcs_server.main:app --port 8765"
wait
