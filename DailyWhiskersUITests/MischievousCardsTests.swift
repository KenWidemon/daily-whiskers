import XCTest
import UIKit

final class MischievousCardsTests: XCTestCase {
    private var app: XCUIApplication!
    private var restoreReduceMotion = false
    private let shadowQuote = "Today we conquer our enemies. After a nap."
    override func setUpWithError() throws {
        continueAfterFailure = false
        XCUIDevice.shared.orientation = .portrait
        app = XCUIApplication()
        app.launchEnvironment["DW_MISCHIEF_TEST_ID"] = UUID().uuidString
        app.launchEnvironment["DW_SWITCH_TRACE"] = name
        app.launchEnvironment["DW_STILLNESS_TEST_ID"] = UUID().uuidString
        app.launchArguments = ["--ci-smoke", "--ci-smoke-mischief-fixture", "-UIPreferredContentSizeCategoryName", "UICTContentSizeCategoryL"]
        app.launch()
        XCTAssertTrue(app.staticTexts["ci-smoke-offline"].waitForExistence(timeout: 15))
    }
    override func tearDownWithError() throws {
        defer {
            app.terminate()
            XCUIDevice.shared.orientation = .portrait
        }
        capture("Final state")
        if restoreReduceMotion { restoreSystemMotion() }
    }
    private func element(_ id: String) -> XCUIElement { app.descendants(matching: .any)[id].firstMatch }
    private func capture(_ title: String) {
        let shot = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        shot.name = title; shot.lifetime = .keepAlways; add(shot)
        let tree = XCTAttachment(string: app.debugDescription)
        tree.name = title + " accessibility"; tree.lifetime = .keepAlways; add(tree)
    }
    private func openSetting(_ label: String = "Mischievous Cards") {
        app.buttons["Settings"].tap()
        app.buttons[label].tap()
    }
    private func setToggle(_ id: String, _ on: Bool) {
        let toggle = app.switches[id]
        XCTAssertTrue(toggle.waitForExistence(timeout: 10))
        XCTAssertEqual(XCTWaiter.wait(for: [XCTNSPredicateExpectation(predicate: NSPredicate(format: "enabled == true"), object: toggle)], timeout: 10), .completed)
        guard let initial = toggle.value as? String, initial == "0" || initial == "1" else {
            XCTFail("Unexpected switch value for \(id)")
            return
        }
        let expected = on ? "1" : "0"
        if initial != expected {
            let control = toggle.switches.firstMatch
            XCTAssertTrue(control.waitForExistence(timeout: 5))
            XCTAssertTrue(control.isHittable)
            control.press(forDuration: 0.15)
        }
        XCTAssertTrue(observeSwitch(id, expected: expected, timeout: 10),
                      "Both the switch row and native control must report \(expected) within the original 10-second window")
    }

    // Re-resolve the two AX queries on each sample rather than relying on the
    // predicate wait's evaluation of a previously resolved XCUIElement.
    // Never retry the press or accept a late successful read.
    private func observeSwitch(_ id: String, expected: String, timeout: TimeInterval) -> Bool {
        let start = ProcessInfo.processInfo.systemUptime
        let deadline = start + timeout
        var samples = [String]()
        defer {
            let evidence = XCTAttachment(string: samples.joined(separator: "\n"))
            evidence.name = "Switch observation \(id) expected \(expected)"
            evidence.lifetime = .keepAlways
            add(evidence)
        }
        while ProcessInfo.processInfo.systemUptime < deadline {
            let row = app.switches[id]
            let rowValue = row.value as? String
            guard ProcessInfo.processInfo.systemUptime < deadline else {
                samples.append("Row sample exceeded deadline: \(rowValue ?? "nil")")
                return false
            }
            // Avoid unnecessary AX calls when the row has not reached the target.
            if rowValue == expected {
                let nativeValue = app.switches[id].switches.firstMatch.value as? String
                let elapsed = ProcessInfo.processInfo.systemUptime - start
                samples.append("t=\(elapsed) row=\(rowValue ?? "nil") native=\(nativeValue ?? "nil")")
                if elapsed <= timeout && nativeValue == expected { return true }
            } else {
                samples.append("t=\(ProcessInfo.processInfo.systemUptime - start) row=\(rowValue ?? "nil")")
            }
            let remaining = deadline - ProcessInfo.processInfo.systemUptime
            if remaining > 0 { Thread.sleep(forTimeInterval: min(0.15, remaining)) }
        }
        return false
    }

    // Local experiment: prove the oracle rejects a genuinely unchanged switch
    // in both directions; then prove a single real press changes it.
    func testSwitchObservationRejectsUnchangedState() {
        for (label, id) in [("Mischievous Cards", "mischief-toggle"), ("Stillness Mode", "stillness-toggle")] {
            openSetting(label)
            XCTAssertTrue(app.switches[id].waitForExistence(timeout: 10))
            XCTAssertTrue(observeSwitch(id, expected: "0", timeout: 10))
            XCTAssertFalse(observeSwitch(id, expected: "1", timeout: 10))
            setToggle(id, true)
            XCTAssertFalse(observeSwitch(id, expected: "0", timeout: 10))
            setToggle(id, false)
            app.buttons["Done"].tap()
        }
    }
    private func openBonus() {
        app.buttons["card-menu"].tap(); app.buttons["Open Bonus Card"].tap()
        XCTAssertTrue(element("bonus-card-quote").waitForExistence(timeout: 15))
    }
    private func today() {
        app.buttons["card-menu"].tap(); app.buttons["Return to Today"].tap()
        XCTAssertTrue(element("daily-card-quote").waitForExistence(timeout: 10))
    }
    private func reachQuote() {
        let quote = element("bonus-card-quote")
        let scroll = app.scrollViews["bonus-card-content"]
        XCTAssertTrue(scroll.waitForExistence(timeout: 5))
        for _ in 0..<8 {
            if quote.isHittable { return }
            scroll.swipeUp()
        }
        XCTAssertTrue(quote.isHittable, "The quote must be reachable in the shared scrolling presentation")
    }
    private func reachQuoteEnd() {
        let quote = element("bonus-card-quote")
        let scroll = app.scrollViews["bonus-card-content"]
        let top = max(scroll.frame.minY, app.navigationBars.firstMatch.frame.maxY + 8)
        let bottom = min(scroll.frame.maxY, app.staticTexts["ci-shadow-inactive"].frame.minY - 4)
        XCTAssertGreaterThanOrEqual(quote.frame.minY, top)
        XCTAssertLessThan(quote.frame.minY, bottom - 40, "Capture the beginning before scrolling to the end")
        for _ in 0..<8 {
            if quote.frame.maxY <= bottom { break }
            scroll.swipeUp()
        }
        XCTContext.runActivity(named: "Quote end: 4-point footer clearance") { activity in
            let quoteEnd = quote.frame.maxY
            let footerTop = app.staticTexts["ci-shadow-inactive"].frame.minY
            let evidence = XCTAttachment(string: "quoteEnd=\(quoteEnd); readableTop=\(top); bottomLimit=\(bottom); footerTop=\(footerTop); clearance=4")
            evidence.name = "Quote end measured bounds"
            evidence.lifetime = .keepAlways
            activity.add(evidence)
            XCTAssertTrue(quote.isHittable)
            XCTAssertGreaterThan(quoteEnd, top + 40)
            XCTAssertLessThanOrEqual(quoteEnd, bottom, "The end of the quote must be reachable above the fixture footer")
        }
    }

    private func reveal() {
        openSetting(); setToggle("mischief-toggle", true); app.buttons["Done"].tap(); openBonus()
        XCTAssertEqual(element("bonus-card-quote").label, shadowQuote)
    }

    func testDefaultOffOrdinaryBonusDoesNotUpgradeAfterOptIn() {
        openSetting()
        XCTAssertTrue(app.switches["mischief-toggle"].waitForExistence(timeout: 10))
        XCTAssertEqual(app.switches["mischief-toggle"].value as? String, "0")
        capture("Default Off and help copy")
        app.buttons["Done"].tap()
        openBonus()
        let original = element("bonus-card-quote").label
        XCTAssertNotEqual(original, shadowQuote)
        openSetting(); setToggle("mischief-toggle", true); app.buttons["Done"].tap()
        today(); openBonus()
        XCTAssertEqual(element("bonus-card-quote").label, original)
        app.terminate(); app.launch(); openBonus()
        XCTAssertEqual(element("bonus-card-quote").label, original)
    }

    func testShadowRevealOptOutRelaunchSavingSharingAndToday() {
        let daily = element("daily-card-quote")
        XCTAssertTrue(daily.waitForExistence(timeout: 10))
        let original = daily.label
        reveal()
        XCTAssertTrue(app.windows.firstMatch.frame.contains(element("bonus-card-quote").frame))
        capture("Shadow Lord portrait")
        app.toggleDailyCardSave()
        openSetting(); setToggle("mischief-toggle", false); app.buttons["Done"].tap()
        XCTAssertEqual(element("bonus-card-quote").label, shadowQuote)
        today(); XCTAssertEqual(daily.label, original)
        openBonus(); XCTAssertEqual(element("bonus-card-quote").label, shadowQuote)
        app.terminate(); app.launch(); openBonus()
        XCTAssertEqual(element("bonus-card-quote").label, shadowQuote)
        XCTAssertEqual(app.buttons["daily-card-options"].value as? String, "Saved")
        app.buttons["open-saved-cards"].tap()
        let row = app.buttons.matching(identifier: "saved-card-row").matching(NSPredicate(format: "label == %@", shadowQuote)).firstMatch
        XCTAssertTrue(row.waitForExistence(timeout: 10)); row.tap()
        XCTAssertTrue(element("saved-card-quote").waitForExistence(timeout: 10))
        capture("Retained Shadow Lord after opt-out")
        app.terminate(); app.launch(); openBonus()
        app.openCardOptions(); app.buttons["Share Bonus Card"].tap()
        XCTAssertTrue(app.otherElements["ActivityListView"].waitForExistence(timeout: 15))
        capture("Ordinary share sheet after opt-out")
    }

    private func tapSystemSwitch(_ row: XCUIElement) {
        let control = row.switches.firstMatch
        if control.exists { control.tap() } else { row.tap() }
    }

    private func locateSystemMotionSwitch() -> XCUIElement {
        let settings = XCUIApplication(bundleIdentifier: "com.apple.Preferences")
        settings.activate()
        let toggle = settings.switches["Reduce Motion"]
        if toggle.waitForExistence(timeout: 2) { return toggle }

        if settings.navigationBars["Settings"].exists {
            let accessibility = settings.buttons["com.apple.settings.accessibility"]
            for _ in 0..<8 where !accessibility.isHittable { settings.swipeUp() }
            XCTAssertTrue(accessibility.isHittable, "Accessibility must be reachable from Settings")
            accessibility.tap()
        }
        XCTAssertTrue(settings.navigationBars["Accessibility"].waitForExistence(timeout: 5),
                      "Expected the Accessibility page before opening Motion")
        let motion = settings.descendants(matching: .any).matching(NSPredicate(format: "label == %@", "Motion")).firstMatch
        XCTAssertTrue(motion.waitForExistence(timeout: 5))
        motion.tap()
        XCTAssertTrue(toggle.waitForExistence(timeout: 5))
        return toggle
    }

    private func restoreSystemMotion(expectingOn: Bool = false) {
        let toggle = locateSystemMotionSwitch()
        if expectingOn { XCTAssertEqual(toggle.value as? String, "1") }
        if toggle.value as? String == "1" { tapSystemSwitch(toggle) }
        XCTAssertEqual(XCTWaiter.wait(for: [XCTNSPredicateExpectation(predicate:
            NSPredicate(format: "value == %@", "0"), object: toggle)], timeout: 5), .completed)
        app.activate()
        XCTAssertEqual(XCTWaiter.wait(for: [XCTNSPredicateExpectation(predicate:
            NSPredicate(format: "label == %@", "System Reduce Motion: Off"),
            object: app.staticTexts["ci-stillness-system"])], timeout: 10), .completed)
        restoreReduceMotion = false
    }

    private func settle(_ seconds: Double = 2) {
        let done = expectation(description: "Wait for native transitions")
        DispatchQueue.main.asyncAfter(deadline: .now() + seconds) { done.fulfill() }
        wait(for: [done], timeout: seconds + 3)
    }
    private func cardPixels() -> Data {
        let image = XCUIScreen.main.screenshot().image.cgImage!
        let cropped = image.cropping(to: CGRect(x: 0, y: 240, width: image.width, height: image.height - 540))!
        return UIImage(cgImage: cropped).pngData()!
    }
    private func assertMotion(_ animated: Bool, _ title: String) {
        settle()
        let first = cardPixels()
        capture(title + " A")
        settle(3)
        let second = cardPixels()
        capture(title + " B")
        if animated { XCTAssertFalse(first == second, "Native card exterior should animate: " + title) }
        else { XCTAssertTrue(first == second, "Native card region should remain pixel-identical: " + title) }
    }

    func testNativeMotionStillnessAndActualSystemReduceMotion() {
        XCTAssertTrue(app.staticTexts["ci-stillness-system"].waitForExistence(timeout: 10))
        XCTAssertEqual(app.staticTexts["ci-stillness-system"].label, "System Reduce Motion: Off")
        reveal()
        assertMotion(true, "Active wisps")
        openSetting("Stillness Mode"); setToggle("stillness-toggle", true); app.buttons["Done"].tap()
        assertMotion(false, "Stillness fixed wisps")
        openSetting("Stillness Mode"); setToggle("stillness-toggle", false); app.buttons["Done"].tap()
        let toggle = locateSystemMotionSwitch()
        XCTAssertEqual(toggle.value as? String, "0")
        restoreReduceMotion = true
        tapSystemSwitch(toggle)
        XCTAssertEqual(XCTWaiter.wait(for: [XCTNSPredicateExpectation(predicate: NSPredicate(format: "value == %@", "1"), object: toggle)], timeout: 5), .completed)
        app.activate()
        XCTAssertEqual(XCTWaiter.wait(for: [XCTNSPredicateExpectation(predicate: NSPredicate(format: "label == %@", "System Reduce Motion: On"), object: app.staticTexts["ci-stillness-system"])], timeout: 10), .completed)
        assertMotion(false, "Actual system Reduce Motion fixed wisps")
        restoreSystemMotion(expectingOn: true)
        assertMotion(true, "Motion resumed after system setting")
    }

    func testStillnessLiveAndLargestTextPortraitLandscape() {
        reveal()
        openSetting("Stillness Mode"); setToggle("stillness-toggle", true); app.buttons["Done"].tap()
        capture("Shadow Lord Stillness On")
        openSetting("Stillness Mode"); setToggle("stillness-toggle", false); app.buttons["Done"].tap()
        capture("Shadow Lord motion resumed")
        let inactive = app.staticTexts["ci-shadow-inactive"]
        XCTAssertEqual(XCTWaiter.wait(for: [XCTNSPredicateExpectation(predicate: NSPredicate(format: "label MATCHES %@", "Inactive intervals: [0-9]+; updates: 0; active frames: [1-9][0-9]*"), object: inactive)], timeout: 10), .completed)
        let priorIntervals = Int(inactive.label.components(separatedBy: ";")[0].components(separatedBy: ": ")[1])!
        XCUIDevice.shared.press(.home); settle(3); app.activate()
        XCTAssertTrue(element("bonus-card-quote").waitForExistence(timeout: 10))
        let stopped = XCTNSPredicateExpectation(predicate: NSPredicate { _, _ in
            let parts = inactive.label.components(separatedBy: "; ")
            guard parts.count == 3, let count = Int(parts[0].components(separatedBy: ": ").last ?? "") else { return false }
            return count > priorIntervals && parts[1] == "updates: 0"
        }, object: nil)
        XCTAssertEqual(XCTWaiter.wait(for: [stopped], timeout: 10), .completed)
        capture("Inactive timeline update evidence")
        XCUIDevice.shared.orientation = .landscapeLeft
        settle()
        reachQuote()
        XCTAssertTrue(app.buttons["Settings"].isHittable)
        capture("Shadow Lord landscape")
        app.terminate()
        app.launchArguments += ["-UIPreferredContentSizeCategoryName", "UICTContentSizeCategoryAccessibilityXXXL"]
        app.launch(); openBonus(); reachQuote()
        capture("Shadow Lord largest text landscape")
        reachQuoteEnd()
        capture("Shadow Lord largest text landscape quote end")
        openSetting()
        XCTAssertTrue(app.switches["mischief-toggle"].waitForExistence(timeout: 10))
        XCTAssertTrue(app.switches["mischief-toggle"].isHittable)
        capture("Mischievous Cards largest text landscape")
        XCUIDevice.shared.orientation = .portrait
        XCTAssertTrue(app.switches["mischief-toggle"].isHittable)
        capture("Mischievous Cards largest text portrait")
    }
}
