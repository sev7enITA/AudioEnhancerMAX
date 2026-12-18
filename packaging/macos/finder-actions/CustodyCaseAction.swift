import AppKit
import UniformTypeIdentifiers

@objc(CustodyCaseActionController)
final class CustodyCaseActionController: NSViewController {
    private final class Selection {
        let url: URL
        private let scoped: Bool

        init(_ url: URL) {
            self.url = url
            scoped = url.startAccessingSecurityScopedResource()
        }

        deinit {
            if scoped { url.stopAccessingSecurityScopedResource() }
        }
    }

    private let titleLabel = NSTextField(labelWithString: "Audio Custody Case")
    private let detail = NSTextField(wrappingLabelWithString: "Reading the Finder selection…")
    private let history = NSTextField(wrappingLabelWithString: "")
    private let expectedSigner = NSTextField()
    private let expectedCheckpoint = NSTextField()
    private let previousCheckpoint = NSTextField()
    private lazy var runButton = NSButton(title: "Create in Downloads", target: self, action: #selector(run))
    private lazy var copyButton = NSButton(title: "Copy Checkpoint SHA-256", target: self, action: #selector(copyCheckpoint))
    private var request: NSExtensionContext?
    private var task: Task<Void, Never>?
    private var selection = [Selection]()
    private var latestCheckpoint: String?
    private var closed = false

    override func loadView() {
        titleLabel.font = .systemFont(ofSize: 17, weight: .semibold)
        detail.preferredMaxLayoutWidth = 500
        history.preferredMaxLayoutWidth = 500
        history.isSelectable = true
        history.font = .monospacedSystemFont(ofSize: 11, weight: .regular)
        expectedSigner.placeholderString = "Expected case signing key SHA-256 (optional)"
        expectedSigner.setAccessibilityLabel("Expected case signing key SHA-256")
        expectedCheckpoint.placeholderString = "Expected latest checkpoint SHA-256 (optional)"
        expectedCheckpoint.setAccessibilityLabel("Expected latest checkpoint SHA-256")
        previousCheckpoint.placeholderString = "Previous checkpoint SHA-256 (compare changes)"
        previousCheckpoint.setAccessibilityLabel("Previous checkpoint SHA-256")
        for field in [expectedSigner, expectedCheckpoint, previousCheckpoint] {
            field.isHidden = true
            field.widthAnchor.constraint(greaterThanOrEqualToConstant: 425).isActive = true
        }
        runButton.isEnabled = false
        copyButton.isHidden = true
        let done = NSButton(title: "Done", target: self, action: #selector(finish))
        let buttons = NSStackView(views: [runButton, copyButton, done])
        let content = NSStackView(views: [titleLabel, detail, history, expectedSigner, expectedCheckpoint, previousCheckpoint, buttons])
        content.orientation = .vertical
        content.alignment = .leading
        content.spacing = 12
        content.edgeInsets = NSEdgeInsets(top: 18, left: 18, bottom: 18, right: 18)
        view = content
        preferredContentSize = NSSize(width: 550, height: 360)
    }

    nonisolated override func beginRequest(with context: NSExtensionContext) {
        Task { @MainActor [weak self] in self?.start(context) }
    }

    private func start(_ context: NSExtensionContext) {
        request = context
        _ = view
        let providers = (context.inputItems as? [NSExtensionItem] ?? []).flatMap { $0.attachments ?? [] }
        guard !providers.isEmpty && providers.count <= CustodyCase.maximumBatch + 1 else {
            detail.stringValue = CustodyCase.Failure.selection.localizedDescription
            return
        }
        task = Task { [weak self] in
            var inputs = [Selection]()
            for provider in providers {
                guard !Task.isCancelled, let input = await Self.read(provider) else {
                    self?.detail.stringValue = "Finder must provide the original local folders for custody."
                    return
                }
                inputs.append(input)
            }
            guard let self, !self.closed else { return }
            self.select(inputs)
        }
    }

    private static func read(_ provider: NSItemProvider) async -> Selection? {
        await withCheckedContinuation { continuation in
            if provider.hasItemConformingToTypeIdentifier(UTType.fileURL.identifier) {
                provider.loadItem(forTypeIdentifier: UTType.fileURL.identifier, options: nil) { item, _ in
                    let url = (item as? URL) ?? (item as? Data).flatMap { URL(dataRepresentation: $0, relativeTo: nil) }
                    continuation.resume(returning: url.map(Selection.init))
                }
            } else if let type = provider.registeredTypeIdentifiers.first(where: { identifier in
                guard let type = UTType(identifier) else { return false }
                return type.conforms(to: .directory) || type.conforms(to: .package)
            }) {
                provider.loadInPlaceFileRepresentation(forTypeIdentifier: type) { url, inPlace, _ in
                    continuation.resume(returning: inPlace ? url.map(Selection.init) : nil)
                }
            } else {
                continuation.resume(returning: nil)
            }
        }
    }

    private func select(_ items: [Selection]) {
        let cases = items.filter { $0.url.pathExtension.lowercased() == CustodyCase.packageExtension }
        let sources = items.count - cases.count
        switch (cases.count, sources) {
        case (0, 1):
            detail.stringValue = "To use multiple copies, select them in Finder, Control-click the selection, and choose Quick Actions → Audio Custody Case."
            return
        case (0, 2...CustodyCase.maximumBatch):
            runButton.title = "Create in Downloads"
            detail.stringValue = "\(sources) F01 copies selected. Each copy will be verified and archived with its signed receipt. A local key signs the first checkpoint."
        case (1, 0):
            runButton.title = "Verify Case"
            expectedSigner.isHidden = false
            expectedCheckpoint.isHidden = false
            previousCheckpoint.isHidden = false
            detail.stringValue = "Verify the case offline. To review additions, enter the previous checkpoint and the independently supplied latest checkpoint and key fingerprints."
        case (1, 1...CustodyCase.maximumBatch):
            runButton.title = "Append and Sign"
            detail.stringValue = "Append \(sources) verified copies and sign the next checkpoint. Finder can append to a case saved in Downloads."
        default:
            detail.stringValue = CustodyCase.Failure.selection.localizedDescription
            return
        }
        selection = items
        runButton.isEnabled = true
    }

    @objc private func run() {
        guard !selection.isEmpty, !closed else { return }
        let signerInput = expectedSigner.stringValue.trimmingCharacters(in: .whitespacesAndNewlines)
        let checkpointInput = expectedCheckpoint.stringValue.trimmingCharacters(in: .whitespacesAndNewlines)
        let previousInput = previousCheckpoint.stringValue.trimmingCharacters(in: .whitespacesAndNewlines)
        let signerPin = VerifiedCopy.normalizeFingerprint(signerInput)
        let checkpointPin = VerifiedCopy.normalizeFingerprint(checkpointInput)
        let previousPin = VerifiedCopy.normalizeFingerprint(previousInput)
        guard (signerInput.isEmpty || signerPin != nil), (checkpointInput.isEmpty || checkpointPin != nil),
              (previousInput.isEmpty || previousPin != nil) else {
            detail.stringValue = "Enter a 64-digit SHA-256 fingerprint, or leave the field blank."
            return
        }
        guard previousPin == nil || (signerPin != nil && checkpointPin != nil) else {
            detail.stringValue = "To compare changes, enter all three fingerprints."
            return
        }

        runButton.isEnabled = false
        copyButton.isHidden = true
        latestCheckpoint = nil
        history.stringValue = ""
        detail.stringValue = "Verifying custody evidence locally…"
        let inputs = selection
        let version = Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "development"
        let build = Bundle.main.object(forInfoDictionaryKey: "CFBundleVersion") as? String ?? "development"
        let downloads = FileManager.default.urls(for: .downloadsDirectory, in: .userDomainMask).first?.resolvingSymlinksInPath()
        let worker = Task.detached {
            Result<(report: CustodyCase.Report, filename: String?, delta: CustodyCase.CheckpointDelta?), Error> {
                let sources = inputs.map(\.url).filter { $0.pathExtension.lowercased() != CustodyCase.packageExtension }
                let existing = inputs.map(\.url).first { $0.pathExtension.lowercased() == CustodyCase.packageExtension }
                let signer = { try CustodySigningKey.load(service: CustodyCase.keyService) }
                if let existing, sources.isEmpty {
                    if let previousPin, let signerPin, let checkpointPin {
                        let delta = try CustodyCase.compareCheckpoints(existing, expectedSigner: signerPin,
                                                                       expectedCheckpoint: checkpointPin, previousCheckpoint: previousPin)
                        return (delta.verification, nil, delta)
                    }
                    return (try CustodyCase.verify(existing, expectedSigner: signerPin, expectedCheckpoint: checkpointPin), nil, nil)
                }
                guard let downloads else { throw CocoaError(.fileNoSuchFile) }
                let output: CustodyCase.Output
                if let existing {
                    guard existing.deletingLastPathComponent().resolvingSymlinksInPath().path == downloads.path else {
                        throw CocoaError(.fileWriteNoPermission, userInfo: [
                            NSLocalizedDescriptionKey: "Select a case in Downloads to append from Finder.",
                        ])
                    }
                    output = try CustodyCase.append(sources, to: existing, version: version, build: build, signer: signer)
                } else {
                    output = try CustodyCase.create(from: sources, in: downloads, version: version, build: build, signer: signer)
                }
                return (output.report, output.directory.lastPathComponent, nil)
            }
        }
        task = Task { [weak self] in
            let result = await withTaskCancellationHandler(operation: { await worker.value }, onCancel: { worker.cancel() })
            guard let self, !self.closed else { return }
            self.runButton.isEnabled = self.runButton.title == "Verify Case"
            switch result {
            case .success(let (report, filename, delta)):
                let location = filename.map { "Saved in Downloads: \($0)\n\n" } ?? ""
                let checkpointLabel = report.checkpointsVerified == 1 ? "signed checkpoint" : "signed checkpoints"
                self.detail.stringValue = location + "\(report.sourcesVerified) F01 copies verified · \(report.custodyEventsVerified) custody events · \(report.checkpointsVerified) \(checkpointLabel)"
                if let delta {
                    let checkpoints = delta.addedCheckpointsSHA256.count
                    let admissions = delta.addedAdmissions.count
                    let checkpointLabel = checkpoints == 1 ? "checkpoint" : "checkpoints"
                    let admissionLabel = admissions == 1 ? "acquisition" : "acquisitions"
                    self.detail.stringValue += "\nSince the previous checkpoint: \(checkpoints) new \(checkpointLabel), \(admissions) new \(admissionLabel)."
                }
                self.history.stringValue = """
                Latest checkpoint  \(report.latestCheckpointSHA256)
                Case signing key   \(report.caseSignerSHA256)
                Expected checkpoint: \(report.checkpointPin) · Expected case key: \(report.caseSignerTrust)
                F01 signer trust: unconfirmed · Times from the local clock
                """
                self.latestCheckpoint = report.latestCheckpointSHA256
                self.copyButton.title = "Copy Checkpoint SHA-256"
                self.copyButton.isHidden = false
            case .failure(let error):
                self.detail.stringValue = error.localizedDescription
                self.runButton.isEnabled = true
            }
        }
    }

    @objc private func copyCheckpoint() {
        guard let latestCheckpoint else { return }
        let board = NSPasteboard.general
        board.prepareForNewContents(with: .currentHostOnly)
        if board.setString(latestCheckpoint, forType: .string) { copyButton.title = "Copied" }
    }

    @objc private func finish() {
        guard !closed else { return }
        closed = true
        task?.cancel()
        selection.removeAll()
        request?.cancelRequest(withError: CocoaError(.userCancelled))
        request = nil
    }
}
