import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

from app.configuration import PythonRunnerSettings
from app.python_runner.runner import (
    ExecutionActiveError,
    ExecutionState,
    PythonRunner,
    RunnerValidationError,
    parse_script_arguments,
    redact_command,
)
from app.runtime.events import EventBus


class PythonRunnerTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary_directory.cleanup)
        self.directory = Path(self.temporary_directory.name)
        self.runners = []

    def tearDown(self):
        for runner in self.runners:
            runner.close()

    def runner(self, **overrides) -> PythonRunner:
        values = {
            "timeout_seconds": 3.0,
            "termination_grace_seconds": 0.3,
            "output_limit_bytes": 16_384,
            "event_capacity": 64,
            "history_capacity": 5,
            "cpu_time_seconds": 0,
            "memory_limit_mb": 0,
            "process_limit": 0,
            "file_descriptor_limit": 0,
        }
        values.update(overrides)
        runner = PythonRunner(PythonRunnerSettings(**values))
        self.runners.append(runner)
        return runner

    def script(self, name: str, content: str) -> Path:
        path = self.directory / name
        path.write_text(content, encoding="utf-8")
        return path

    def run_script(self, runner: PythonRunner, path: Path, **kwargs):
        started = runner.start(path, **kwargs)
        return runner.wait(started.execution_id, 8.0)

    def test_success_streams_stdout_stderr_arguments_and_working_directory(self):
        script = self.script(
            "streams.py",
            "import pathlib, sys\n"
            "print('OUT:' + sys.argv[1], flush=True)\n"
            "print('ERR:' + sys.argv[2], file=sys.stderr, flush=True)\n"
            "print('CWD:' + str(pathlib.Path.cwd()), flush=True)\n",
        )
        working = self.directory / "work"
        working.mkdir()
        runner = self.runner()

        result = self.run_script(
            runner,
            script,
            arguments=("alpha", "beta"),
            working_directory=working,
        )

        self.assertIs(result.state, ExecutionState.SUCCEEDED)
        self.assertEqual(result.exit_code, 0)
        self.assertIn("OUT:alpha", result.stdout)
        self.assertIn(f"CWD:{working}", result.stdout)
        self.assertIn("ERR:beta", result.stderr)
        self.assertEqual(result.working_directory, str(working))
        self.assertEqual(result.command[0], sys.executable)

    def test_syntax_error_exception_and_nonzero_exit_are_isolated(self):
        cases = (
            ("syntax.py", "if True print('bad')\n", "SyntaxError"),
            ("exception.py", "raise RuntimeError('boom')\n", "RuntimeError: boom"),
            ("nonzero.py", "raise SystemExit(7)\n", None),
        )
        runner = self.runner()

        for name, source, stderr in cases:
            with self.subTest(name=name):
                result = self.run_script(runner, self.script(name, source))
                self.assertIs(result.state, ExecutionState.FAILED)
                self.assertNotEqual(result.exit_code, 0)
                if stderr:
                    self.assertIn(stderr, result.stderr)

    def test_duplicate_start_is_rejected_and_stop_cancels_infinite_loop(self):
        loop = self.script("loop.py", "while True:\n    pass\n")
        runner = self.runner(timeout_seconds=20.0)
        started = runner.start(loop)

        with self.assertRaises(ExecutionActiveError):
            runner.start(loop)
        self.assertTrue(runner.stop())
        self.assertFalse(runner.stop())
        result = runner.wait(started.execution_id, 5.0)

        self.assertIs(result.state, ExecutionState.CANCELLED)
        self.assertIn("utilisateur", result.reason)

    def test_timeout_terminates_infinite_loop(self):
        runner = self.runner(timeout_seconds=0.5)
        result = self.run_script(
            runner, self.script("timeout.py", "while True:\n    pass\n")
        )

        self.assertIs(result.state, ExecutionState.TIMED_OUT)
        self.assertIn("Délai", result.reason)

    def test_noisy_output_is_bounded_without_blocking_child(self):
        runner = self.runner(output_limit_bytes=8_192, event_capacity=16)
        script = self.script(
            "noisy.py",
            "import sys\n"
            "sys.stdout.write('x' * 200000)\n"
            "sys.stderr.write('y' * 200000)\n",
        )

        result = self.run_script(runner, script)

        self.assertIs(result.state, ExecutionState.SUCCEEDED)
        self.assertLessEqual(len(result.stdout.encode("utf-8")), 8_192)
        self.assertLessEqual(len(result.stderr.encode("utf-8")), 8_192)
        self.assertGreater(result.stdout_dropped_bytes, 0)
        self.assertGreater(result.stderr_dropped_bytes, 0)

    def test_history_is_bounded_and_contains_metadata_not_output(self):
        runner = self.runner(history_capacity=2)
        for index in range(3):
            self.run_script(
                runner,
                self.script(f"history-{index}.py", f"print({index})\n"),
            )

        history = runner.history()
        self.assertEqual(len(history), 2)
        self.assertEqual(Path(history[0].script_path).name, "history-2.py")
        self.assertGreaterEqual(history[0].duration_seconds, 0)
        self.assertFalse(hasattr(history[0], "stdout"))

    def test_state_events_are_ordered_and_runtime_bus_survives_failure(self):
        bus = EventBus(capacity=20)
        settings = PythonRunnerSettings(
            timeout_seconds=2,
            termination_grace_seconds=0.2,
            output_limit_bytes=8_192,
            event_capacity=32,
            history_capacity=3,
            cpu_time_seconds=0,
            memory_limit_mb=0,
            process_limit=0,
            file_descriptor_limit=0,
        )
        runner = PythonRunner(settings, event_bus=bus)
        self.runners.append(runner)

        failed = self.run_script(runner, self.script("bad.py", "raise ValueError('bad')\n"))
        succeeded = self.run_script(runner, self.script("good.py", "print('still alive')\n"))
        states = [event.state for event in runner.drain_events() if event.kind == "state"]
        runtime_types = [event.event_type for event in bus.snapshot()]

        self.assertIs(failed.state, ExecutionState.FAILED)
        self.assertIs(succeeded.state, ExecutionState.SUCCEEDED)
        self.assertIn(ExecutionState.RUNNING, states)
        self.assertIn(ExecutionState.SUCCEEDED, states)
        self.assertIn("python.execution.failed", runtime_types)
        self.assertIn("python.execution.succeeded", runtime_types)

    def test_safe_argument_parsing_and_command_redaction(self):
        parsed = parse_script_arguments('--name "OSYN test" --count 2')
        self.assertIn("--name", parsed)
        self.assertIn("--count", parsed)
        self.assertIn("2", parsed)
        with self.assertRaises(RunnerValidationError):
            parse_script_arguments('"unterminated')

        command = redact_command(
            (sys.executable, "tool.py", "--token", "secret", "--api-key=value", "ok")
        )
        self.assertNotIn("secret", command)
        self.assertIn("--api-key=••••", command)

    def test_invalid_script_and_working_directory_are_rejected(self):
        runner = self.runner()
        text = self.directory / "not-python.txt"
        text.write_text("hello", encoding="utf-8")
        script = self.script("valid.py", "print('ok')\n")

        with self.assertRaisesRegex(RunnerValidationError, r"\.py"):
            runner.start(text)
        with self.assertRaisesRegex(RunnerValidationError, "dossier de travail"):
            runner.start(script, working_directory=self.directory / "missing")

    @unittest.skipUnless(os.name == "posix", "process groups are a POSIX validation")
    def test_stop_kills_remaining_child_processes(self):
        pid_file = self.directory / "child.pid"
        script = self.script(
            "children.py",
            "import pathlib, subprocess, sys, time\n"
            "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
            "pathlib.Path(sys.argv[1]).write_text(str(child.pid))\n"
            "while True: time.sleep(0.1)\n",
        )
        runner = self.runner(timeout_seconds=20.0)
        started = runner.start(script, arguments=(str(pid_file),))
        deadline = time.monotonic() + 3
        while not pid_file.exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertTrue(pid_file.exists())
        child_pid = int(pid_file.read_text())

        runner.stop()
        result = runner.wait(started.execution_id, 5)

        self.assertIs(result.state, ExecutionState.CANCELLED)
        deadline = time.monotonic() + 2
        while _process_alive(child_pid) and time.monotonic() < deadline:
            time.sleep(0.03)
        self.assertFalse(_process_alive(child_pid))

    @unittest.skipUnless(os.name == "posix", "RLIMIT_CPU is POSIX-only")
    def test_cpu_limit_fails_cleanly(self):
        runner = self.runner(timeout_seconds=5, cpu_time_seconds=1)
        result = self.run_script(
            runner, self.script("cpu.py", "while True:\n    pass\n")
        )

        self.assertIs(result.state, ExecutionState.FAILED)
        self.assertIn("CPU", result.reason)


def _process_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    status = Path(f"/proc/{pid}/stat")
    if status.exists():
        try:
            return status.read_text().split()[2] != "Z"
        except (OSError, IndexError):
            pass
    return True


if __name__ == "__main__":
    unittest.main()
