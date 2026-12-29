"""Collect opted-in switch traces while XCTest is alive; never read app databases."""
import json
import os
import plistlib
from pathlib import Path
import re
import subprocess
import sys
import time

BUILD = Path("build")
STATUS = BUILD / "switch-trace-status.txt"
OUT = BUILD / "switch-trace.txt"
LOG = BUILD / "switch-trace-capture.log"
BUNDLE = "com.example.kenwidemon.dailywhiskers"
METHODS = ("testShadowRevealOptOutRelaunchSavingSharingAndToday",
           "testStillnessLiveAndLargestTextPortraitLandscape",
           "testSwitchObservationRejectsUnchangedState")
UUID = r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}"
FILE = re.compile(rf"({UUID})-({UUID})\.txt")
RECORD = re.compile(rf"([0-9]+\.[0-9]+) uptime=[0-9]+(?:\.[0-9]+)? fixture=({UUID}) pid=[0-9]+ test=([^\r\n]+?) event=(load\.begin|load\.complete|load\.error|binding\.set|save\.request|save\.guard\.rejected|save\.begin|save\.end|save\.state\.updated|save\.error|repository\.begin|repository\.commit)(?: [A-Za-z0-9_.=<> -]+)?")
simctl_calls = 0

def command(*args):
    global simctl_calls
    simctl_calls += 1
    return subprocess.run(["xcrun", "simctl", *args], capture_output=True,
                          text=True, timeout=15)
def devices():
    result = command("list", "devices", "--json")
    if result.returncode:
        raise RuntimeError(result.stderr.strip()[:500])
    return [(runtime, d) for runtime, group in json.loads(result.stdout)["devices"].items()
            for d in group]
def validate(path, start):
    match = FILE.fullmatch(path.name)
    if path.is_symlink() or not match or not path.is_file() or path.stat().st_size > 2048:
        raise ValueError("Unexpected trace file")
    line = path.read_text(encoding="utf-8").strip()
    rec = RECORD.fullmatch(line)
    if not rec or rec[2].lower() != match[1].lower() or sum(m in rec[3] for m in METHODS) != 1:
        raise ValueError("Unexpected trace record")
    if float(rec[1]) < start - 1:
        return None
    return line
def ready(lines):
    for method in METHODS:
        subset = [line for line in lines if method in line]
        if not any("event=load.complete" in line for line in subset):
            raise ValueError(f"Missing readiness trace for {method}")
    control = [line for line in lines if METHODS[0] in line]
    for marker in ("event=binding.set", "event=repository.commit", "event=save.state.updated"):
        if not any(marker in line for line in control):
            raise ValueError(f"Positive control trace missing {marker}")

def selected_root(device):
    """Only the fresh diagnostic simulator, never other devices or clones."""
    hosted = (os.getenv("GITHUB_ACTIONS") == "true"
              and os.getenv("RUNNER_ENVIRONMENT") == "github-hosted"
              and os.getenv("GITHUB_REPOSITORY") == "KenWidemon/daily-whiskers"
              and os.getenv("GITHUB_REF") == "refs/heads/codex/rc149-observer-20261229-ref"
              and device["name"] == "iPhone 17 Pro")
    owned = re.fullmatch(r"DW149-Observer-[0-9]+", device["name"])
    if not hosted and not owned:
        raise ValueError("Expected an isolated simulator")
    data = Path(device["dataPath"])
    expected = Path.home() / "Library/Developer/CoreSimulator/Devices" / device["udid"] / "data"
    if data != expected or data.is_symlink() or not data.is_dir():
        raise ValueError("Unexpected simulator data path")
    return data / "Containers/Data/Application"

def trace_folders(root):
    """Look for the opt-in trace only. No database reads or in-test simctl IPC."""
    if not root.is_dir():
        return
    if root.resolve() != root:
        raise ValueError("Unexpected simulator container link")
    for app in root.iterdir():
        if not re.fullmatch(UUID, app.name) or app.is_symlink():
            continue
        documents = app / "Documents"
        folder = documents / "SwitchTrace"
        if documents.is_symlink() or folder.is_symlink() or not folder.is_dir():
            continue
        if folder.resolve() != folder:
            raise ValueError("Unexpected trace path")
        metadata = app / ".com.apple.mobile_container_manager.metadata.plist"
        if metadata.is_symlink() or not metadata.is_file() or metadata.stat().st_size > 1024 * 1024:
            raise ValueError("Missing simulator container identity")
        if plistlib.loads(metadata.read_bytes()).get("MCMMetadataIdentifier") != BUNDLE:
            raise ValueError("Unexpected trace owner")
        yield folder

def run(argv):
    BUILD.mkdir(exist_ok=True)
    STATUS.write_text("INCONCLUSIVE: live collection has not completed.\n")
    OUT.write_text("")
    with LOG.open("w") as log:
        def report(message):
            log.write(f"{time.time():.3f} {message}\n")
            log.flush()
        sim = os.environ.get("SIMULATOR_ID", "").strip()
        if not re.fullmatch(UUID, sim):
            raise ValueError("Missing or invalid selected simulator")
        before = devices()
        original = [(runtime, d) for runtime, d in before if d["udid"] == sim]
        if len(original) != 1:
            raise ValueError("Selected simulator was not found")
        runtime, selected = original[0]
        root = selected_root(selected)
        if list(trace_folders(root)):
            raise ValueError("A clean simulator with no previous traces is required")
        preflight_calls = simctl_calls
        report(f"selected {sim} {runtime} {selected['name']}")
        start = time.time()
        records = {}
        scans = 0
        cpu = time.process_time()
        error = None
        next_sample = 0.0
        process = subprocess.Popen(argv)
        try:
            while process.poll() is None:
                try:
                    if time.monotonic() >= next_sample:
                        next_sample = time.monotonic() + 20
                        report(f"load averages {os.getloadavg()}")
                        try:
                            stats = subprocess.run(["vm_stat"], capture_output=True, text=True, timeout=3)
                            for line in stats.stdout.splitlines():
                                if line.startswith(("Pages free:", "Pageouts:", "Swapouts:", "Pages occupied by compressor:")):
                                    report(line)
                        except (OSError, subprocess.SubprocessError) as exc:
                            report(f"resource sample unavailable: {type(exc).__name__}")
                    scans += 1
                    for folder in trace_folders(root):
                        for path in sorted(folder.glob("*.txt")):
                            if path.name in records:
                                continue
                            line = validate(path, start)
                            if line is not None:
                                if len(records) >= 4096:
                                    raise ValueError("Trace record limit exceeded")
                                records[path.name] = line
                                report(f"captured {sim} {path.name}")
                        ordered = sorted(records.values(), key=lambda line: float(line.split(" ", 1)[0]))
                        OUT.write_text("\n".join(ordered) + ("\n" if ordered else ""), encoding="utf-8")
                except (OSError, subprocess.SubprocessError, RuntimeError) as exc:
                    report(f"transient capture error: {type(exc).__name__}: {str(exc)[:500]}")
                except ValueError as exc:
                    error = exc
                    report(f"invalid trace: {exc}")
                    break
                time.sleep(1)
        finally:
            code = process.wait()
        report(f"preflight simctl={preflight_calls} in-test simctl={simctl_calls - preflight_calls} scans={scans} collector-cpu={time.process_time() - cpu:.6f}")
        if preflight_calls != 1 or simctl_calls != preflight_calls or scans == 0:
            raise ValueError("Unexpected observer activity")
        if error:
            raise error
        ready(records.values())
        STATUS.write_text("Captured all three methods live; positive control checks present.\n")
        report(f"xctest exit={code}; unique records={len(records)}")
        return code

if __name__ == "__main__":
    try:
        if len(sys.argv) < 2:
            raise ValueError("Missing XCTest command")
        sys.exit(run(sys.argv[1:]))
    except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError) as exc:
        BUILD.mkdir(exist_ok=True)
        STATUS.write_text(f"INCONCLUSIVE live trace collection: {type(exc).__name__}: {exc}\n")
        print(STATUS.read_text(), file=sys.stderr)
        sys.exit(1)
