import AppKit
import UniformTypeIdentifiers

@objc(FinderActionController)
final class FinderActionController: NSViewController {
    private let titleLabel = NSTextField(labelWithString: "")
    private let detailLabel = NSTextField(wrappingLabelWithString: "")
    private lazy var copyButton = NSButton(title: "Copy", target: self, action: #selector(copyResult))
    private var request: NSExtensionContext?
    private var task: Task<Void, Never>?
    private var result: String?
    private var closed = false

    override func loadView() {
        titleLabel.font = .systemFont(ofSize: 17, weight: .semibold)
        detailLabel.isSelectable = true
        copyButton.isEnabled = false
        let done = NSButton(title: "Done", target: self, action: #selector(finish))
        done.keyEquivalent = "\r"
        let buttons = NSStackView(views: [copyButton, done])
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
        let fingerprint = Bundle.main.object(forInfoDictionaryKey: "AEMAXFinderAction") as? String == "fingerprint"
        titleLabel.stringValue = fingerprint ? "Audio SHA-256" : "Audio file details"
        detailLabel.stringValue = "Reading audio locally…"
        copyButton.title = fingerprint ? "Copy SHA-256" : "Copy JSON"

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
                DispatchQueue.main.async { self?.read(url, fingerprint: fingerprint) }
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
        // These are inspectors. Cancel the host's edit session without returning
        // replacement items, including after the user copies a result.
        request?.cancelRequest(withError: CocoaError(.userCancelled))
        request = nil
    }
}
