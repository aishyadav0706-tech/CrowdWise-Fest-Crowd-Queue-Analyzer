"""Test cases for CrowdWise. Run:  python test_crowdwise.py"""
import builtins
import os
import tempfile
import unittest

import crowdwise as cw


class FeedInput:
    """Replace input() with a fixed list of answers."""
    def __init__(self, answers):
        self.answers = list(answers)
    def __enter__(self):
        self.old = builtins.input
        builtins.input = lambda prompt="": self.answers.pop(0)
    def __exit__(self, *a):
        builtins.input = self.old


class TestWaitTime(unittest.TestCase):
    def test_01_normal_wait(self):
        self.assertEqual(cw.calculate_wait_time(30, 3, 0.5), 20.0)

    def test_02_boundary_empty_queue(self):
        self.assertEqual(cw.calculate_wait_time(0, 2, 0.8), 0.0)

    def test_03_invalid_zero_servers(self):
        with self.assertRaises(ValueError):
            cw.calculate_wait_time(10, 0, 0.5)

    def test_04_invalid_negative_queue(self):
        with self.assertRaises(ValueError):
            cw.calculate_wait_time(-5, 2, 0.5)


class TestClassifyAndPeaks(unittest.TestCase):
    def test_05_boundary_exactly_at_limit_is_ok(self):
        self.assertEqual(cw.classify(5, 10, 10), "NORMAL")

    def test_06_just_above_limit_congested(self):
        self.assertEqual(cw.classify(5, 10.1, 10), "CONGESTED")

    def test_07_over_double_limit_critical(self):
        self.assertEqual(cw.classify(5, 20.1, 10), "CRITICAL")

    def test_08_peak_hours_detected(self):
        rows = [{"time": f"{h:02d}:10", "counter": "A", "arrivals": a}
                for h, a in [(10, 10), (11, 10), (12, 60), (13, 10)]]
        hourly, peaks = cw.flag_peak_hours(rows, "A")
        self.assertEqual(peaks, [12])
        self.assertEqual(hourly[12], 60)

    def test_09_no_data_no_peaks(self):
        self.assertEqual(cw.flag_peak_hours([]), ({}, []))


class TestObjects(unittest.TestCase):
    def test_10_fifo_order(self):
        c = cw.Counter("T", 1, 2.0, 10, 1)      # serves 1-2 people per minute
        for minute in (1, 2, 3):
            c.arrive(1, minute)
        c.serve_one_minute()
        # whoever is served must be the earliest arrivals; the rest keep their order
        self.assertLess(c.queue_length, 3)
        self.assertEqual(list(c._queue), [1, 2, 3][3 - c.queue_length:])

    def test_11_polymorphic_profile(self):
        self.assertGreater(cw.FoodStall("F", 1, .5, 15, 1).arrival_profile(12),
                           cw.FoodStall("F", 1, .5, 15, 1).arrival_profile(16))
        self.assertEqual(cw.InfoDesk("I", 1, .5, 10, 1).arrival_profile(12), 1.0)

    def test_12_invalid_server_count_rejected(self):
        c = cw.Counter("T", 2, 1.0, 10, 1)
        with self.assertRaises(ValueError):
            c.set_servers(0)


class TestInput(unittest.TestCase):
    def test_13_get_int_rejects_text_and_range(self):
        with FeedInput(["abc", "99", "5"]):
            self.assertEqual(cw.get_int("? ", 1, 7), 5)

    def test_14_get_time_rejects_bad_format(self):
        with FeedInput(["25:99", "9:00", "noon", "13:30"]):
            self.assertEqual(cw.get_time("? "), "13:30")


class TestFilesAndSimulation(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.old = (cw.DATA_DIR, cw.LOG_FILE, cw.CONFIG_FILE)
        cw.DATA_DIR = self.tmp
        cw.LOG_FILE = os.path.join(self.tmp, "log.csv")
        cw.CONFIG_FILE = os.path.join(self.tmp, "cfg.csv")

    def tearDown(self):
        cw.DATA_DIR, cw.LOG_FILE, cw.CONFIG_FILE = self.old

    def test_15_manual_entry_saved_and_loaded(self):
        c = cw.RegistrationDesk("Reg", 2, 0.5, 10, 1)
        cw.log_manual_entry(c, "11:30", 40, 20, c.rate)
        rows = cw.load_log()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["est_wait"], 20.0)

    def test_16_corrupted_log_line_skipped(self):
        with open(cw.LOG_FILE, "w") as f:
            f.write(",".join(cw.LOG_FIELDS) + "\n")
            f.write("10:10,Reg,sim,5,5,0,2,0.0\n")
            f.write("garbage,Reg,sim,x,y,z,q,w\n")
        self.assertEqual(len(cw.load_log()), 1)

    def test_17_missing_log_returns_empty(self):
        self.assertEqual(cw.load_log(), [])

    def test_18_same_seed_same_result(self):
        a = cw.run_simulation(cw.load_counters(), seed=5)
        b = cw.run_simulation(cw.load_counters(), seed=5)
        self.assertEqual(a, b)
        self.assertEqual(len(a), 60 * 5)       # 60 intervals x 5 counters

    def test_19_bad_config_row_skipped(self):
        with open(cw.CONFIG_FILE, "w") as f:
            f.write("name,type,servers,rate,max_wait,base_arrivals\n")
            f.write("Good,Food,2,0.5,15,1.0\n")
            f.write("Bad,Food,two,0.5,15,1.0\n")
        self.assertEqual(len(cw.load_counters()), 1)

    def test_20_quiet_fest_needs_no_action(self):
        counters = [cw.InfoDesk("Help", 2, 1.0, 10, 0.1)]
        rows = [{"time": "10:10", "counter": "Help", "source": "sim", "arrivals": 1,
                 "served": 1, "queue_len": 0, "servers": 2, "est_wait": 0.0}]
        self.assertIn("No action needed", cw.generate_suggestions(rows, counters)[0])


class TestLabTechniques(unittest.TestCase):
    """Tests for the functions that use string methods, break/continue, sets and zip."""

    def setUp(self):
        self.counters = [cw.RegistrationDesk("Registration Desk", 2, .5, 10, 1),
                         cw.FoodStall("Food Court", 2, .5, 15, 1)]

    def test_21_find_counter_by_number_and_name(self):
        self.assertEqual(cw.find_counter(self.counters, "2").name, "Food Court")
        self.assertEqual(cw.find_counter(self.counters, "  FOOD ").name, "Food Court")
        self.assertIsNone(cw.find_counter(self.counters, "9"))
        self.assertIsNone(cw.find_counter(self.counters, "pizza"))
        self.assertIsNone(cw.find_counter(self.counters, ""))

    def test_22_first_breach_uses_break(self):
        rows = [{"time": "10:10", "est_wait": 3.0}, {"time": "10:20", "est_wait": 12.0},
                {"time": "10:30", "est_wait": 30.0}]
        self.assertEqual(cw.first_breach(rows, 10), "10:20")
        self.assertIsNone(cw.first_breach(rows, 50))

    def test_23_shared_peaks_set_intersection(self):
        summary = {"A": {"peak_hours": [10, 11]}, "B": {"peak_hours": [11, 12]},
                   "C": {"peak_hours": [18]}}
        self.assertEqual(cw.shared_peaks(summary), [("A", "B", [11])])

    def test_24_organise_by_counter(self):
        rows = [{"counter": "A"}, {"counter": "B"}, {"counter": "A"}]
        grouped = cw.organise_by_counter(rows)
        self.assertEqual(len(grouped["A"]), 2)
        self.assertEqual(len(grouped["B"]), 1)

    def test_25_unknown_source_skipped(self):
        d = tempfile.mkdtemp()
        old = cw.LOG_FILE
        cw.LOG_FILE = os.path.join(d, "log.csv")
        try:
            with open(cw.LOG_FILE, "w") as f:
                f.write(",".join(cw.LOG_FIELDS) + "\n")
                f.write("10:10,Reg,sim,5,5,0,2,0.0\n")
                f.write("10:20,Reg,hacker,5,5,0,2,0.0\n")
            self.assertEqual(len(cw.load_log()), 1)
        finally:
            cw.LOG_FILE = old

    def test_26_text_to_minute_slicing(self):
        self.assertEqual(cw.text_to_minute("13:05"), 785)
        self.assertEqual(cw.text_to_minute("10:00"), 600)

    def test_27_get_int_minus_sign_handling(self):
        with FeedInput(["--4", "-", "-4", "3"]):
            self.assertEqual(cw.get_int("? ", 0, 10), 3)

    def test_28_what_if_removes_breaches(self):
        import contextlib, io
        old = (cw.DATA_DIR, cw.CONFIG_FILE)
        cw.DATA_DIR = tempfile.mkdtemp()
        cw.CONFIG_FILE = os.path.join(cw.DATA_DIR, "cfg.csv")
        try:
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                cw.what_if(2026)
            lines = {l.split("  ")[0]: l for l in buf.getvalue().split("\n") if "->" in l}
            self.assertIn("50.0 ->  3.0", lines["Gaming Arena"])
            self.assertTrue(lines["Gaming Arena"].rstrip().endswith("0"))
        finally:
            cw.DATA_DIR, cw.CONFIG_FILE = old


if __name__ == "__main__":
    unittest.main(verbosity=2)