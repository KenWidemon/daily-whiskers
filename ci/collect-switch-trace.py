"""Collect diagnostic trace only; never copy the app database or user data."""
import os
from pathlib import Path
import re
import subprocess
import sys

build = Path("build")
build.mkdir(exist_ok=True)
status = build / "switch-trace-status.txt"
out = build / "switch-trace.txt"
methods = (
    "testShadowRevealOptOutRelaunchSavingSharingAndToday",
    "testStillnessLiveAndLargestTextPortraitLandscape",
)
try:
    sim = os.environ.get("SIMULATOR_ID", "").strip()
    if not sim:
        raise ValueError("No simulator was selected; setup did not reach simulator selection")
    container = Path(subprocess.run(
        ["xcrun", "simctl", "get_app_container", sim,
         "com.example.kenwidemon.dailywhiskers", "data"],
        capture_output=True, text=True, check=True, timeout=30,
    ).stdout.strip())
    folder = container / "Documents" / "SwitchTrace"
    files = sorted(folder.glob("*.txt"))
    lines = []
    name_pattern = re.compile(r"[0-9A-Fa-f-]{36}-[0-9A-Fa-f-]{36}\.txt")
    for path in files:
        if path.is_symlink() or not name_pattern.fullmatch(path.name) or path.stat().st_size > 2048:
            raise ValueError("Unexpected trace file")
        line = path.read_text(encoding="utf-8").strip()
        if not any(method in line for method in methods) or " event=" not in line:
            raise ValueError("Unexpected trace record")
        lines.append(line)
    lines.sort(key=lambda line: float(line.split(" ", 1)[0]))
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    for method in methods:
        subset = [line for line in lines if method in line]
        present = any("event=load.complete" in line for line in subset)
        print(f"{method}: {len(subset)} records; load.complete={present}")
        if not present:
            raise ValueError(f"Missing readiness trace for {method}")
    control = [line for line in lines if methods[0] in line]
    for marker in ("event=binding.set", "event=repository.commit", "event=save.state.updated"):
        if not any(marker in line for line in control):
            raise ValueError(f"Positive control trace missing {marker}")
    status.write_text("Captured both methods; positive control checks present.\n", encoding="utf-8")
except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
    status.write_text(f"INCONCLUSIVE trace collection: {type(exc).__name__}: {exc}\n", encoding="utf-8")
    print(status.read_text(), file=sys.stderr)
    sys.exit(1)
