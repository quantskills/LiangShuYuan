import unittest
from alpha_health_monitor.scripts.monitor import run


class MonitorBoundaryTests(unittest.TestCase):
    def check(self, state, day, value, observation, clock="16:00:00", **overrides):
        row = {"alpha_name": "isolated", "version": "v1", "data_date": day,
               "asset_id": "TEST", "factor_value": value, "signal": "buy"}
        config = {"alpha_name": "isolated", "version": "v1", "as_of": day,
                  "expected_data_date": day, "checked_at": f"{day}T{clock}Z",
                  "baseline": {"mean": 0.0, "std": 1.0}, "observation_id": observation,
                  "alert_state": state, "escalate_after": 2, **overrides}
        return run([row], config)

    def test_poll_deduplication_and_new_day_recovery(self):
        a = self.check({}, "2026-09-04", 4.0, "a")
        b = self.check(a["alert_state"], "2026-09-04", 4.0, "b", "16:01:00")
        self.assertEqual(len(b["alert_state"]["records"]), 1)
        self.assertEqual(a["alerts"][0]["dedupe_key"], b["alerts"][0]["dedupe_key"])
        self.assertEqual(b["alerts"][0]["alert_level"], "critical")
        c = self.check(b["alert_state"], "2026-09-05", 0.0, "c")
        self.assertEqual(c["health_status"], "healthy")
        self.assertTrue(all(i["status"] != "open" for i in c["alert_state"]["incidents"].values()))
        d = self.check(c["alert_state"], "2026-09-06", 4.0, "d")
        self.assertEqual(d["alerts"][0]["consecutive_count"], 1)
        self.assertEqual(d["alerts"][0]["alert_level"], "warning")

    def test_duration_escalation_without_poll_count_threshold(self):
        a = self.check({}, "2026-09-04", 4.0, "a", escalate_after=100, escalate_after_seconds=60)
        b = self.check(a["alert_state"], "2026-09-04", 4.0, "b", "16:02:00",
                       escalate_after=100, escalate_after_seconds=60)
        self.assertEqual(b["alerts"][0]["alert_level"], "critical")
        self.assertGreaterEqual(b["alerts"][0]["duration_seconds"], 120)

    def test_invalid_batch_does_not_recover_distribution(self):
        a = self.check({}, "2026-09-04", 4.0, "a")
        b = self.check(a["alert_state"], "2026-09-04", "bad", "b", "16:01:00")
        self.assertFalse(b["recoveries"])
        self.assertEqual(b["health_status"], "unhealthy")


if __name__ == "__main__":
    unittest.main()
