"""Record failures and bound process groups before the job's evidence reserve."""
import json
import math
import os
from pathlib import Path
import select
import selectors
import signal
import subprocess
import sys
import time

import job_budget


def write_record(path, record):
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(record, indent=2))
    temporary.replace(path)


def initialize_budget(seconds, directory=Path('build')):
    if not math.isfinite(seconds) or seconds <= 0:
        raise ValueError('Execution budget must be positive and finite')
    directory.mkdir(parents=True, exist_ok=True)
    deadline = job_budget.now() + seconds
    # An exclusive create prevents a later stage from refreshing the budget.
    with (directory / 'job-budget.json').open('x') as output:
        json.dump(dict(job_budget.identity(), started=time.time(), execution_seconds=seconds,
                       monotonic_deadline=deadline), output, indent=2)
    with open(os.environ['GITHUB_ENV'], 'a') as output:
        output.write(f'CI_EXECUTION_DEADLINE={deadline}\n')


def mirror_to_console(chunk):
    # Keep the watchdog independent of console backpressure. A writable pipe
    # accepts PIPE_BUF bytes. The stage log always gets the full stream first.
    try:
        fd = sys.stdout.fileno()
        for offset in range(0, len(chunk), select.PIPE_BUF):
            if not select.select([], [fd], [], 0)[1]:
                return False
            part = chunk[offset:offset + select.PIPE_BUF]
            if os.write(fd, part) != len(part):
                return False
        return True
    except (OSError, ValueError):
        return False


def signal_group(process, signum):
    try:
        os.killpg(process.pid, signum)
        return True
    except ProcessLookupError:
        return False


def run(stage, command, directory=Path('build'), *, deadline=None, grace_seconds=60):
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f'{stage}-status.json'
    start = job_budget.now()
    record = dict(job_budget.identity(), stage=stage, status='running', started=time.time())
    if deadline is not None:
        if not math.isfinite(deadline):
            raise ValueError('Execution deadline must be finite')
        record['monotonic_deadline'] = deadline
    write_record(path, record)
    interrupted = []
    previous_handlers = {}
    process = None
    code = 127
    reason = None
    try:
        for signum in (signal.SIGTERM, signal.SIGINT):
            previous_handlers[signum] = signal.signal(signum, lambda sig, frame: interrupted.append(sig))
        with (directory / f'{stage}.log').open('wb') as log:
            if deadline is not None and job_budget.now() >= deadline:
                reason = 'timed_out'
                record['error'] = 'Execution budget exhausted before stage; command not started'
            else:
                process = subprocess.Popen(command, stdout=subprocess.PIPE,
                                           stderr=subprocess.STDOUT, start_new_session=True)
                with selectors.DefaultSelector() as selector:
                    selector.register(process.stdout, selectors.EVENT_READ)
                    shutdown_at = None
                    while True:
                        now = job_budget.now()
                        if reason is None and interrupted:
                            reason = 'interrupted'
                            record['signal'] = interrupted[0]
                        if reason is None and deadline is not None and now >= deadline:
                            reason = 'timed_out'
                        if reason is not None and shutdown_at is None:
                            shutdown_at = now + grace_seconds
                            record.update(status=reason, termination_signal='SIGTERM')
                            write_record(path, record)
                            # xcodebuild gets time to finalize the result bundle.
                            signal_group(process, signal.SIGTERM)
                        if shutdown_at is not None and now >= shutdown_at:
                            signal_group(process, signal.SIGKILL)
                            record['forced_kill'] = True
                            break
                        for key, _ in selector.select(timeout=0.05):
                            chunk = os.read(key.fileobj.fileno(), 65536)
                            if chunk:
                                log.write(chunk)
                                log.flush()
                                if not mirror_to_console(chunk):
                                    record['console_truncated'] = True
                            else:
                                selector.unregister(key.fileobj)
                        if process.poll() is not None and not selector.get_map():
                            # The deadline or cancellation can arrive during the final read.
                            expired = deadline is not None and job_budget.now() >= deadline
                            if reason is None and (interrupted or expired):
                                continue
                            # A child finalizing its bundle can outlive the shell
                            # and close stdout. Give the group its grace period.
                            if reason is not None and signal_group(process, 0):
                                continue
                            break
                process.stdout.close()
                try:
                    code = process.wait(timeout=5)
                    record['command_exit_code'] = code
                except subprocess.TimeoutExpired:
                    record['error'] = 'Process did not reap after bounded shutdown'
                    code = 137
                # A child can survive after the parent closes its output. Never
                # leave timeout/cancellation descendants running during collection.
                if reason is not None and signal_group(process, signal.SIGKILL):
                    record['forced_kill'] = True
    except OSError as error:
        record['error'] = type(error).__name__
        if process is not None:
            signal_group(process, signal.SIGKILL)
            try:
                record['command_exit_code'] = process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                record['error'] = 'Process did not reap after bounded shutdown'
        code = 127
    finally:
        for signum, handler in previous_handlers.items():
            signal.signal(signum, handler)
    if reason == 'timed_out':
        code = 124
    elif reason == 'interrupted':
        code = 128 + interrupted[0]
    elif code < 0:
        code = 128 - code
    record.update(status=reason or ('success' if code == 0 else 'failure'), exit_code=code,
                  ended=time.time(), duration_seconds=round(job_budget.now() - start, 2))
    write_record(path, record)
    return code


if __name__ == '__main__':
    try:
        if sys.argv[1] == 'init-budget':
            initialize_budget(float(sys.argv[2]))
            sys.exit(0)
        if os.getenv('GITHUB_ACTIONS') == 'true':
            deadline = job_budget.hosted_context(Path('build'))['monotonic_deadline']
        else:
            raw = os.getenv('CI_EXECUTION_DEADLINE')
            deadline = float(raw) if raw else None
        sys.exit(run(sys.argv[1], sys.argv[2:], deadline=deadline))
    except (KeyError, OSError, ValueError, IndexError) as error:
        print(f'::error::{error}', file=sys.stderr)
        sys.exit(2)
