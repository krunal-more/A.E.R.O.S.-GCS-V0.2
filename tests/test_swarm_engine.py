import unittest
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from gcs_server.swarm_engine import SwarmEngine
from gcs_server.blackbox_logger import BlackBoxLogger


class TestAerosSwarmEngine(unittest.TestCase):
    def test_50_drone_dynamic_partitioning_10_20_10_10(self):
        eng = SwarmEngine()
        for sid in range(1, 51):
            eng.register_or_update_drone(sysid=sid, role="RECON" if sid <= 25 else "RELAY")
        self.assertEqual(len(eng.get_group_drones("POOL")), 50)

        all_uids = [f"sysid_{i}" for i in range(1, 51)]
        g_alpha = eng.create_group("ALPHA", drone_uids=all_uids[0:10])
        g_bravo = eng.create_group("BRAVO", drone_uids=all_uids[10:30])
        g_charlie = eng.create_group("CHARLIE", drone_uids=all_uids[30:40])
        g_delta = eng.create_group("DELTA", drone_uids=all_uids[40:50])

        self.assertEqual(len(eng.get_group_drones("POOL")), 0)
        self.assertEqual(len(eng.get_group_drones("ALPHA")), 10)
        self.assertEqual(len(eng.get_group_drones("BRAVO")), 20)
        self.assertEqual(len(eng.get_group_drones("CHARLIE")), 10)
        self.assertEqual(len(eng.get_group_drones("DELTA")), 10)

        # Altitude corridors strictly non-overlapping
        self.assertLess(g_alpha.alt_max_m, g_bravo.alt_min_m)
        self.assertLess(g_bravo.alt_max_m, g_charlie.alt_min_m)
        self.assertLess(g_charlie.alt_max_m, g_delta.alt_min_m)

        # Every group has an elected leader
        self.assertIsNotNone(g_alpha.leader_uid)
        self.assertIsNotNone(g_bravo.leader_uid)

    def test_operator_zone_split_and_blackbox_csv(self):
        eng = SwarmEngine()
        uids = [eng.register_or_update_drone(i).uid for i in range(1, 5)]
        eng.create_group("ALPHA", drone_uids=uids)
        lanes = eng.compute_zone_split(eng.get_group_drones("ALPHA"), 34.165, 77.580, 34.168, 77.588)
        self.assertEqual(len(lanes), 4)
        self.assertAlmostEqual(lanes[0]["bounds"][1][1], lanes[1]["bounds"][0][1], places=6)

        bb = BlackBoxLogger()
        for d in eng.drones.values():
            bb.record(d)
        csv_text = bb.export_csv(uids)
        self.assertIn("AERO-01", csv_text)
        self.assertEqual(len(csv_text.strip().splitlines()), 5)  # header + 4 rows


if __name__ == "__main__":
    unittest.main()
