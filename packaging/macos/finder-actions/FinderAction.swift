import AppKit
import UniformTypeIdentifiers

@objc(FinderActionController)
final class FinderActionController: NSViewController {
    private lazy var verificationPanel = VerifiedCopyPanel()
    private var action: String? { Bundle.main.object(forInfoDictionaryKey: "AEMAXFinderAction") as? String }
    private let titleLabel = NSTextField(labelWithString: "")
    private let detailLabel = NSTextField(wrappingLabelWithString: "")
    private lazy var copyButton = NSButton(title: "Copy", target: self, action: #selector(copyResult))
    private lazy var destinationButton = NSButton(title: "Create in Downloads", target: self,
                                                   action: #selector(createInDownloads))
    private var selectedSource: URL?
    private var retainedSourceScope: URL?
    private var request: NSExtensionContext?
    private var task: Task<Void, Never>?
    private var result: String?
    private var closed = false

    override func loadView() {
        if action == "verify-copy" {
            let done = NSButton(title: "Done", target: self, action: #selector(finish))
            let content = NSStackView(views: [verificationPanel, done])
            content.orientation = .vertical
            content.alignment = .centerX
            content.edgeInsets = NSEdgeInsets(top: 0, left: 0, bottom: 12, right: 0)
            view = content
            preferredContentSize = NSSize(width: 530, height: 340)
            return
        }
        titleLabel.font = .systemFont(ofSize: 17, weight: .semibold)
        detailLabel.isSelectable = true
        copyButton.isEnabled = false
        let done = NSButton(title: "Done", target: self, action: #selector(finish))
        done.keyEquivalent = "\r"
        destinationButton.isHidden = true
        let buttons = NSStackView(views: [destinationButton, copyButton, done])
        let content = NSStackView(views: [titleLabel, detailLabel, buttons])
        content.orientation = .vertical
        content.alignment = .leading
        content.spacing = 12
        content.edgeInsets = NSEdgeInsets(top: 18, left: 18, bottom: 18, right: 18)
        view = content
        preferredContentSize = NSSize(width: 460, height: 190)
        detailLabel.preferredMaxLayoutWidth = 424
    }

    nonisolated override func beginRequest(with context: NSExtensionContext) {
        // Finder can deliver the request on its XPC queue.
        Task { @MainActor [weak self] in self?.start(context) }
    }

    private func start(_ context: NSExtensionContext) {
        request = context
        _ = view
        if action == "verify-copy" {
            startVerification(context)
            return
        }
        let createsCopy = action == "verified-copy"
        let fingerprint = action == "fingerprint"
        titleLabel.stringValue = fingerprint ? "Audio SHA-256" : "Audio file details"
        detailLabel.stringValue = "Reading audio locally…"
        copyButton.title = fingerprint ? "Copy SHA-256" : "Copy JSON"
        if createsCopy {
            titleLabel.stringValue = "Create Verified Copy"
            copyButton.title = "Copy Signing Key Fingerprint"
            preferredContentSize = NSSize(width: 510, height: 233)
            detailLabel.preferredMaxLayoutWidth = 474
        }

        guard let items = context.inputItems as? [NSExtensionItem],
              items.count == 1, let providers = items[0].attachments,
              providers.count == 1 else {
            detailLabel.stringValue = "Select one local audio file in Finder."
            return
        }
        let provider = providers[0]
        if provider.hasItemConformingToTypeIdentifier(UTType.fileURL.identifier) {
            provider.loadItem(forTypeIdentifier: UTType.fileURL.identifier, options: nil) { [weak self] item, _ in
                let url = (item as? URL) ?? (item as? Data).flatMap { URL(dataRepresentation: $0, relativeTo: nil) }
                DispatchQueue.main.async {
                    if createsCopy { self?.prepareCopy(url) }
                    else { self?.read(url, fingerprint: fingerprint) }
                }
            }
        } else if createsCopy {
            let audioType = provider.registeredTypeIdentifiers.first { identifier in
                UTType(identifier)?.conforms(to: .audio) == true
            } ?? UTType.audio.identifier
            provider.loadInPlaceFileRepresentation(forTypeIdentifier: audioType) { [weak self] url, inPlace, _ in
                guard inPlace, let url else {
                    DispatchQueue.main.async {
                        self?.detailLabel.stringValue = "Finder must provide the original local file for a verified copy."
                    }
                    return
                }
                let scoped = url.startAccessingSecurityScopedResource()
                DispatchQueue.main.async {
                    guard let self, !self.closed else {
                        if scoped { url.stopAccessingSecurityScopedResource() }
                        return
                    }
                    if scoped { self.retainedSourceScope = url }
                    self.prepareCopy(url)
                }
            }
        } else {
            // Some hosts advertise the media type and return a scoped file URL.
            provider.loadInPlaceFileRepresentation(forTypeIdentifier: UTType.audio.identifier) { [weak self] url, _, _ in
                guard let url else {
                    DispatchQueue.main.async { self?.showUnavailable() }
                    return
                }
                // A provider can remove its temporary file when this callback returns.
                let scoped = url.startAccessingSecurityScopedResource()
                defer { if scoped { url.stopAccessingSecurityScopedResource() } }
                let output = Result { try Self.output(for: url, fingerprint: fingerprint) }
                DispatchQueue.main.async { self?.show(output) }
            }
        }
    }

    private func startVerification(_ context: NSExtensionContext) {
        let unavailable = VerifiedCopy.Assessment(detail: "Select one local verified copy package or F01 folder in Finder.")
        guard let items = context.inputItems as? [NSExtensionItem],
              items.count == 1, let providers = items[0].attachments,
              providers.count == 1 else {
            verificationPanel.show(unavailable)
            return
        }
        let provider = providers[0]
        if provider.hasItemConformingToTypeIdentifier(UTType.fileURL.identifier) {
            provider.loadItem(forTypeIdentifier: UTType.fileURL.identifier, options: nil) { [weak self] item, _ in
                let url = (item as? URL) ?? (item as? Data).flatMap { URL(dataRepresentation: $0, relativeTo: nil) }
                DispatchQueue.main.async { self?.verify(url, unavailable: unavailable) }
            }
        } else if let type = provider.registeredTypeIdentifiers.first(where: { identifier in
            guard let type = UTType(identifier) else { return false }
            return type.conforms(to: .directory) || type.conforms(to: .package)
        }) {
            provider.loadInPlaceFileRepresentation(forTypeIdentifier: type) { [weak self] url, inPlace, _ in
                let original = inPlace ? url : nil
                let scoped = original?.startAccessingSecurityScopedResource() == true
                DispatchQueue.main.async {
                    guard let self, !self.closed else {
                        if scoped { original?.stopAccessingSecurityScopedResource() }
                        return
                    }
                    if scoped { self.retainedSourceScope = original }
                    self.verify(original, unavailable: unavailable)
                }
            }
        } else {
            verificationPanel.show(unavailable)
        }
    }

    private func verify(_ url: URL?, unavailable: VerifiedCopy.Assessment) {
        guard !closed else { return }
        guard let url, url.isFileURL else { verificationPanel.show(unavailable); return }
        let read = Task.detached {
            let scoped = url.startAccessingSecurityScopedResource()
            defer { if scoped { url.stopAccessingSecurityScopedResource() } }
            return VerifiedCopy.assess(url)
        }
        task = Task { [weak self] in
            let assessment = await withTaskCancellationHandler(operation: { await read.value }, onCancel: { read.cancel() })
            guard let self, !self.closed else { return }
            self.verificationPanel.show(assessment)
        }
    }

    private func prepareCopy(_ url: URL?) {
        guard !closed else { return }
        guard let url, url.isFileURL else { showUnavailable(); return }
        selectedSource = url
        destinationButton.isHidden = false
        detailLabel.stringValue = "\(url.lastPathComponent)\n\nCreate the verified audio copy and signed receipt in Downloads. AudioEnhancerMAX opens the selected source read-only."
    }

    @objc private func createInDownloads() {
        guard let source = selectedSource, !closed else { return }
        guard let downloads = FileManager.default.urls(for: .downloadsDirectory, in: .userDomainMask).first else {
            detailLabel.stringValue = "macOS did not provide a Downloads folder."
            return
        }
        createCopy(from: source, in: downloads.resolvingSymlinksInPath())
    }

    private func createCopy(from source: URL, in destination: URL) {
        destinationButton.isEnabled = false
        detailLabel.stringValue = "Copying, verifying SHA-256 and signing the receipt locally…"
        let service = Bundle.main.bundleIdentifier ?? "com.fabriziodegni.audioenhancermax.finder.verified-copy"
        let version = Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "unknown"
        let build = Bundle.main.object(forInfoDictionaryKey: "CFBundleVersion") as? String ?? "unknown"
        let work = Task.detached {
            let sourceScope = source.startAccessingSecurityScopedResource()
            let destinationScope = destination.startAccessingSecurityScopedResource()
            defer {
                if sourceScope { source.stopAccessingSecurityScopedResource() }
                if destinationScope { destination.stopAccessingSecurityScopedResource() }
            }
            return Result {
                try VerifiedCopy.create(from: source, in: destination, version: version, build: build) {
                    try CustodySigningKey.load(service: service)
                }
            }
        }
        task = Task { [weak self] in
            let output = await withTaskCancellationHandler(operation: { await work.value }, onCancel: { work.cancel() })
            guard let self, !self.closed else { return }
            switch output {
            case .success(let copy):
                self.destinationButton.isHidden = true
                self.detailLabel.stringValue = "Saved in \(destination.lastPathComponent):\n\(copy.directory.lastPathComponent)\n\nSHA-256 \(copy.receipt.copy.sha256)\n\nReceipt signed. Share the signing key fingerprint separately so recipients can confirm the signer."
                self.result = copy.signerSHA256
                self.copyButton.isEnabled = true
            case .failure(let error):
                self.destinationButton.isEnabled = true
                self.detailLabel.stringValue = error.localizedDescription
            }
        }
    }

    private func showUnavailable() {
        guard !closed else { return }
        detailLabel.stringValue = "Finder did not provide a readable local audio file."
    }

    private func read(_ url: URL?, fingerprint: Bool) {
        guard !closed else { return }
        guard let url else { showUnavailable(); return }
        let work = Task.detached {
            let scoped = url.startAccessingSecurityScopedResource()
            defer { if scoped { url.stopAccessingSecurityScopedResource() } }
            return Result { try Self.output(for: url, fingerprint: fingerprint) }
        }
        task = Task { [weak self] in
            let output = await withTaskCancellationHandler(operation: { await work.value }, onCancel: { work.cancel() })
            self?.show(output)
        }
    }

    private nonisolated static func output(for url: URL, fingerprint: Bool) throws -> (String, String) {
        if fingerprint {
            let hash = try AudioFacts.fingerprint(url)
            return ("\(url.lastPathComponent)\n\n\(hash)\n\nFile fingerprint only.", hash)
        }
        let facts = try AudioFacts.inspect(url)
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
        let payload = String(decoding: try encoder.encode(facts), as: UTF8.self)
        let duration = facts.durationSeconds.formatted(.number.precision(.fractionLength(0...3)))
        let text = "\(facts.filename)\n\n\(facts.format) · \(duration) s · \(Int(facts.sampleRateHz)) Hz · \(facts.channels) channels"
        return (text, payload)
    }

    private func show(_ output: Result<(String, String), Error>) {
        guard !closed else { return }
        switch output {
        case .success(let (text, payload)):
            detailLabel.stringValue = text
            result = payload
            copyButton.isEnabled = true
        case .failure(let error):
            detailLabel.stringValue = error.localizedDescription
        }
    }

    @objc private func copyResult() {
        guard let result else { return }
        let pasteboard = NSPasteboard.general
        pasteboard.prepareForNewContents(with: .currentHostOnly)
        if pasteboard.setString(result, forType: .string) { copyButton.title = "Copied" }
    }

    @objc private func finish() {
        guard !closed else { return }
        closed = true
        task?.cancel()
        retainedSourceScope?.stopAccessingSecurityScopedResource()
        retainedSourceScope = nil
        // Close Finder’s session without replacement items. Verified copies are saved separately.
        request?.cancelRequest(withError: CocoaError(.userCancelled))
        request = nil
    }
}
