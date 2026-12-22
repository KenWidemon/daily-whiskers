"""Offline regression checks for the isolated #129 observer. No simulator or sample access.

Run with python3 ci/diagnostics/check_latency_collector.py --delayed-output
to include a 12-second subprocess control. No GitHub Actions job is started.
"""

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys
from textwrap import dedent
from unittest.mock import MagicMock, Mock, patch


def load_script(workflow, delimiter):
    """Exercise the same scripts that the observer creates on the runner."""
    start = "<<'" + delimiter + "'\n"
    end = "\n          " + delimiter + "\n"
    assert workflow.count(start) == workflow.count(end) == 1
    script = dedent(workflow.split(start)[1].split(end)[0])
    namespace = {"__name__": "fixture"}
    exec(compile(script, delimiter, "exec"), namespace)
    return namespace


REPORT = """Report for /private/work/file
Call graph:
    84 Thread_1: DispatchQueue_1: com.apple.main-thread (serial)
    + 84 start  (in dyld) + 652 [0x100]
    +    84 -[AXApp load]  (in Accessibility) + 12 [0x110]
    +      84 /private/user/data  (in Other) + 75 [0x444]
    +      84 0X123456  (in Other) + 75 [0x444]
    +      84 ???  (in Other) + 75 [0x444]
    83 Thread_2
    + 83 mach_msg2_trap  (in libsystem_kernel.dylib) + 77 [0x201]
Binary Images:
    /private/runner/path
"""


def destination(data):
    dest = Mock()
    dest.__str__ = Mock(return_value="test.profile")
    dest.is_file.return_value = data is not None
    dest.read_text.return_value = data
    return dest


def events(reason, result, role="DailyWhiskers"):
    return [
        dict(tag="trigger", reason=reason),
        dict(tag="profile", reason=reason, role=role, **result),
    ]


def controls(workflow, delayed):
    os.environ.setdefault("RUNNER_TEMP", "/tmp")
    observer = load_script(workflow, "OBSERVE")
    collect = observer["collect_profile"]
    verify = load_script(workflow, "AUDIT")["require_profiles"]

    def trial(data, code):
        def run(cmd, *, capture_output, timeout):
            assert cmd == ["/usr/bin/sample", "123", "1", "10", "-file", "test.profile"]
            assert timeout == 45 and capture_output
            message = b"Sampling completed, processing symbols... /private/runner/path"
            if code is None:
                raise subprocess.TimeoutExpired(cmd, timeout, stderr=message)
            return subprocess.CompletedProcess(cmd, code, stderr=message)

        return collect(123, destination(data), run=run)

    def reject(records):
        try:
            verify(records)
        except AssertionError:
            return
        raise AssertionError("Insufficient profiles were accepted")

    good = trial(REPORT, 0)
    assert good["status"] == "finished" and good["completion_marker"]
    assert len(good["main"]) == 2 and len(good["related"]) == 1
    assert all(item not in json.dumps(good).lower() for item in ("/private", "0x", "thread_", "???"))
    base = events("baseline-1", good)
    verify(base)
    screen = events("screen-3", good, "testmanagerd")
    springboard = events("screen-3", good, "SpringBoard")[-1]
    verify(base + screen + [springboard] + events("dismiss-12", good))
    reject(base + screen)
    reject([])
    reject(events("screen-3", good, "testmanagerd"))
    reject(base + [dict(tag="trigger", reason="dismiss-3")])
    reject(base + events("screen-3", good, "SpringBoard"))
    reject(base + events("dismiss-3", dict(good, main=[])))
    for data, code, status in [
        (None, 0, "missing_report"),
        ("empty", 0, "no_frames"),
        (None, None, "report_timeout"),
        (REPORT, None, "report_timeout"),
        (REPORT, 1, "tool_error"),
    ]:
        result = trial(data, code)
        assert result["status"] == status and result["completion_marker"]
        if data == REPORT:
            assert result["main"] == good["main"]
        reject(events("baseline-1", result))
        reject(base + events("absence-8", result))
        print("Rejected", status, "with", len(result["main"]), "retained main frames")
    # Exercise the capture path without invoking ps, sample or a simulator.
    emit = Mock()
    temp = MagicMock()
    temp.return_value.__enter__.return_value = "/tmp"
    collect_stub = Mock(return_value=good)
    observer["seen"]["DailyWhiskers"] = 123
    with patch.dict(observer, emit=emit, collect_profile=collect_stub), \
         patch.object(observer["sp"], "check_output", return_value="DailyWhiskers"), \
         patch.object(observer["tempfile"], "TemporaryDirectory", temp):
        for new_window in (None, 2, 1):
            if new_window:
                observer["armed"]["dismiss"] = (new_window, (), ())
            observer["capture"]("dismiss-3", "DailyWhiskers", 123, 1)
        tags = [call.args[0] for call in emit.call_args_list]
        assert tags == ["window_closed", "window_closed", "sample_started", "profile"]
        collect_stub.assert_called_once()
    print("Verified redaction, required targets, active windows and partial reports.")

    if delayed:
        # Simulate one second of sampling and eleven more to produce a report.
        def reporter(cmd, *, capture_output, timeout):
            child = "import time; time.sleep(1); time.sleep(11); print('ready')"
            result = subprocess.run([sys.executable, "-B", "-c", child],
                                    capture_output=capture_output, timeout=timeout)
            assert result.stdout.strip() == b"ready"
            return result

        with ThreadPoolExecutor(2) as pool:
            before = pool.submit(reporter, [], capture_output=True, timeout=10)
            after = pool.submit(collect, 123, destination(REPORT), reporter)
            try:
                before.result()
            except subprocess.TimeoutExpired:
                print("Original ten-second deadline expired as expected.")
            else:
                raise AssertionError("Original deadline accepted slow output")
            current = after.result()
            assert current["tool_seconds"] >= 12 and current["status"] == "finished"
            verify(events("baseline-1", current))
            print("Accepted delayed simulated report in", current["tool_seconds"], "seconds.")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run with Python assertions enabled")
    root = Path(__file__).resolve().parents[2]
    path = root / ".github/workflows/129-latency-20261222.yml"
    controls(path.read_text(), "--delayed-output" in sys.argv)
