"""Exercise real process shutdown and the actual UI invocation, without Xcode."""
import importlib.util
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('bounded_runner', Path(__file__).with_name('run-stage.py'))
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)
ROOT = Path(__file__).resolve().parent.parent


class TimeLimitTests(unittest.TestCase):
    def execute(self, code, seconds=0.3, grace=0.2):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            started = time.monotonic()
            result = runner.run('ui', [sys.executable, '-c', code], directory,
                                deadline=runner.job_budget.now() + seconds, grace_seconds=grace)
            record = json.loads((directory / 'ui-status.json').read_text())
            log = (directory / 'ui.log').read_text()
            self.assertLess(time.monotonic() - started, seconds + grace + 3)
            return result, record, log

    def test_slow_valid_command_keeps_its_success(self):
        code, record, log = self.execute('import time; time.sleep(.15); print("completed")', seconds=2)
        self.assertEqual(code, 0)
        self.assertEqual(record['status'], 'success')
        self.assertIn('completed', log)

    def test_silent_hang_is_terminated_and_recorded(self):
        code, record, _ = self.execute('import time; time.sleep(30)')
        self.assertEqual(code, 124)
        self.assertEqual(record['status'], 'timed_out')
        self.assertEqual(record['command_exit_code'], -signal.SIGTERM)

    def test_ignored_term_is_killed_with_bounded_cleanup(self):
        code, record, log = self.execute('import signal,time; signal.signal(signal.SIGTERM, signal.SIG_IGN); print("ready",flush=True); time.sleep(30)')
        self.assertEqual(code, 124)
        self.assertTrue(record['forced_kill'])
        self.assertEqual(record['command_exit_code'], -signal.SIGKILL)
        self.assertIn('ready', log)

    def test_successful_term_handler_cannot_turn_timeout_green(self):
        code, record, log = self.execute('import signal,time,sys; signal.signal(signal.SIGTERM, lambda *a: (print("evidence finalized",flush=True),sys.exit(0))); time.sleep(30)')
        self.assertEqual(code, 124)
        self.assertEqual(record['command_exit_code'], 0)
        self.assertIn('evidence finalized', log)

    def test_exhausted_budget_does_not_launch_later_stage(self):
        code, record, _ = self.execute('raise Exception("must not start")', seconds=-.01)
        self.assertEqual(code, 124)
        self.assertNotIn('command_exit_code', record)
        self.assertIn('not started', record['error'])

    def test_descendant_holding_pipe_does_not_stall_runner(self):
        code, record, log = self.execute('import subprocess,sys; p=subprocess.Popen([sys.executable,"-c","import time; time.sleep(30)"]); print(p.pid,flush=True)')
        self.assertEqual(code, 124)
        self.assertEqual(record['command_exit_code'], 0)
        # Parent has exited, but its child's inherited pipe must still be bounded.
        self.assertTrue(log.strip().isdigit())

    def test_child_can_finalize_evidence_after_shell_and_stdout_close(self):
        with tempfile.TemporaryDirectory() as temporary:
            marker = Path(temporary) / 'finalized'
            child = ("import signal,sys,time; from pathlib import Path; "
                     f"signal.signal(signal.SIGTERM, lambda *a: (time.sleep(.1), Path({str(marker)!r}).touch(), sys.exit(0))); "
                     "time.sleep(15)")
            parent = ("import subprocess,sys,time; "
                      f"subprocess.Popen([sys.executable, '-c', {child!r}], "
                      "stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); time.sleep(15)")
            code, record, _ = self.execute(parent, seconds=1, grace=.7)
            self.assertEqual(code, 124)
            self.assertEqual(record['command_exit_code'], -signal.SIGTERM)
            self.assertTrue(marker.exists())

    def test_interruption_keeps_signal_and_failure(self):
        code, record, _ = self.execute('import os,signal,time; os.kill(os.getppid(),signal.SIGTERM); time.sleep(30)', seconds=2)
        self.assertEqual(code, 143)
        self.assertEqual(record['status'], 'interrupted')
        self.assertEqual(record['signal'], signal.SIGTERM)

    def test_budget_is_shared_across_stages_and_records_identity(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            env_file = directory / 'env'
            with patch.dict(os.environ, {'GITHUB_ENV': str(env_file), 'SOURCE_SHA': 'head',
                                         'GITHUB_RUN_ID': '12', 'CI_SHARD_ID': 'saved'}):
                runner.initialize_budget(2, directory)
                deadline = float(env_file.read_text().split('=')[1])
                budget = json.loads((directory / 'job-budget.json').read_text())
                self.assertEqual(budget['monotonic_deadline'], deadline)
                self.assertEqual(budget['shard'], 'saved')
                for stage in ('unit', 'ui'):
                    runner.run(stage, [sys.executable, '-c', 'pass'], directory, deadline=deadline)
                    record = json.loads((directory / f'{stage}-status.json').read_text())
                    self.assertEqual(record['monotonic_deadline'], deadline)
                    self.assertEqual(record['source_sha'], 'head')
                    self.assertEqual(record['shard'], 'saved')

    def test_hosted_missing_or_invalid_deadline_fails_closed(self):
        for value in ('', 'nan', 'inf', 'invalid'):
            with tempfile.TemporaryDirectory() as temporary:
                env = os.environ | {'GITHUB_ACTIONS': 'true', 'CI_EXECUTION_DEADLINE': value}
                result = subprocess.run([sys.executable, str(ROOT / 'ci/run-stage.py'), 'ui', '/usr/bin/true'],
                                        cwd=temporary, env=env, capture_output=True)
                self.assertEqual(result.returncode, 2)

    def test_hosted_budget_survives_separate_processes_and_cannot_restart(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            env = os.environ | dict(GITHUB_ACTIONS='true', GITHUB_ENV=str(root / 'env'),
                                    SOURCE_SHA='source', TESTED_SHA='tested', GITHUB_RUN_ID='123',
                                    GITHUB_RUN_ATTEMPT='1', GITHUB_JOB='app', CI_SHARD_ID='serial')
            cli = [sys.executable, str(ROOT / 'ci/run-stage.py')]

            def invoke(*args, **overrides):
                return subprocess.run([*cli, *args], cwd=root, env=env | overrides,
                                      timeout=5, capture_output=True).returncode

            self.assertEqual(invoke('init-budget', '0.15'), 0)
            key, value = (root / 'env').read_text().strip().split('=')
            env[key] = value
            self.assertEqual(invoke('init-budget', '6000'), 2)
            self.assertEqual(invoke('ui', '/usr/bin/true', GITHUB_RUN_ATTEMPT='2'), 2)
            self.assertEqual(invoke('ui', '/usr/bin/true', CI_SHARD_ID='cards'), 2)
            self.assertEqual(invoke('ui', '/usr/bin/true', CI_EXECUTION_DEADLINE=str(float(value) + 1)), 2)
            time.sleep(.2)
            self.assertEqual(invoke('release', '/usr/bin/touch', 'escaped'), 124)
            self.assertFalse((root / 'escaped').exists())
            record = json.loads((root / 'build/release-status.json').read_text())
            self.assertEqual(record['monotonic_deadline'], float(value))
            self.assertNotIn('command_exit_code', record)

    def test_full_console_pipe_cannot_block_watchdog_or_discard_log(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            env = os.environ | dict(GITHUB_ACTIONS='false',
                                    CI_EXECUTION_DEADLINE=str(runner.job_budget.now() + 1.5))
            cli = [sys.executable, str(ROOT / 'ci/run-stage.py'), 'ui', sys.executable, '-c',
                   'import sys,time; sys.stdout.write("x" * 4194304); sys.stdout.flush(); time.sleep(10)']
            with subprocess.Popen(cli, cwd=root, env=env, stdout=subprocess.PIPE) as process:
                try:
                    self.assertEqual(process.wait(timeout=5), 124)
                finally:
                    process.communicate(timeout=5)
            self.assertEqual((root / 'build/ui.log').stat().st_size, 4194304)
            record = json.loads((root / 'build/ui-status.json').read_text())
            self.assertTrue(record['console_truncated'])


if __name__ == '__main__':
    unittest.main()
