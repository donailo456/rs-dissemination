"""Checks for the model's timing, addressing and failure semantics."""

import unittest
from dataclasses import replace

from simulator import ALGORITHMS, Config, simulate


class SimulatorTests(unittest.TestCase):
    def test_exact_direct_latency_and_calls(self):
        base = Config("unicast", nodes=18, group_size=4, send_interval_ms=2,
                      delay_min_ms=5, delay_max_ms=5)
        for algorithm, expected_calls in (("unicast", 17), ("multicast", 5), ("broadcast", 1)):
            with self.subTest(algorithm=algorithm):
                result = simulate(replace(base, algorithm=algorithm), 10)
                self.assertEqual(result.counters.send_calls, expected_calls)
                self.assertEqual(result.counters.copies, 17)
                self.assertEqual(result.t100_ms, 5 + 2 * (expected_calls - 1))

    def test_uses_same_failures_and_separate_loss_counter(self):
        scenarios = [simulate(Config(algorithm, nodes=101, failure=0.30, loss=1, horizon_ms=150), 14)
                     for algorithm in ALGORITHMS]
        for result in scenarios:
            with self.subTest(algorithm=result.config.algorithm):
                self.assertEqual(result.failed, scenarios[0].failed)
                self.assertNotIn(0, result.failed)
                self.assertEqual(len(result.failed), 30)
                self.assertEqual(result.coverage_trace, [(0, 1)])
                self.assertIsNone(result.t95_ms)
                self.assertEqual(result.counters.copies, result.counters.lost_copies
                                 + result.counters.copies_to_failed)

    def test_packets_at_deadline_are_delivered(self):
        config = Config("broadcast", nodes=128, delay_min_ms=5, delay_max_ms=5, horizon_ms=5)
        self.assertEqual(simulate(config, 10).t100_ms, 5)
        earlier = simulate(replace(config, horizon_ms=4), 10)
        self.assertIsNone(earlier.t100_ms)
        self.assertEqual(earlier.counters.pending_copies, 127)

    def test_push_pull_control_and_replies(self):
        config = Config("push-pull", nodes=128, fanout=1, round_ms=3,
                        delay_min_ms=2, delay_max_ms=2)
        result = simulate(config, 20261213)
        self.assertIsNotNone(result.t100_ms)
        self.assertGreater(result.counters.delivered_pulls, 0)
        self.assertEqual(result.counters.delivered_data - result.counters.duplicate_data, 127)
        # Pull replies can arrive at times distinct from the arrival grid of push packets.
        self.assertTrue(any(time % 3 != 2 for time, _ in result.coverage_trace[1:]))

    def test_seed_reproduces_trace_and_counter_values(self):
        config = Config("adaptive-push", nodes=128, loss=0.30, failure=0.30)
        self.assertEqual(simulate(config, 42), simulate(config, 42))

    def test_only_source_alive(self):
        for algorithm in ALGORITHMS:
            result = simulate(Config(algorithm, failure=1), 10)
            self.assertEqual(result.t100_ms, 0)
            self.assertEqual(result.counters.copies, 0)


if __name__ == "__main__":
    unittest.main()
