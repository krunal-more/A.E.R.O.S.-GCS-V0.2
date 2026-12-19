"""A.E.R.O.S. ROS 2 (rclpy) Bridge Node — Connects MAVROS2 / ArduPilot SITL with GCS Backend."""
from __future__ import annotations

import json
import urllib.request

try:
    import rclpy
    from rclpy.node import Node
    from geometry_msgs.msg import TwistStamped
    from sensor_msgs.msg import NavSatFix
    HAS_ROS2 = True
except ImportError:
    HAS_ROS2 = False


if HAS_ROS2:
    class AerosRos2Bridge(Node):
        def __init__(self, gcs_url: str = "http://127.0.0.1:8765", sysid: int = 1):
            super().__init__(f"aeros_bridge_uav_{sysid}")
            self.gcs_url = gcs_url.rstrip("/")
            self.sysid = sysid
            self.vel_pub = self.create_publisher(TwistStamped, f"/uav{sysid}/mavros/setpoint_velocity/cmd_vel", 10)
            self.create_subscription(NavSatFix, f"/uav{sysid}/mavros/global_position/global", self._on_gps, 10)
            self.get_logger().info(f"A.E.R.O.S. ROS 2 Bridge active for SYSID={sysid} -> {self.gcs_url}")

        def _on_gps(self, msg: NavSatFix) -> None:
            payload = json.dumps({
                "sysid": self.sysid,
                "callsign": f"AERO-{self.sysid:02d}",
                "role": "RECON",
                "group_id": "POOL",
            }).encode("utf-8")
            req = urllib.request.Request(
                f"{self.gcs_url}/api/drones/connect",
                data=payload,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            try:
                urllib.request.urlopen(req, timeout=0.4)
            except Exception:
                pass


def main() -> None:
    if not HAS_ROS2:
        print("ROS 2 (rclpy) not sourced. Run: source /opt/ros/humble/setup.bash && python3 ros2_bridge/aeros_ros2_node.py")
        return
    rclpy.init()
    node = AerosRos2Bridge()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":
    main()
