import AppKit
import QuickLookUI

@objc(VerifiedCopyPreviewController)
final class VerifiedCopyPreviewController: NSViewController, QLPreviewingController {
    private let panel = VerifiedCopyPanel()
    private var assessmentTask: Task<Void, Never>?

    override func loadView() {
        let content = NSView(frame: NSRect(x: 0, y: 0, width: 530, height: 324))
        panel.translatesAutoresizingMaskIntoConstraints = false
        content.addSubview(panel)
        NSLayoutConstraint.activate([
            panel.topAnchor.constraint(equalTo: content.topAnchor),
            panel.leadingAnchor.constraint(equalTo: content.leadingAnchor),
            panel.trailingAnchor.constraint(lessThanOrEqualTo: content.trailingAnchor),
            panel.bottomAnchor.constraint(lessThanOrEqualTo: content.bottomAnchor),
        ])
        view = content
        preferredContentSize = content.frame.size
    }

    func preparePreviewOfFile(at url: URL, completionHandler: @escaping (Error?) -> Void) {
        assessmentTask?.cancel()
        let read = Task.detached {
            let scoped = url.startAccessingSecurityScopedResource()
            defer { if scoped { url.stopAccessingSecurityScopedResource() } }
            return VerifiedCopy.assess(url)
        }
        assessmentTask = Task { [weak self] in
            let assessment = await withTaskCancellationHandler(operation: { await read.value }, onCancel: { read.cancel() })
            if !Task.isCancelled { self?.panel.show(assessment) }
            completionHandler(nil)
        }
    }

    override func viewWillDisappear() {
        assessmentTask?.cancel()
        super.viewWillDisappear()
    }
}
