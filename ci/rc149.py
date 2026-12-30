"""One branch, one new push, four exact methods followed by three real controls."""
import hashlib
import json
import os
from math import isfinite
import shlex
import tempfile
import time
from pathlib import Path
import re
import subprocess
import sys

REF = "refs/heads/codex/rc149-saved-20261230-ff3eea6"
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
    "controls": ["18647d5f5fc0b1a534f42e515e893dad5716d1be78833c91acef1466eefca970",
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


WORKFLOW = ".github/workflows/rc149-qualification.yml"
PROPOSAL_TREE = "8ab212e7f5676a8844d4063837b6be0c55172c51"
CONTROL_TREE = "ff3eea6687159669b8a62e34c0ba003806d43e70"
REVIEWED_PATCH = "35386a039086cdfd053f4ec3827e18bf7c4c47347bc8a28d80fd16d90d3e56a0"
COMMANDS = {"phone": "d3734563b2269792009bc632b95047bc2171f71177766b324c408f9a13b7ef9e",
            "controls": "9162dfaf420b93f6e399b8c6ec25558e00c8f4acf1919f53bc9b7276c56b1873"}
PINNED = {
    WORKFLOW: "f921f1f009ec9dff248a4f5d783c30c58f1adbfe0e536d84800d141ddbb4344d",
    str(PATCH): "1ddc87ef583768834c3f2e39407d2e7d93ab03ffafa7333b6ff43dddd26ed905",
    str(LOCK): "3bb3e27dffbde9b0fada76b1078a32c02986e0382713a9ab98d68329f6b30e47",
    "ci/test-app.sh": "d73daa7544702a06e3b5496880dfa8a238adc22e2c9077787979d84f7037de8c",
    "ci/prepare-app.sh": "a01669907a610bc94b4ce91dc074099f09195bacaa5f49f0898927a0098245e8",
    "ci/run-stage.py": "1ba45639fc4d863dd03eec7f32fb8c4e9c97e50c36dee3c896a822f2a19c0f7b",
    "ci/firebase-test-config.plist": "a0ea15eca2177b5165974ad233f4a62d897b03d0a6f51c518172af74f894599d",
}
DEVELOPER = "/Applications/Xcode_26.6.app/Contents/Developer"
PROJECT = "DailyWhiskers.xcodeproj/project.pbxproj"
FRESH = {"phone": "SmokeDerivedData", "controls": "ControlDerivedData"}
TYPES = ("phone", "controls")


def unique(data):
    def obj(pairs):
        require(len(dict(pairs)) == len(pairs), "duplicate JSON field")
        return dict(pairs)
    return json.loads(data, object_pairs_hook=obj, parse_constant=lambda v: require(False, "nonfinite JSON"))


def load(path):
    return unique(Path(path).read_bytes())


def exact(value):
    return json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":"))


def patch_bytes():
    # The branch file omits the whitespace-only prefix of one empty line of context.
    # Restore it, then pin and apply exactly the reviewed git diff.
    raw = PATCH.read_bytes()
    require(raw.count(b"\n\n") == 1, "patch context")
    patch = raw.replace(b"\n\n", b"\n \n")
    require(hashlib.sha256(patch).hexdigest() == REVIEWED_PATCH, "canonical control patch")
    return patch


def verify_tree():
    with tempfile.TemporaryDirectory() as tmp:
        env = dict(os.environ, GIT_INDEX_FILE=str(Path(tmp) / "index"))
        subprocess.run(["git", "read-tree", PROPOSAL], env=env, check=True)
        subprocess.run(["git", "apply", "--cached", "-"], input=patch_bytes(), env=env, check=True)
        tree = subprocess.check_output(["git", "write-tree"], env=env, text=True).strip()
    require(tree == CONTROL_TREE, "applied control tree")


def guard():
    require(__debug__, "checks disabled")
    env = os.environ
    require(env["GITHUB_REPOSITORY"] == "KenWidemon/daily-whiskers" and
            env["GITHUB_REPOSITORY_ID"] == "1162151565", "repository")
    require(env["GITHUB_REF"] == REF and env["GITHUB_EVENT_NAME"] == "push" and
            env["GITHUB_RUN_ATTEMPT"] == "1", "ref, event or attempt")
    require(re.fullmatch(r"[1-9][0-9]*", env["GITHUB_RUN_ID"]), "run ID")
    require(env["RUNNER_OS"] == "macOS" and env["RUNNER_ARCH"] == "ARM64" and
            env["DEVELOPER_DIR"] == DEVELOPER and os.uname().machine == "arm64", "host toolchain")
    event = load(env["GITHUB_EVENT_PATH"])
    head = git("rev-parse", "HEAD")
    require(event["repository"]["id"] == 1162151565 and
            event["repository"]["full_name"] == env["GITHUB_REPOSITORY"] and
            head == env["GITHUB_SHA"] == env["GITHUB_WORKFLOW_SHA"] == event["after"] and
            env["GITHUB_WORKFLOW_REF"] == env["GITHUB_REPOSITORY"] + "/" + WORKFLOW + "@" + REF and
            event["ref"] == REF and event["created"] is True and event["deleted"] is False and
            event["forced"] is False and event["before"] == "0" * 40, "fresh ref or tip")
    require(git("show", "-s", "--format=%P", head) == PROPOSAL and
            git("show", "-s", "--format=%P", PROPOSAL) == BASE, "ancestry")
    require(git("rev-parse", BASE + "^{tree}") == "85d0b09f60652eed6ed02ea661fc2e55482854d5" and
            git("rev-parse", PROPOSAL + "^{tree}") == PROPOSAL_TREE, "base or proposal tree")
    require(git("diff", "--name-only", BASE, PROPOSAL).splitlines() == NAMES, "source scope")
    additions = [WORKFLOW, str(PATCH), "ci/rc149.py"]
    require(git("diff", "--no-renames", "--name-status", PROPOSAL, head).splitlines()
            == ["A\t" + p for p in additions], "diagnostic additions")
    require(all(git("ls-tree", head, f).startswith("100644 blob ") for f in additions), "file modes")
    require(not git("diff", "--cached", "--name-only") and
            set(git("diff", "--name-only").splitlines()) <= {PROJECT} and
            not git("ls-files", "--others", "--exclude-standard"), "unexpected checkout edits")
    require(digest(PROJECT) in ("7e55c30916351f83fddb57dd4cf991b3a7a6a0de405877811c428ef5a2917e5c",
                                "1509ae8ee045941f3784a98696a05fc318b848a8b0068bc7ab92efacd85c68a4"), "generated project")
    for path, want in PINNED.items():
        require(digest(path) == want, "pinned input " + path)
    require([digest(f) for f in NAMES] == SOURCE["phone"], "original proposed test files")
    verify_tree()
    return dict(ref=REF, run=env["GITHUB_RUN_ID"], attempt=1, head=head, tree=git("rev-parse", "HEAD^{tree}"),
                proposal=PROPOSAL, base=BASE, proposal_tree=PROPOSAL_TREE, control_tree=CONTROL_TREE,
                patch=REVIEWED_PATCH, hashes={p: digest(p) for p in [*PINNED, "ci/rc149.py", *NAMES]})


def success(stage):
    status = load(BUILD / (stage + "-status.json"))
    require(status["stage"] == stage and status["status"] == "success" and
            type(status["exit_code"]) is int and status["exit_code"] == 0 and
            0 < status["started"] < status["started"] + status["duration_seconds"] <= time.time() + 0.01,
            "stage status " + stage)
    return status


def prepared():
    tmp = Path(os.environ["RUNNER_TEMP"])
    device = os.environ["SIMULATOR_ID"]
    require(re.fullmatch(r"[0-9A-Fa-f]{8}(?:-[0-9A-Fa-f]{4}){3}-[0-9A-Fa-f]{12}", device), "simulator ID")
    devices = load(tmp / "simulators.json")["devices"]
    selected = [(runtime, d["name"]) for runtime, group in devices.items() for d in group
                if d["udid"] == device and d["isAvailable"] is True]
    require(len(selected) == 1 and selected[0][1] == "iPhone 17 Pro" and
            selected[0][0] in ("com.apple.CoreSimulator.SimRuntime.iOS-26-4", "com.apple.CoreSimulator.SimRuntime.iOS-26-4-1"), "simulator")
    require((tmp / "Package.resolved.expected").read_bytes() == LOCK.read_bytes(), "resolution drift")
    require(Path("DailyWhiskers/Resources/GoogleService-Info.plist").read_bytes() ==
            Path("ci/firebase-test-config.plist").read_bytes(), "offline fixture")
    pins = {row["identity"].lower(): row["state"]["revision"] for row in json.loads(LOCK.read_text())["pins"]}
    actual = {p.name.lower(): git("-C", str(p), "rev-parse", "HEAD")
              for p in (BUILD / "SourcePackages/checkouts").iterdir() if p.is_dir()}
    require(actual == pins and len(pins) == 14, "locked package revisions")
    prepare = success("prepare")
    resolve = success("resolve")
    require(prepare["started"] + prepare["duration_seconds"] <= resolve["started"] + 0.005, "prepare order")
    require(digest(BUILD / "toolchain.txt") == "f93a3422d57e20b5128a9f06ed1ef7b121bb2ed79385d6badfbf03ad0d609476",
            "Xcode 26.6 build, Swift and SDK")
    require(("Simulator: iPhone 17 Pro / iOS 26.4.1 / " + device) in (BUILD / "prepare.log").read_text().splitlines(),
            "pinned simulator selection")
    return dict(simulator=device, runtime=selected[0][0], packages=actual, toolchain=digest(BUILD / "toolchain.txt"))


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


def timestamp(a, k):
    return a['epochUTC'] + a[k] * 1e-09


FIVE = 5_000_000_000
order = {'removal': 'persisted beforeMenu menuReady remove removed removedVisible fallback stillRemoved Empty_after_removal Empty_after_relaunch', 'menu': 'persisted beforeMenu menuReady open openHold stillOpen outside closed closedVisible closedHold expired afterExpiry'}
order = {flow: [x.replace('_', ' ') for x in s.split()] for (flow, s) in order.items()}


def verify_clock(trace, flow):
    out = {}
    require([r['step'] for r in trace] == order[flow], 'missing, duplicated or disordered steps')
    epoch = trace[0]['epochUTC']
    prev = 0
    wall = epoch
    for (i, r) in enumerate(trace):
        step = r['step']
        require(type(r['sequence']) is int and r['sequence'] == i and (r['flow'] == flow), 'wrong method or sequence')
        require(r['epochUTC'] == epoch and isfinite(epoch) and (epoch > 0) and isfinite(r['loggedUTC']) and (r['loggedUTC'] >= wall), 'UTC sequence')
        fields = 'flow step sequence epochUTC loggedUTC startNs endNs'
        if step == 'persisted':
            fields += ' rows sameQuote sameVibe'
        elif step == 'remove':
            fields += ' target'
        elif step == 'outside':
            fields += ' x y'
        else:
            fields += ' deadlineNs'
            if step in ('open', 'removed', 'closed', 'expired'):
                fields += ' result'
            elif step == 'fallback':
                fields += ' foundSaved'
            elif step in ('menuReady', 'stillOpen'):
                fields += ' remove share removeReady shareReady sheet value x y w h'
            elif step.startswith('Empty after '):
                fields += ' rows label marker'
            elif step not in ('openHold', 'closedHold'):
                fields += ' id label value enabled hittable foreground menuCount alerts sheet'
        require(set(r) == set(fields.split()), 'missing or unexpected fields')
        for k in ('rows', 'menuCount', 'alerts'):
            if k in r:
                require(type(r[k]) is int, 'mistyped count')
        for k in ('x', 'y', 'w', 'h', 'epochUTC', 'loggedUTC'):
            if k in r:
                require(type(r[k]) in (int, float) and isfinite(r[k]), 'invalid coordinate or UTC')
        (a, b) = (r['startNs'], r['endNs'])
        require(type(a) is int and type(b) is int and (0 <= prev <= a < b), 'missing or overlapping measured interval')
        require(timestamp(r, 'endNs') <= r['loggedUTC'] + 0.002, 'monotonic clock disagrees with UTC')
        prev = b
        wall = r['loggedUTC']
        out[step] = r
        if step == 'persisted':
            require(r['rows'] == 1 and r['sameQuote'] is True and (r['sameVibe'] is True), 'missing persisted identity')
            continue
        if step in ('remove', 'outside'):
            if step == 'remove':
                require(r['target'] == 'saved-card-toggle', 'removal target')
            else:
                require((r['x'], r['y']) == (0.05, 0.7), 'outside target')
            continue
        deadline = r['deadlineNs']
        require(type(deadline) is int, 'missing deadline')
        if step == 'fallback':
            require(r['foundSaved'] is False and deadline == a + 2 * FIVE and (b >= deadline), 'negative value wait incomplete or true')
            continue
        if step in ('openHold', 'closedHold'):
            key = 'open' if step == 'openHold' else 'closed'
            require(deadline == out[key]['deadlineNs'] and a < deadline <= b, 'incomplete unchanged-state window')
            if key == 'open':
                require(a == out[key]['endNs'], 'unmeasured open hold')
            else:
                require(a >= out['closedVisible']['endNs'], 'unproved pre-expiry state')
            continue
        if step == 'expired':
            require(a == out['closedHold']['endNs'] and a >= deadline == out['closed']['deadlineNs'] and (b < a + FIVE), 'expired lookup before deadline or stalled')
            require(r['result'] is None, 'late state accepted')
            continue
        expected = {'removedVisible': 'removed', 'closedVisible': 'closed', 'afterExpiry': 'expired'}.get(step, step)
        require(deadline == out[expected]['startNs'] + FIVE and a < b < deadline, 'wrong deadline or late evidence')
        if step in ('removed', 'open', 'closed'):
            require(r['result'] is {'removed': False, 'open': None, 'closed': True}[step], 'wrong, missing or ambiguous observation')
            if step != 'open':
                require(a == out['remove' if step == 'removed' else 'outside']['endNs'], 'deadline not anchored to action completion')
        elif step in ('beforeMenu', 'removedVisible', 'stillRemoved', 'closedVisible', 'afterExpiry'):
            saved = step not in ('removedVisible', 'stillRemoved')
            require(r['id'] == 'saved-card-options' and (r['label'], r['value']) == (('Saved Card Options', 'Saved') if saved else ('Card Options', 'Not saved')), 'wrong Options state')
            require(all((r[x] is True for x in ('enabled', 'hittable', 'foreground'))) and r['menuCount'] == r['alerts'] == 0 and (r['sheet'] is False), 'obstructed Options')
        elif step in ('menuReady', 'stillOpen'):
            require((r['remove'], r['value'], r['share']) == ('Remove from Saved Cards', 'Saved', 'Share Saved Card') and r['removeReady'] is True and (r['shareReady'] is True) and (r['sheet'] is False) and (r['h'] >= 44) and (r['w'] > 0), 'menu precondition')
        elif step.startswith('Empty after '):
            require(r['rows'] == 0 and r['marker'] == 'saved-cards-empty' and (r['label'] == 'Save a card to come back to it.'), 'missing loaded empty state')
        else:
            raise AssertionError(step)
    return out


def expected_argv(stage, simulator, workspace):
    selectors = [TESTS["phone"][0], "StillnessModeTests"] if stage == "phone" else TESTS["controls"]
    return [
        DEVELOPER + "/usr/bin/xcodebuild", "test", "-project", "DailyWhiskers.xcodeproj",
        "-clonedSourcePackagesDirPath", workspace + "/build/SourcePackages",
        "-onlyUsePackageVersionsFromResolvedFile", "-disableAutomaticPackageResolution",
        "CODE_SIGNING_ALLOWED=NO", "-scheme", "DailyWhiskersInteraction", "-configuration", "Debug",
        "SWIFT_ACTIVE_COMPILATION_CONDITIONS=$(inherited) CI_SMOKE_TESTING",
        *["-only-testing:DailyWhiskersUITests/" + item for item in selectors],
        "-destination", "platform=iOS Simulator,id=" + simulator + ",arch=arm64",
        "-derivedDataPath", "build/" + FRESH[stage], "-resultBundlePath", "build/" + stage + ".xcresult",
        "-parallel-testing-enabled", "NO",
    ]


def control_records(parts, start, end):
    saved = {}
    initial_clear = False
    for flow, method in [("removal", TESTS["controls"][1]), ("menu", TESTS["controls"][0])]:
        body = parts[method]
        raw = re.findall(r"^DWSC2 (.+)$", body, re.M)
        require(len(raw) == len(order[flow]) and len(set(raw)) == len(raw), flow + " record count")
        records = [unique(line) for line in raw]
        events = verify_clock(records, flow)
        require(start <= records[0]["epochUTC"] < records[-1]["loggedUTC"] <= end, "stale control")
        require("DW149RC " not in body and 'Tap "saved-card-share"' not in body and
                'Waiting 10.0s for "ActivityListView"' not in body, "unexpected Share or old trace")
        actions = re.findall(r"^\s*t =\s*[\d.]+s\s+(Tap .+|Press .+)$", body, re.M)
        setup = ['Tap "Settings" Button', 'outside', 'Tap "daily-card-options" Button',
                 'Tap "save-daily-card" Button', 'Tap "open-saved-cards" Button', 'Tap "saved-card-row" Button',
                 'swipe', 'Tap "saved-card-options" Button']
        normalized = []
        for action in actions:
            if action.endswith("[0.05, 0.70]") and action.startswith("Tap Target Application "):
                action = "outside"
            elif action.startswith("Press Target Application ") and "drag to" in action:
                action = "swipe"
            elif action in ('Tap "BackButton" Button', 'Tap Button (Element at index 0)'):
                action = "back"
            normalized.append(action)
        # The last original Stillness method saves a card. A shared simulator
        # runs setUp.clear() through the Settings confirmation before the first
        # control, while a fresh simulator dismisses Settings. Neither is Remove.
        clear = 'Tap "Clear Saved Cards" Button'
        if clear in normalized:
            require(flow == "removal" and normalized[1:3] == [clear, clear] and
                    normalized.count(clear) == 2, "unexpected clear during control")
            before, confirmation, after = body.split(clear)
            require('Tap "Settings" Button' in before and
                    'Waiting 5.0s for "Clear Saved Cards?" Alert to exist' in confirmation and
                    'Tap "daily-card-options" Button' in after, "unproved initial clear confirmation")
            setup[1:2] = [clear, clear]
            initial_clear = True
        tail = ['Tap "saved-card-toggle" Button', 'back', 'Tap "open-saved-cards" Button'] if flow == "removal" else ["outside"]
        require(normalized == setup + tail, "actual actions " + flow)
        require(body.count("Launch com.example.kenwidemon.dailywhiskers") == (3 if flow == "removal" else 2),
                "missing relaunch")
        require(body.count("Added attachment named 'Saved control " + flow + "'") == 1, "trace attachment")
        if flow == "removal":
            require(body.count("Added attachment named 'Empty after relaunch accessibility'") == 1 and
                    body.count("Added attachment named 'Empty after removal accessibility'") == 1,
                    "empty collection evidence")
        else:
            require(body.count("Added attachment named 'Untouched menu open accessibility'") == 1 and
                    body.count("Added attachment named 'Closed and still saved after deadline accessibility'") == 1,
                    "open and expired evidence")
        saved[flow] = records
    require(saved["removal"][-1]["loggedUTC"] < saved["menu"][0]["epochUTC"], "trace order")
    still = parts[TESTS["controls"][2]]
    lines = re.findall(r"^DW149RC (.+)$", still, re.M)
    require(len(lines) == 2 and "DWSC2 " not in still, "Stillness marker count")
    for value, line in enumerate(lines):
        m = re.fullmatch(r"still state=" + str(value) +
            r" opposite=false timely=true wrongDuration=([0-9.]+) seconds confirmed=([0-9.]+) seconds unchanged=([0-9.]+) seconds late=false elapsed=([0-9.]+) seconds", line)
        require(m, "missing, wrong, reordered or late switch result")
        wrong, right, held, late = map(float, m.groups())
        require(0 < wrong < right < 5 <= held < late and isfinite(late), "untouched switch chronology")
    return {"saved": saved, "still": lines, "initial_clear": initial_clear}


def check_output(stage, summary, tests, log, simulator, workspace):
    expected = TESTS[stage]
    execution = expected if stage == "phone" else [expected[1], expected[0], expected[2]]
    counts = {"totalTestCount": len(expected), "passedTests": len(expected),
              "failedTests": 0, "skippedTests": 0, "expectedFailures": 0}
    require(summary["result"] == "Passed" and summary["testFailures"] == [] and not summary.get("runtimeWarnings"),
            "XCTest failures or warnings")
    require(all(type(summary[k]) is int and summary[k] == v for k, v in counts.items()), stage + " counts")
    config, = summary["devicesAndConfigurations"]
    require(all(type(config[k]) is int and config[k] == v for k, v in counts.items() if k != "totalTestCount"),
            "per-device counts")
    target = {"architecture": "arm64", "deviceId": simulator, "deviceName": "iPhone 17 Pro",
              "modelName": "iPhone 17 Pro", "osVersion": "26.4.1",
              "osBuildNumber": "23E254a", "platform": "iOS Simulator"}
    require(config["device"] == target and tests["devices"] == [target], "toolchain runtime")
    require(0 < summary["startTime"] < summary["finishTime"] and isfinite(summary["finishTime"]), "result timing")

    def cases(nodes):
        for node in nodes:
            if node["nodeType"] == "Test Case":
                require(node["result"] == "Passed" and not node.get("children") and
                        node["durationInSeconds"] > 0 and isfinite(node["durationInSeconds"]),
                        "case failed, missing or repeated")
                yield node["nodeIdentifier"].removesuffix("()")
            yield from cases(node.get("children", []))

    require(list(cases(tests["testNodes"])) == execution, "method inventory and order")
    events = re.findall(r"^Test Case '-\[DailyWhiskersUITests\.(\w+) (\w+)\]' (\w+)", log, re.M)
    require([(a + "/" + b, verdict) for a, b, verdict in events] ==
            [(name, verdict) for name in execution for verdict in ("started", "passed")], "execution order")
    require(log.count("** TEST SUCCEEDED **") == 1 and "CI_SMOKE_TESTING" in log and
            "CODE_SIGNING_ALLOWED = NO" in log and "ci-smoke-offline" in log, "offline UI invocation")
    require(not any(key in log for key in ("Restarting after", "UI Testing Failure", "XCTWaiterResultInterrupted",
            "** TEST FAILED **", "XCTExpectFailure", ": error: -[", "unexpectedly exited", "XCTSkip")),
            "interrupted or masked test")
    argv, = [shlex.split(line) for line in log.splitlines() if re.match(r"^\s*/Applications/.*/usr/bin/xcodebuild test ", line)]
    require(argv == expected_argv(stage, simulator, workspace), "effective xcodebuild invocation")
    parts = {}
    for method, values in zip(expected, ["", "0101", "0", "0101"] if stage == "phone" else ["", "", "0"]):
        prefix = "Test Case '-[DailyWhiskersUITests." + method.replace("/", " ") + "]' "
        section = log.split(prefix + "started.")[1].split(prefix + "passed (")[0]
        body, teardown = section.split("Tear Down")
        require("DWSC2 " not in teardown and "DW149RC " not in teardown, "record after teardown")
        require(re.findall(r'Press "([01])" Switch for', section) == list(values), "single switch inputs " + method)
        parts[method] = body
    if stage == "phone":
        body = parts[execution[0]]
        window = body.split("Added attachment named '05 Saved Card Options accessibility'")[1]
        window = window.split('Tap "saved-card-options" Button')[0]
        require(len(re.findall(r"Tap Target Application .*\[0\.05, 0\.70\]", window)) == 1 and
                "saved-card-share" in window and "saved-card-toggle" in window and
                body.count('Tap "saved-card-share" Button') == 1 and body.count('Tap "saved-card-toggle" Button') == 2 and
                "04 Saved card system share accessibility" in body and "06 Explicit clear confirmation accessibility" in body and
                "06 Cancel clear retains original saved card after relaunch accessibility" in body and
                "07 Empty collection accessibility" in body and "DW149RC " not in log and "DWSC2 " not in log,
                "complete original flow")
        return {}
    require(log.count("DWSC2 ") == 22 and log.count("DW149RC ") == 2, "control trace inventory")
    return control_records(parts, summary["startTime"], summary["finishTime"])


def examine_exports(stage, root, simulator, proof, log):
    ax = root / "ax"
    manifest = load(ax / "manifest.json")
    require(sorted(group["testIdentifier"] for group in manifest) ==
            sorted(name + "()" for name in TESTS[stage]), "attachment cases")
    artifacts = []
    paths = set()
    labels = {}
    for group in manifest:
        for item in group["attachments"]:
            path = ax / item["exportedFileName"]
            require(path.is_file() and path.resolve().parent == ax.resolve() and path not in paths and
                    path.stat().st_size > 0 and item["isAssociatedWithFailure"] is False and
                    item["deviceId"] == simulator, "missing, mismatched or duplicate attachment")
            paths.add(path)
            label = item["suggestedHumanReadableName"].rsplit("_", 2)[0]
            labels.setdefault(label, []).append((path, group["testIdentifier"]))
            artifacts.append([group["testIdentifier"], label, digest(path)])
    require(len(artifacts) == (83 if stage == "phone" else 42), "attachment count")
    session, = list((root / "dx").rglob("Session-*.log"))
    trace = session.read_text(errors="replace")
    require(not any(phrase in trace for phrase in ["XCTWaiterResultInterrupted", "canceled by waiter interruption",
            "UI Testing Failure", "Failed to resolve remote element", "snapshot timed out"]), "native interruption")
    starts = [m for m in re.finditer(r"^.*?started activity [^\n]*$", trace, re.M)]
    def lookup(s):
        return [m for m in starts if s in m[0]]
    def window(m):
        return trace[m.start():next(t.start() for t in starts if t.start() > m.start())]
    queries = [m for m in lookup("Find the Button (Elements matching predicate")
               if all(key in m[0] for key in ('"saved-card-options"', '"saved-card-share"', '"saved-card-toggle"'))]
    require(len(queries) == (1 if stage == "phone" else 4), "native query count")
    for i, query in enumerate(queries):
        block = window(query)
        require("XCTWaiterResultTimedOut" not in block, "native lookup timeout")
        if stage == "controls" and i == 1:
            require("Multiple matching elements found" in block and "10006" in block and
                    "Fetching snapshot for AX element pid:" not in block and
                    all("identifier: '" + name + "'" in block for name in
                        ["saved-card-options", "saved-card-share", "saved-card-toggle"]), "unproved open menu")
        else:
            require(block.count("Fetching snapshot for AX element pid:") == 1 and
                    block.count("Got snapshot response") == 1 and
                    block.count("cleaning up fetching snapshot from testmanagerd.") == 1 and
                    "Multiple matching elements found" not in block, "missing unique Options response")
    if stage == "controls":
        for flow, test in [("removal", TESTS[stage][1]), ("menu", TESTS[stage][0])]:
            (path, case), = labels["Saved control " + flow]
            require(case == test + "()" and exact(load(path)) == exact(proof["saved"][flow]),
                    "JSON trace disagrees with stdout")
        for label in ("Empty after removal", "Empty after relaunch"):
            (path, case), = labels[label + " accessibility"]
            body = path.read_text()
            require(case == TESTS[stage][1] + "()" and "identifier: 'saved-cards-empty'" in body and
                    "identifier: 'saved-card-row'" not in body and "Save a card to come back to it." in body,
                    "loaded empty collection")
        for label in ("Removed detail before fallback", "Removed card never becomes Saved", "Closed and still saved after deadline"):
            (path, case), = labels[label + " accessibility"]
            body = path.read_text()
            option, = [x for x in body.splitlines() if "identifier: 'saved-card-options'" in x]
            wanted = "value: Not saved" if label.startswith("Removed") else "value: Saved"
            require(wanted in option and "Disabled" not in option and not any(
                    "identifier: '" + k + "'" in body for k in ("ActivityListView", "saved-card-share", "saved-card-toggle")),
                    "obstructed or incorrect closed Options")
        (path, case), = labels["Untouched menu open accessibility"]
        require(all(s in path.read_text() for s in ("identifier: 'saved-card-toggle'", "identifier: 'saved-card-share'",
                "Remove from Saved Cards", "Share Saved Card")), "missing open actions")
        remove, = lookup(': Tap "saved-card-toggle" Button')
        gesture = trace[remove.start():queries[0].start()]
        touches = re.findall(r"Touch (down|up) at ([0-9., ]+), offset=([0-9.]+)s", gesture)
        require(len(touches) == 2 and touches[0][1] == touches[1][1] and
                [(a, float(t)) for a, _, t in touches] == [("down", 0), ("up", .05)], "one physical removal touch")
        x, y = map(float, touches[0][1].split(","))
        box = proof["saved"]["removal"][2]
        require(box["x"] < x < box["x"] + box["w"] and box["y"] < y < box["y"] + box["h"], "Remove bounds")
        require(trace.count("Returning result XCTWaiterResultTimedOut for synchronous waiter") == 1 and
                'value == "Saved"' in trace[queries[0].end():queries[1].start()], "missing actual negative wait")
        clears = lookup(': Tap "Clear Saved Cards" Button')
        require(len(clears) == (2 if proof["initial_clear"] else 0), "unexpected setup action")
        if clears:
            first_save = lookup(': Tap "daily-card-options" Button')[0]
            require(clears[0].start() < clears[1].start() < first_save.start() < remove.start(),
                    "clear after setup")
            require("Alert, label: 'Clear Saved Cards?'" in trace[clears[0].end():clears[1].start()],
                    "missing actual setup alert")
            for action, boundary in zip(clears, [clears[1], first_save]):
                section = trace[action.start():boundary.start()]
                require(section.count("Touch down at ") == section.count("Touch up at ") == 1,
                        "unproved setup clear touch")
        require(trace.count("Touch down at ") == trace.count("Touch up at ") ==
                (24 if clears else 23), "single control gestures")
        for key in ("DWSC2 ", "DW149RC "):
            original = [line for line in log.splitlines() if line.startswith(key)]
            require(all(trace.count(line + "\n") == 2 for line in original), "native method log and console copy")
    return dict(session_sha256=digest(session), attachments=sorted(artifacts))


def fresh(stage):
    for name in (FRESH[stage], stage + ".xcresult", stage + "-status.json", stage + "-summary.json",
                 stage + "-tests.json", stage + ".log", stage + "-source.json", stage + "-ui.sh",
                 stage + "-proof.json"):
        require(not os.path.lexists(BUILD / name), "stale " + name)


def run(stage):
    fresh(stage)
    if stage == "controls":
        require((BUILD / "phone-proof.json").is_file(), "missing initial evidence")
        subprocess.run(["git", "apply", "-"], input=patch_bytes(), check=True)
    require([digest(f) for f in NAMES] == SOURCE[stage], stage + " sources")
    script = BUILD / (stage + "-ui.sh")
    with script.open("x") as stream:
        stream.write(command(stage))
    require(digest(script) == COMMANDS[stage], "pinned command " + stage)
    record(stage + "-source.json", dict(methods=TESTS[stage], source=SOURCE[stage], command=digest(script)))
    bundle = BUILD / (stage + ".xcresult")
    before = time.time()
    print("Starting isolated " + stage + " command once.", flush=True)
    result = subprocess.run(["python3", "ci/run-stage.py", stage, "bash", str(script), "ui"])
    finished = time.time()
    reports = {}
    if bundle.is_dir():
        for report in ("summary", "tests"):
            output = subprocess.check_output(["xcrun", "xcresulttool", "get", "test-results", report, "--path", str(bundle)])
            reports[report] = unique(output)
            record(stage + "-" + report + ".json", reports[report])
    require(result.returncode == 0, stage + " exit status " + str(result.returncode))
    require((BUILD / FRESH[stage] / "Build/Products").is_dir(), "missing independent products")
    status = success(stage)
    require(before <= status["started"] <= reports["summary"]["startTime"] <
            reports["summary"]["finishTime"] <= min(finished, status["started"] + status["duration_seconds"] + .005),
            "stale or overlapping result " + stage)
    require([digest(f) for f in NAMES] == SOURCE[stage] and digest(script) == COMMANDS[stage], "source drift")
    simulator = os.environ["SIMULATOR_ID"]
    log = (BUILD / (stage + ".log")).read_text()
    proof = check_output(stage, reports["summary"], reports["tests"], log, simulator, os.environ["GITHUB_WORKSPACE"])
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        for kind, dest in (("attachments", "ax"), ("diagnostics", "dx")):
            subprocess.run(["xcrun", "xcresulttool", "export", kind, "--path", str(bundle),
                            "--output-path", str(folder / dest)], stdout=subprocess.DEVNULL, check=True)
        proof["raw"] = examine_exports(stage, folder, simulator, proof, log)
    record(stage + "-proof.json", proof)


def compare(identity):
    require(exact(load(BUILD / "rc149-source.json")) == exact(identity), "preparation identity")
    require(not any(os.path.lexists(BUILD / p) for p in
            ("rc149-launch.json", "rc149-inputs.json", "rc149-result.json")), "already launched")
    inputs = prepared()
    for stage in TYPES:
        fresh(stage)
        require(hashlib.sha256(command(stage).encode()).hexdigest() == COMMANDS[stage], "unreviewed launcher")
    record("rc149-inputs.json", inputs)
    marker = dict(head=identity["head"], tree=identity["tree"], run=identity["run"], attempt=1,
                  control_tree=CONTROL_TREE, proposal_tree=PROPOSAL_TREE, ref=REF, simulator=inputs["simulator"])
    record("rc149-launch.json", marker)
    print("DW149V2_LAUNCH " + exact(marker), flush=True)
    run("phone")
    run("controls")
    require(prepared() == inputs and exact(load(BUILD / "rc149-launch.json")) == exact(marker), "input drift")
    record("rc149-result.json", dict(methods=TESTS, counts=[4, 3], launch=marker,
           proofs={stage: digest(BUILD / (stage + "-proof.json")) for stage in TYPES}))
    print("Seven methods passed. Independent timing and attachment review required.")


if __name__ == "__main__":
    identity = guard()
    if sys.argv[1:] == ["guard"]:
        require(not git("status", "--porcelain") and not os.path.lexists(BUILD), "initial checkout")
        BUILD.mkdir()
        record("rc149-source.json", identity)
    elif sys.argv[1:] == ["compare"]:
        compare(identity)
    else:
        raise SystemExit("Expected guard or compare")
