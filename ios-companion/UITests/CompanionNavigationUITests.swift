import XCTest

final class CompanionNavigationUITests: XCTestCase {
    @MainActor
    func testStudioRoutesReachTheNativeFileAndPairingActions() {
        let app = XCUIApplication()
        app.launch()
        dismissWelcome(in: app)

        let studioImport = app.buttons["studio-open-recording"]
        XCTAssertTrue(studioImport.waitForExistence(timeout: 10))
        capture("studio-home", app: app)

        let verifyRoute = app.buttons["studio-verify-route"]
        if !verifyRoute.isHittable { app.swipeUp() }
        XCTAssertTrue(verifyRoute.isHittable)
        verifyRoute.tap()
        XCTAssertTrue(app.buttons["choose-verification-file"].waitForExistence(timeout: 5))
        capture("verify", app: app)

        let studioTab = app.buttons["Studio"].firstMatch
        XCTAssertTrue(studioTab.isHittable)
        studioTab.tap()
        let connectionRoute = app.buttons["studio-connect-route"]
        if !connectionRoute.isHittable { app.swipeUp() }
        XCTAssertTrue(connectionRoute.isHittable)
        connectionRoute.tap()
        XCTAssertTrue(app.buttons["find-nearby-mac"].waitForExistence(timeout: 5))
        capture("connection", app: app)
    }

    @MainActor
    func testLargeDynamicTypeKeepsTheImportActionReachable() {
        let app = XCUIApplication()
        app.launchArguments += ["-UIPreferredContentSizeCategoryName", "UICTContentSizeCategoryAccessibilityM"]
        app.launch()
        dismissWelcome(in: app)

        let heading = app.staticTexts["Edit a recording"]
        XCTAssertTrue(heading.waitForExistence(timeout: 10))
        let importAction = app.buttons["studio-open-recording"]
        if !importAction.isHittable { app.swipeUp() }
        XCTAssertTrue(importAction.isHittable)
        capture("studio-large-type", app: app)
    }

    @MainActor
    private func dismissWelcome(in app: XCUIApplication) {
        let close = app.navigationBars["Welcome"].buttons["Close"]
        if close.waitForExistence(timeout: 3) { close.tap() }
    }

    @MainActor
    private func capture(_ name: String, app: XCUIApplication) {
        let attachment = XCTAttachment(screenshot: app.screenshot())
        attachment.name = name
        attachment.lifetime = .keepAlways
        add(attachment)
    }
}
