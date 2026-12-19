"""python3 -m unittest discover tests"""
import importlib.util, os, signal, subprocess, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).parents[1] / "skills/master/scripts/heavy.py"
spec = importlib.util.spec_from_file_location("heavy", SCRIPT)
heavy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(heavy)
GB = 1024


class Rules(unittest.TestCase):
    def most(self, free, total):
        n = 0
        while heavy.may_start((free * GB, total * GB), n) and n < 20:
            n += 1
        return n

    def test_room_scales_with_the_computer(self):
        self.assertEqual(self.most(11, 16), 2)
        self.assertEqual(self.most(2, 16), 0)
        self.assertEqual(self.most(6, 8), 3)
        self.assertEqual(self.most(20, 64), 3)   # only 31% free, yet plenty
        self.assertEqual(self.most(8, 64), 0)

    def test_unknown_memory_means_one_at_a_time(self):
        self.assertTrue(heavy.may_start(None, 0))
        self.assertFalse(heavy.may_start(None, 1))

    def test_status_words(self):
        for free, total, word in [(12, 16, "OK"), (7, 16, "TIGHT"), (4, 16, "LOW"), (20, 64, "OK"), (6, 8, "OK"), (2, 8, "LOW")]:
            self.assertTrue(heavy.status((free * GB, total * GB)).startswith(word + ":"), (free, total))
        self.assertTrue(heavy.status(None).startswith("UNKNOWN"))

    def test_reads_the_linux_memory_file(self):
        text = "MemTotal:       16384000 kB\nMemFree:          512000 kB\nMemAvailable:    8192000 kB\nHugePages_Total:       0\n"
        with mock.patch("builtins.open", mock.mock_open(read_data=text)):
            self.assertEqual(heavy._linux_memory(), (8000.0, 16000.0))

    @unittest.skipUnless(sys.platform in ("darwin", "linux"), "only these say")
    def test_this_computer_says_how_much_is_free(self):
        os.environ.pop("HEAVY_FAKE_MEMORY", None)
        free, total = heavy.memory()
        self.assertTrue(0 < free <= total)


class Queue(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.log = Path(self.dir.name) / "log"

    def env(self, memory, **more):
        return {**os.environ, "HEAVY_LOCK_DIR": self.dir.name + "/q", "HEAVY_FAKE_MEMORY": memory, "HEAVY_LOW_WAIT": "1", "HEAVY_MAX": "4", **more}

    def start(self, memory, *command, **more):
        return subprocess.Popen([sys.executable, "-I", str(SCRIPT), *command], env=self.env(memory, **more), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    def test_passes_on_output_and_exit_code(self):
        p = self.start("9000/16000", "sh", "-c", "echo hi; exit 3")
        out, _ = p.communicate(timeout=20)
        self.assertEqual((out, p.returncode), ("hi\n", 3))

    def test_low_memory_runs_nothing_and_says_75(self):
        p = self.start("500/16000", "touch", str(self.log))
        _, err = p.communicate(timeout=20)
        self.assertEqual(p.returncode, 75)
        self.assertIn("did NOT run", err)
        self.assertFalse(self.log.exists())

    def test_runs_once_memory_comes_back(self):
        level = Path(self.dir.name) / "level"
        level.write_text("500/16000")
        p = self.start(str(level), "echo", "back", HEAVY_LOW_WAIT="30")
        self.assertIn("waiting for memory", p.stderr.readline())
        level.write_text("12000/16000")
        self.assertEqual(p.communicate(timeout=20)[0], "back\n")

    def overlap(self, memory):
        step = f'echo start >> "{self.log}"; sleep 1; echo end >> "{self.log}"'
        both = [self.start(memory, "sh", "-c", step) for _ in range(2)]
        for p in both:
            p.communicate(timeout=30)
        return self.log.read_text().split()

    def test_waits_its_turn_when_there_is_room_for_one(self):
        self.assertEqual(self.overlap("6000/16000"), ["start", "end", "start", "end"])

    def test_runs_together_when_there_is_room_for_two(self):
        self.assertEqual(self.overlap("15000/16000"), ["start", "start", "end", "end"])

    def test_a_killed_command_frees_its_place(self):
        p = self.start("6000/16000", "sh", "-c", "echo on; exec sleep 30")
        p.stdout.readline()
        p.send_signal(signal.SIGTERM)
        p.communicate(timeout=10)
        self.assertEqual(p.returncode, 128 + signal.SIGTERM)
        self.assertEqual(self.start("6000/16000", "echo", "next").communicate(timeout=10)[0], "next\n")

    def test_a_missing_command_says_127(self):
        p = self.start("9000/16000", "no-such-command-here")
        p.communicate(timeout=10)
        self.assertEqual(p.returncode, 127)


if __name__ == "__main__":
    unittest.main()
