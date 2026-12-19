"""python3 -m unittest discover tests"""
import json, os, shlex, subprocess, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).parents[1]
SCRIPT = ROOT / "skills/master/scripts/master_mode.py"


class MasterMode(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def run_it(self, *args, given=None, sid="s1"):
        text = given if isinstance(given, str) else json.dumps(given or {})
        env = {**os.environ, "CLAUDE_CONFIG_DIR": self.dir.name, "CLAUDE_CODE_SESSION_ID": sid}
        return subprocess.run([sys.executable, "-I", str(SCRIPT), *args], input=text, env=env, capture_output=True, text=True, timeout=20)

    def prompt(self, text, sid="s1"):
        out = self.run_it("hook-prompt", given={"session_id": sid, "prompt": text}).stdout
        return json.loads(out)["hookSpecificOutput"]["additionalContext"] if out else ""

    def state(self, sid="s1"):
        p = Path(self.dir.name) / ".master-sessions" / f"{sid}.json"
        return json.loads(p.read_text()) if p.exists() else None

    def badge(self, sid="s1"):
        return self.run_it("badge", given={"session_id": sid}).stdout

    def test_both_ways_to_type_it_turn_it_on(self):
        for sid, text in (("a", "/master add a blog"), ("b", "/master:master add a blog")):
            self.assertIn("MASTER MODE ON", self.prompt(text, sid))
            self.assertEqual(self.state(sid)["feature"], "add a blog")

    def test_other_prompts_are_left_alone(self):
        for text in ("hello", "/masterful", "run /master later", ""):
            self.assertEqual(self.prompt(text), "")
        self.assertIsNone(self.state())

    def test_the_skill_started_by_claude_turns_it_on(self):
        self.run_it("hook-skill", given={"session_id": "s1", "tool_input": {"skill": "master:master", "args": "x"}})
        self.assertEqual(self.state()["phase"], "understand")
        self.run_it("hook-skill", given={"session_id": "s2", "tool_input": {"skill": "other"}})
        self.assertIsNone(self.state("s2"))

    def test_phase_progress_and_badge(self):
        self.prompt("/master x")
        self.assertEqual(self.run_it("set", "phase=build", "progress=2/5").returncode, 0)
        self.assertIn("[MASTER:BUILD 2/5]", self.badge())
        self.run_it("set", "phase=verify")
        self.assertIn("[MASTER:VERIFY]", self.badge())
        for bad in ("phase=dance", "progress=lots", "colour=red", "word"):
            self.assertNotEqual(self.run_it("set", bad).returncode, 0)
        self.assertEqual(self.state()["phase"], "verify")

    def test_status_and_off(self):
        self.prompt("/master x")
        self.assertIn("Phase: understand", self.prompt("/master status"))
        self.assertIn("Master mode off.", self.prompt("/master off"))
        self.assertIsNone(self.state())
        self.assertEqual(self.badge(), "")

    def test_it_is_remembered_after_a_compaction(self):
        self.prompt("/master x")
        self.run_it("set", "ledger=/tmp/plan.md")
        out = self.run_it("hook-start", given={"session_id": "s1", "source": "compact"}).stdout
        self.assertIn("/tmp/plan.md", out)
        self.assertEqual(self.run_it("hook-start", given={"session_id": "s2"}).stdout, "")
        self.run_it("hook-end", given={"session_id": "s1"})
        self.assertIsNone(self.state())

    def test_bad_input_never_blocks_a_prompt(self):
        for hook in ("hook-prompt", "hook-skill", "hook-start", "hook-end", "badge"):
            for given in ("", "not json", "[]", '{"session_id": "../../etc/x", "prompt": "/master x"}', '{"session_id": 5, "prompt": "/master x"}'):
                done = self.run_it(hook, given=given)
                self.assertEqual((done.returncode, done.stdout), (0, ""), (hook, given))

    def test_the_command_it_gives_works_from_a_folder_with_spaces(self):
        folder = Path(self.dir.name) / "my plugins" / "scripts"
        folder.mkdir(parents=True)
        copy = folder / "master_mode.py"
        copy.write_text(SCRIPT.read_text())
        out = subprocess.run([sys.executable, "-I", str(copy), "hook-prompt"], input='{"session_id":"s1","prompt":"/master x"}',
                             env={**os.environ, "CLAUDE_CONFIG_DIR": self.dir.name}, capture_output=True, text=True).stdout
        line = next(l for l in json.loads(out)["hookSpecificOutput"]["additionalContext"].splitlines() if "set phase=" in l)
        words = shlex.split(line[line.index("python3"):line.index("<")])
        self.assertEqual(words[2], str(copy))

    def test_hooks_point_at_real_commands(self):
        hooks = json.loads((ROOT / "hooks/hooks.json").read_text())["hooks"]
        self.assertEqual(sorted(hooks), ["PreToolUse", "SessionEnd", "SessionStart", "UserPromptSubmit"])
        for groups in hooks.values():
            for hook in (h for g in groups for h in g["hooks"]):
                path = hook["args"][1].replace("${CLAUDE_PLUGIN_ROOT}", str(ROOT))
                self.assertTrue(Path(path).is_file())
                self.assertIn(f'"{hook["args"][2]}"', SCRIPT.read_text())


if __name__ == "__main__":
    unittest.main()
