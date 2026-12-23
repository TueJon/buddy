import json
import tempfile
import unittest
from pathlib import Path

from tests.live_trial import (
    ALLOWANCE,
    MINUTE,
    TAIL,
    Ledger,
    cost,
    final,
    healthy,
    judge,
    refused,
    reserve,
    running,
)

USAGE = {"total_audio_seconds": 0, "total_audio_video_seconds": 60}


class LedgerTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name, "ledger.jsonl")

    def ledger(self, limit):
        ledger = Ledger(self.path, limit)
        self.addCleanup(ledger.lock.close)
        return ledger

    def test_the_worst_case_has_to_fit(self):
        ledger = self.ledger(2 * reserve(75) - 0.01)
        first = ledger.open(reserve(75))
        self.assertTrue(first)
        self.assertIsNone(ledger.open(reserve(75)))
        ledger.close(first, 0.1, USAGE)
        self.assertAlmostEqual(ledger.spent(), 0.1)
        self.assertTrue(ledger.open(reserve(75)))

    def test_without_a_report_the_reservation_stays(self):
        ledger = self.ledger(5)
        ledger.close(ledger.open(0.4), cost({}), {})
        self.assertAlmostEqual(ledger.spent(), 0.4)

    def test_no_limit_means_no_session(self):
        self.assertIsNone(self.ledger(float("nan")).open(0.1))
        self.assertFalse(self.path.exists())

    def test_a_second_run_cannot_share_the_ledger(self):
        self.ledger(5)
        with self.assertRaises(BlockingIOError):
            Ledger(self.path, 5)

    def test_spending_survives_a_restart(self):
        first = self.ledger(1)
        first.open(0.7)
        first.lock.close()
        self.assertIsNone(self.ledger(1).open(0.4))


class CostTest(unittest.TestCase):
    def test_seconds_and_thinking_are_priced(self):
        self.assertAlmostEqual(cost(USAGE), MINUTE)
        self.assertAlmostEqual(
            cost(USAGE | {"total_thought_tokens": 1000}), MINUTE + 0.0075
        )

    def test_a_short_session_costs_the_minimum(self):
        self.assertAlmostEqual(cost({"total_audio_seconds": 2}), 0.0262)

    def test_a_connection_that_never_opened_ends_the_paid_run(self):
        self.assertTrue(healthy({"error": None, "stopped": "timeout"}))
        self.assertTrue(healthy({"error": "batch limit"}))
        self.assertFalse(healthy({"error": None, "stopped": "connection timeout"}))
        self.assertFalse(healthy({"error": "provider error"}))

    def test_a_token_model_is_priced_by_its_tokens(self):
        meter = {"total_input_tokens": 1000, "total_output_tokens": 100}
        meter["total_tokens"] = 1100
        self.assertAlmostEqual(cost(meter, "gemini-live-1"), 0.0042)
        self.assertAlmostEqual(cost({"total_tokens": 1000}, "gemini-live-1"), 0.012)
        self.assertIsNone(cost({}, "gemini-live-1"))
        parts = [
            {"modality": "text", "tokens": 400},
            {"modality": "image", "tokens": 500},
        ]
        # The 100 tokens that are not named count as audio.
        self.assertAlmostEqual(
            cost(meter | {"input_tokens_by_modality": parts}, "gemini-live-1"), 0.0023
        )
        self.assertEqual(reserve(60, "gemini-live-1"), 0.5)
        self.assertEqual(reserve(60, "gemini-live-1", "0.3"), 0.3)
        self.assertEqual(reserve(60, "gemini-live-1", "9"), 0.5)
        self.assertEqual(reserve(60, "gemini-live-1", "0"), 2 * TAIL / 60 * MINUTE)

    def test_only_a_refused_setup_is_free(self):
        self.assertTrue(refused({"error": "HTTPError: HTTP Error 503: x"}))
        self.assertFalse(refused({"error": "HTTPError: HTTP Error 503", "ready": 5}))
        self.assertFalse(refused({"error": "TimeoutError"}))
        self.assertFalse(refused({"error": None}))

    def test_a_report_without_seconds_is_not_trusted(self):
        self.assertIsNone(cost(None))
        self.assertIsNone(cost({"total_tokens": 5}))

    def test_the_reserve_covers_a_lost_connection(self):
        self.assertAlmostEqual(reserve(75), (75 + TAIL) / 60 * MINUTE + ALLOWANCE)


class HostedCostTest(unittest.TestCase):
    METER = {"seconds": 30, "input_tokens": 100_000, "output_tokens": 1000}  # noqa: RUF012

    def test_seconds_and_tokens_are_added(self):
        state = {"meter": self.METER | {"pending": 0}, "usage": {"seconds": 60}}
        self.assertAlmostEqual(final("delegated", state, ""), 0.07 + 0.125 + 0.005)
        self.assertAlmostEqual(final("astra", state, ""), 0.07 + 1 + 0.04)

    def test_a_missing_report_keeps_the_reservation(self):
        meter = self.METER | {"pending": 0}
        self.assertIsNone(final("sampled", {"meter": meter}, ""))
        self.assertIsNone(final("sampled", {"meter": meter, "usage": {}}, ""))
        late = {"meter": meter | {"pending": 1}, "usage": {"seconds": 60}}
        self.assertIsNone(final("sampled", late, ""))
        late["meter"]["largest"] = 20_000
        self.assertAlmostEqual(
            final("sampled", late, ""), 0.07 + 0.13 + 3 * 0.025 + 0.01
        )
        # The running figure expects one more answer, which may already be on its way.
        self.assertAlmostEqual(running("sampled", late, ""), 0.035 + 0.13 + 1.5 * 0.025)

    def test_a_session_without_any_answer_costs_only_voice(self):
        self.assertAlmostEqual(
            final("delegated", {"usage": {"seconds": 3}}, ""), 0.0175
        )

    def test_the_reserve_covers_voice_tail_and_tokens(self):
        self.assertAlmostEqual(reserve(60, route="delegated"), 0.4575)
        self.assertAlmostEqual(reserve(60, route="astra"), 1.3575)

    def test_only_a_rejected_request_is_free(self):
        self.assertTrue(refused({"error": "HTTPError: HTTP Error 429: x"}, "sampled"))
        self.assertFalse(refused({"error": "HTTPError: HTTP Error 503: x"}, "sampled"))


class JudgeTest(unittest.TestCase):
    def test_time_counts_from_the_end_of_the_phrase(self):
        cell = {"scenario": "track"}
        state = {"timeOrigin": 1_000_000, "start": 2000, "history": [], "claims": []}
        world = [
            {"event": "begin", "at": 1001.0},
            {"event": "press", "on": "decoy", "at": 1006.5},
            {"event": "success", "at": 1007.5, "ms": 6500},
            {"event": "begin", "at": 1008.0},
        ]
        result = judge(cell, state, world, [[0, 4000]])
        self.assertEqual(result["from_speech_end_ms"], 1500)
        self.assertEqual(result["wrong_ms"], [500])
        self.assertEqual((result["success"], result["cut"]), (1, 1))
        json.dumps(result)

    def test_a_stop_holds_for_every_later_target(self):
        state = {"timeOrigin": 1_000_000, "start": 0, "history": [], "claims": []}
        world = [
            {"event": "begin", "at": 1001.0},
            {"event": "press", "on": "target", "at": 1006.0},
            {"event": "begin", "at": 1021.0},
            {"event": "press", "on": "miss", "at": 1022.0},
        ]
        result = judge({"scenario": "stop"}, state, world, [[0, 4000], [9000, 9500]])
        self.assertEqual(result["presses_before"], 1)
        self.assertEqual(result["post_correction_presses"], 1)

    def test_a_crashed_session_still_gives_a_row(self):
        result = judge({"scenario": "stop"}, {"error": "x"}, [], [[0, 1], [2, 3]])
        self.assertEqual((result["error"], result["trials"]), ("x", 0))


if __name__ == "__main__":
    unittest.main()
