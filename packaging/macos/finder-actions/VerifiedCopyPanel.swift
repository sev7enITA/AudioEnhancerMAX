import AppKit

/// Shared read-only report for macOS file surfaces.
@MainActor
final class VerifiedCopyPanel: NSStackView, NSTextFieldDelegate {
    private let integrity = NSTextField(labelWithString: "")
    private let signature = NSTextField(labelWithString: "")
    private let trust = NSTextField(labelWithString: "")
    private let custody = NSTextField(labelWithString: "")
    private let fingerprint = NSTextField(labelWithString: "")
    private let detail = NSTextField(wrappingLabelWithString: "")
    private let expected = NSTextField()
    private lazy var compare = NSButton(title: "Compare Key", target: self, action: #selector(compareKey))
    private var assessment = VerifiedCopy.Assessment()

    init() {
        super.init(frame: .zero)
        orientation = .vertical
        alignment = .leading
        spacing = 8
        edgeInsets = NSEdgeInsets(top: 18, left: 18, bottom: 18, right: 18)
        let title = NSTextField(labelWithString: "Verify Audio Copy")
        title.font = .systemFont(ofSize: 17, weight: .semibold)
        let scope = NSTextField(labelWithString: "Offline · Read-only")
        scope.textColor = .secondaryLabelColor
        fingerprint.font = .monospacedSystemFont(ofSize: 11, weight: .regular)
        fingerprint.isSelectable = true
        expected.placeholderString = "Expected signing key SHA-256"
        expected.setAccessibilityLabel("Expected signing key SHA-256")
        expected.toolTip = "Obtain this fingerprint independently of the copy you received."
        expected.delegate = self
        expected.target = self
        expected.action = #selector(compareKey)
        expected.widthAnchor.constraint(greaterThanOrEqualToConstant: 300).isActive = true
        let keyControls = NSStackView(views: [expected, compare])
        keyControls.spacing = 8
        detail.preferredMaxLayoutWidth = 475
        let note = NSTextField(wrappingLabelWithString: "A matching key confirms the supplied fingerprint. Identity and trusted time require separate evidence.")
        note.preferredMaxLayoutWidth = 475
        note.textColor = .secondaryLabelColor
        for item in [title, scope, integrity, signature, trust, custody, fingerprint, keyControls, detail, note] as [NSView] {
            addArrangedSubview(item)
        }
        show(VerifiedCopy.Assessment(detail: "Reading the copy and receipt…"))
    }

    required init?(coder: NSCoder) { nil }

    func show(_ assessment: VerifiedCopy.Assessment) {
        self.assessment = assessment
        expected.stringValue = ""
        expected.isEnabled = assessment.signature == .valid
        compare.isEnabled = expected.isEnabled
        switch assessment.integrity {
        case .matches: integrity.stringValue = "Audio integrity  ·  SHA-256 matches"
        case .mismatch: integrity.stringValue = "Audio integrity  ·  Mismatch"
        case .unavailable: integrity.stringValue = "Audio integrity  ·  Audio unavailable"
        case .unchecked: integrity.stringValue = "Audio integrity  ·  Not checked"
        }
        switch assessment.signature {
        case .valid: signature.stringValue = "Receipt signature  ·  Ed25519 valid"
        case .invalid: signature.stringValue = "Receipt signature  ·  Invalid"
        case .unchecked: signature.stringValue = "Receipt signature  ·  Unavailable"
        }
        if let receipt = assessment.receipt {
            custody.stringValue = "Custody chain  ·  \(receipt.events.count) linked events · local clock"
        } else {
            custody.stringValue = assessment.signature == .valid
                ? "Custody chain  ·  Invalid"
                : "Custody chain  ·  Not checked"
        }
        fingerprint.stringValue = assessment.signerSHA256.map { "Key  \($0)" } ?? ""
        fingerprint.isHidden = fingerprint.stringValue.isEmpty
        showTrust(nil)
    }

    func controlTextDidChange(_ notification: Notification) {
        showTrust(nil)
    }

    @objc private func compareKey() {
        guard let value = VerifiedCopy.normalizeFingerprint(expected.stringValue) else {
            showTrust(nil)
            detail.stringValue = "Enter a 64-digit SHA-256 fingerprint obtained separately."
            detail.isHidden = false
            return
        }
        showTrust(value)
    }

    private func showTrust(_ expected: String?) {
        switch assessment.trust(expected: expected) {
        case .unchecked: trust.stringValue = "Key trust  ·  Not checked"
        case .unconfirmed: trust.stringValue = "Key trust  ·  Unconfirmed"
        case .matches: trust.stringValue = "Key trust  ·  Expected key matches"
        case .mismatch: trust.stringValue = "Key trust  ·  Expected key mismatch"
        }
        detail.stringValue = assessment.detail ?? ""
        detail.isHidden = detail.stringValue.isEmpty
    }
}
