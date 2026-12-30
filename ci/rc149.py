"""One branch, one new push, four exact methods followed by three real controls."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

REF = "refs/heads/codex/rc149-ax-20261229-8ab212e"
BASE = "0b1d3dcc335df53a38dbc6652681cf45c10f2df5"
PROPOSAL = "5017f53d6ac0c2f62fa97e27f796a57a01f1acb5"
NAMES = ["DailyWhiskersUITests/SavedCardsTests.swift", "DailyWhiskersUITests/StillnessModeTests.swift"]
PATCH = Path("ci/rc149-controls.patch")
BUILD = Path("build")
LOCK = Path("DailyWhiskers.xcodeproj/project.xcworkspace/xcshareddata/swiftpm/Package.resolved")
TESTS = {
    "phone": [
        "SavedCardsTests/testSaveRelaunchReopenShareRemoveAndConfirmedClear",
        "StillnessModeTests/testAppPreferenceLiveChangesAndMotionResumption",
        "StillnessModeTests/testLargestTextSettingInPortraitAndLandscape",
        "StillnessModeTests/testPersistenceLifecycleCardNavigationAndAuth",
    ],
    "controls": [
        "SavedCardsTests/testControlOpenAndExpiredMenu",
        "SavedCardsTests/testControlActualRemoval",
        "StillnessModeTests/testControlUntouchedAndLateSwitch",
    ],
}
SOURCE = {
    "phone": ["2ceddde833788dd9a7784cbce747704e6cb24fddf6128991e05f36dcbea12ef6",
              "6926277aa32551a004485b7a1eb260305c896c386fa9b816c233a6e79582993d"],
    "controls": ["c32a69f8ee6d048ae76d597b0b6924abf274ea39cae809dbb2e11bff41aa93e1",
                 "02976d6d527022e9562fca06e86283414430c189b9f93ced6e46a848b72b10c9"],
}


def require(condition, reason):
    if not condition:
        raise SystemExit("Unqualified: " + reason)


def git(*args):
    return subprocess.check_output(["git", *args], text=True).strip()


def digest(filename):
    return hashlib.sha256(Path(filename).read_bytes()).hexdigest()


def record(name, value):
    with (BUILD / name).open("x") as out:
        json.dump(value, out, indent=2)


def guard():
    env = os.environ
    require(env["GITHUB_REPOSITORY"] == "KenWidemon/daily-whiskers" and
            env["GITHUB_REPOSITORY_ID"] == "1162151565", "repository")
    require(env["GITHUB_REF"] == REF and env["GITHUB_EVENT_NAME"] == "push" and
            env["GITHUB_RUN_ATTEMPT"] == "1", "ref, event or attempt")
    event = json.loads(Path(env["GITHUB_EVENT_PATH"]).read_text())
    head = git("rev-parse", "HEAD")
    require(head == env["GITHUB_SHA"] == event["after"] and event["ref"] == REF and
            event["created"] is True and event["deleted"] is False and event["forced"] is False and
            event["before"] == "0" * 40, "fresh ref or tip")
    require(git("show", "-s", "--format=%P", head) == PROPOSAL and
            git("show", "-s", "--format=%P", PROPOSAL) == BASE, "ancestry")
    require(git("rev-parse", BASE + "^{tree}") == "85d0b09f60652eed6ed02ea661fc2e55482854d5" and
            git("rev-parse", PROPOSAL + "^{tree}") == "8ab212e7f5676a8844d4063837b6be0c55172c51", "base or proposal tree")
    require(git("diff", "--name-only", BASE, PROPOSAL).splitlines() == NAMES, "source scope")
    additions = [".github/workflows/rc149-qualification.yml", str(PATCH), "ci/rc149.py"]
    require(git("diff", "--no-renames", "--name-status", PROPOSAL, head).splitlines()
            == ["A\t" + item for item in additions], "diagnostic additions")
    require(digest(PATCH) == "ecfdb05afa5a6a857af861be01e9dfdf2fcc012fe515e1c158fb8c0201e190ad", "control patch")
    require(digest(LOCK) == "3bb3e27dffbde9b0fada76b1078a32c02986e0382713a9ab98d68329f6b30e47", "lock")
    require(digest("ci/test-app.sh") == "d73daa7544702a06e3b5496880dfa8a238adc22e2c9077787979d84f7037de8c", "UI command")
    require([digest(f) for f in NAMES] == SOURCE["phone"], "original proposed test files")
    require(not git("diff", "--cached", "--name-only") and
            set(git("diff", "--name-only").splitlines()) <= {"DailyWhiskers.xcodeproj/project.pbxproj"},
            "unexpected tracked edits")
    subprocess.run(["git", "apply", "--check", str(PATCH)], check=True)
    return dict(ref=REF, run=env["GITHUB_RUN_ID"], attempt=1, head=head, tree=git("rev-parse", "HEAD^{tree}"),
                proposal=PROPOSAL, base=BASE, hashes={p: digest(p) for p in additions + NAMES + [str(LOCK)]})


def prepared():
    tmp = Path(os.environ["RUNNER_TEMP"])
    device = os.environ["SIMULATOR_ID"]
    require(re.fullmatch(r"[0-9A-Fa-f]{8}(?:-[0-9A-Fa-f]{4}){3}-[0-9A-Fa-f]{12}", device), "simulator ID")
    devices = json.loads((tmp / "simulators.json").read_text())["devices"]
    selected = [(runtime, d["name"]) for runtime, group in devices.items() for d in group
                if d["udid"] == device and d["isAvailable"]]
    require(len(selected) == 1 and selected[0][1] == "iPhone 17 Pro" and
            selected[0][0].startswith("com.apple.CoreSimulator.SimRuntime.iOS-26-4"), "simulator")
    require((tmp / "Package.resolved.expected").read_bytes() == LOCK.read_bytes(), "resolution drift")
    require(Path("DailyWhiskers/Resources/GoogleService-Info.plist").read_bytes() ==
            Path("ci/firebase-test-config.plist").read_bytes(), "offline fixture")
    pins = {row["identity"].lower(): row["state"]["revision"] for row in json.loads(LOCK.read_text())["pins"]}
    actual = {p.name.lower(): git("-C", str(p), "rev-parse", "HEAD")
              for p in (BUILD / "SourcePackages/checkouts").iterdir() if p.is_dir()}
    require(actual == pins and len(pins) == 14, "locked package revisions")
    return dict(simulator=device, runtime=selected[0][0], packages=actual)


def command(stage):
    template = Path("ci/test-app.sh").read_text()
    old = [line for line in template.splitlines(keepends=True) if "-only-testing:" in line]
    require(len(old) == 6 and "".join(old) in template, "selector layout")
    wanted = [TESTS[stage][0], "StillnessModeTests"] if stage == "phone" else TESTS[stage]
    new = "".join("      -only-testing:DailyWhiskersUITests/" + name + " " + chr(92) + "\n" for name in wanted)
    result = template.replace("".join(old), new).replace("build/SmokeResults.xcresult", f"build/{stage}.xcresult")
    if stage == "controls":
        result = result.replace("build/SmokeDerivedData", "build/ControlDerivedData")
    return result


def check_output(stage, summary, tests, log, simulator):
    expected = TESTS[stage]
    counts = {"result": "Passed", "totalTestCount": len(expected), "passedTests": len(expected),
              "failedTests": 0, "skippedTests": 0, "expectedFailures": 0}
    require(all(summary.get(k) == v for k, v in counts.items()), stage + " counts")
    config, = summary["devicesAndConfigurations"]
    target = {"architecture": "arm64", "deviceId": simulator, "modelName": "iPhone 17 Pro",
              "osVersion": "26.4.1", "osBuildNumber": "23E254a", "platform": "iOS Simulator"}
    require(all(config["device"].get(k) == v for k, v in target.items()), "toolchain runtime")

    def cases(nodes):
        for node in nodes:
            if node.get("nodeType") == "Test Case":
                require(node["result"] == "Passed" and not node.get("children"), "case failed or repeated")
                yield node["nodeIdentifier"].removesuffix("()")
            yield from cases(node.get("children", []))

    require(sorted(cases(tests["testNodes"])) == sorted(expected), "method inventory")
    for verdict in ("started", "passed"):
        events = re.findall(r"Test Case '-\[DailyWhiskersUITests\.(\w+) (\w+)\]' " + verdict, log)
        require(sorted(a + "/" + b for a, b in events) == sorted(expected), "execution count")
    require(log.count("** TEST SUCCEEDED **") == 1 and "CI_SMOKE_TESTING" in log and
            "CODE_SIGNING_ALLOWED = NO" in log and "ci-smoke-offline" in log, "offline UI invocation")
    for method, values in zip(expected, ["", "0101", "0", "0101"] if stage == "phone" else ["", "", "0"]):
        marker = "Test Case '-[DailyWhiskersUITests." + method.replace("/", " ") + "]' "
        section = log.split(marker + "started.")[1].split(marker + "passed")[0]
        presses = re.findall(r'Press "([01])" Switch for', section)
        require(presses == list(values), "single switch input sequence " + method)
    if stage == "phone":
        window = log.split("Added attachment named '05 Saved Card Options accessibility'")[1]
        window = window.split('Tap "saved-card-options" Button')[0]
        require(len(re.findall(r"Tap Target Application .*\[0\.05, 0\.70\]", window)) == 1 and
                "saved-card-share" in window and "saved-card-toggle" in window and
                "07 Empty collection accessibility" in log and "DW149RC " not in log, "complete stripped flow")
    else:
        lines = re.findall(r"^DW149RC (.+)$", log, re.M)
        require(len(lines) == len(set(lines)) == 7, "control record count")

        def read(expr):
            matches = [m for line in lines if (m := re.fullmatch(expr, line))]
            require(len(matches) == 1, "missing or duplicate control record")
            return list(map(float, matches[0].groups()))

        removed, fallback = read(r"saved removed observed=Optional\(false\) duration=([0-9.]+) seconds fallbackResult=false duration=([0-9.]+) seconds")
        opened, = read(r"saved open observed=nil duration=([0-9.]+) seconds")
        held, = read(r"saved open unchanged=([0-9.]+) seconds")
        closed, = read(r"saved closed observed=Optional\(true\) duration=([0-9.]+) seconds")
        expired, = read(r"saved expired observed=nil elapsed=([0-9.]+) seconds")
        require(0 < min(removed, opened, closed) and max(removed, opened, closed) < 5 <= min(held, expired)
                and fallback >= 10, "saved card control limits")
        for value in ("0", "1"):
            wrong, right, held, late = read("still state=" + value +
                r" opposite=false timely=true wrongDuration=([0-9.]+) seconds confirmed=([0-9.]+) seconds unchanged=([0-9.]+) seconds late=false elapsed=([0-9.]+) seconds")
            require(0 < wrong < right < 5 <= held < late, "untouched switch window or expired result")


def run(stage):
    if stage == "controls":
        subprocess.run(["git", "apply", str(PATCH)], check=True)
    require([digest(f) for f in NAMES] == SOURCE[stage], stage + " sources")
    script = BUILD / (stage + "-ui.sh")
    with script.open("x") as stream:
        stream.write(command(stage))
    record(stage + "-source.json", dict(methods=TESTS[stage], source=SOURCE[stage], command=digest(script)))
    bundle = BUILD / (stage + ".xcresult")
    require(not bundle.exists() and not (BUILD / (stage + "-status.json")).exists(), "existing evidence")
    print("Starting isolated " + stage + " command once.", flush=True)
    result = subprocess.run(["python3", "ci/run-stage.py", stage, "bash", str(script), "ui"])
    reports = {}
    if bundle.is_dir():
        for report in ("summary", "tests"):
            output = subprocess.check_output(["xcrun", "xcresulttool", "get", "test-results", report, "--path", str(bundle)])
            reports[report] = json.loads(output)
            record(stage + "-" + report + ".json", reports[report])
    require(result.returncode == 0, stage + " exit status " + str(result.returncode))
    check_output(stage, reports["summary"], reports["tests"], (BUILD / (stage + ".log")).read_text(),
                 os.environ["SIMULATOR_ID"])
    require([digest(f) for f in NAMES] == SOURCE[stage], "source drift")


if __name__ == "__main__":
    identity = guard()
    if sys.argv[1:] == ["guard"]:
        require(not git("status", "--porcelain", "--untracked-files=no"), "initial checkout")
        BUILD.mkdir(exist_ok=True)
        record("rc149-source.json", identity)
    elif sys.argv[1:] == ["compare"]:
        require(json.loads((BUILD / "rc149-source.json").read_text()) == identity, "preparation identity")
        record("rc149-inputs.json", prepared())
        run("phone")
        run("controls")
        record("rc149-result.json", dict(methods=TESTS, counts=[4, 3], head=identity["head"]))
        print("Seven methods passed. Independent timing and attachment review required.")
    else:
        raise SystemExit("Expected guard or compare")
