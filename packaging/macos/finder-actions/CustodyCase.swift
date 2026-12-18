import CryptoKit
import Darwin
import Foundation

/// A portable case containing original F01 receipts and their verified audio bytes.
enum CustodyCase {
    static let packageExtension = "aemcustodycase"
    static let keyService = "com.fabriziodegni.audioenhancermax.custody-case"
    static let maximumBatch = 32
    private static let maximumCheckpoints = 512
    private static let schema = "audioenhancermax.custody-case/v1"
    private static let domain = Data("audioenhancermax.custody-case.checkpoint/v1\n".utf8)
    private static let envelopeName = "Checkpoint.json"
    private static let sourceAction = "f01-copy-admitted"

    struct Event: Codable {
        let ordinal: Int
        let previousSHA256: String?
        let action: String
        let recordedAt: String
        let acquisitionID: UUID
        let audio: VerifiedCopy.Artifact
        let receiptSHA256: String
        let sourceSignerSHA256: String
    }

    struct Checkpoint: Codable {
        let schema: String
        let caseID: UUID
        let sequence: Int
        let previousCheckpointSHA256: String?
        let recordedAt: String
        let clock: String
        let appVersion: String
        let appBuild: String
        let events: [Event]
    }

    struct Report: Encodable {
        let caseID: UUID
        let sourcesVerified: Int
        let custodyEventsVerified: Int
        let checkpointsVerified: Int
        let latestCheckpointSHA256: String
        let checkpointPin: String
        let caseSignerSHA256: String
        let caseSignerTrust: String
        let sourceSignerTrust = "unconfirmed"
        let sourceSignersSHA256: [String]
    }

    struct VerifiedAdmission {
        let event: Event
        let checkpointSHA256: String
    }

    struct VerifiedSnapshot {
        let report: Report
        let admissions: [VerifiedAdmission]
    }

    struct CheckpointDelta: Encodable {
        struct Admission: Encodable {
            let ordinal: Int
            let acquisitionID: UUID
            let checkpointSHA256: String
            let receiptSHA256: String
            let audio: VerifiedCopy.Artifact
        }

        let schema = "audioenhancermax.custody-case-delta/v1"
        let verification: Report
        let previousCheckpointSHA256: String
        let addedCheckpointsSHA256: [String]
        let addedAdmissions: [Admission]
    }

    struct Output {
        let directory: URL
        let report: Report
    }

    enum Failure: LocalizedError {
        case selection, invalidSource, duplicateSource, invalidHistory, invalidSignature
        case sourceMismatch, unexpectedKey, unexpectedCheckpoint, unknownPreviousCheckpoint, busy, limits

        var errorDescription: String? {
            switch self {
            case .selection: "Select two to 32 F01 copies to create a case, or one case and one to 32 copies to append."
            case .invalidSource: "An F01 source could not be verified and archived."
            case .duplicateSource: "This F01 acquisition already belongs to the case."
            case .invalidHistory: "The case checkpoint or custody sequence is incomplete or invalid."
            case .invalidSignature: "A checkpoint does not contain a valid Ed25519 signature."
            case .sourceMismatch: "An archived F01 copy does not match the checkpoint's audio, acquisition or receipt."
            case .unexpectedKey: "The case signing key differs from the expected fingerprint or the case's original key."
            case .unexpectedCheckpoint: "The latest checkpoint does not match the independently supplied SHA-256."
            case .unknownPreviousCheckpoint: "The earlier checkpoint is absent from the verified case history."
            case .busy: "The case is in use. Try the operation again."
            case .limits: "The case has reached the supported checkpoint or source limit."
            }
        }
    }

    private struct History {
        var caseID: UUID?
        var checkpointCount = 0
        var latestDigest: String?
        var eventDigest: String?
        var signer: String?
        var sources = Set<UUID>()
        var sourceSigners = Set<String>()
        var admissions: [VerifiedAdmission] = []

        func report(expectedSigner: String?, expectedCheckpoint: String?) throws -> Report {
            guard let caseID, let signer, let latestDigest else { throw Failure.invalidHistory }
            if let expectedSigner, expectedSigner != signer { throw Failure.unexpectedKey }
            if let expectedCheckpoint, expectedCheckpoint != latestDigest { throw Failure.unexpectedCheckpoint }
            return Report(caseID: caseID, sourcesVerified: sources.count, custodyEventsVerified: sources.count,
                          checkpointsVerified: checkpointCount, latestCheckpointSHA256: latestDigest,
                          checkpointPin: expectedCheckpoint == nil ? "unconfirmed" : "matches",
                          caseSignerSHA256: signer, caseSignerTrust: expectedSigner == nil ? "unconfirmed" : "matches",
                          sourceSignersSHA256: sourceSigners.sorted())
        }
    }

    static func create(from sources: [URL], in destination: URL, version: String, build: String,
                       signer: () throws -> Curve25519.Signing.PrivateKey) throws -> Output {
        guard sources.count >= 2 && sources.count <= maximumBatch else { throw Failure.selection }
        return try VerifiedCopy.withLocalDirectory(destination) { parent in
            let id = UUID()
            let finalName = "Custody Case \(id.uuidString).\(packageExtension)"
            return try withStagingDirectory(in: parent, at: destination) { staged, stagedURL in
                let history = History(caseID: id)
                let updated = try appendCheckpoint(from: sources, to: staged, at: stagedURL, after: history,
                                                   version: version, build: build, signer: signer)
                let report = try updated.report(expectedSigner: nil, expectedCheckpoint: nil)
                try publish(from: parent, stagedURL.lastPathComponent, as: finalName)
                return Output(directory: destination.appendingPathComponent(finalName, isDirectory: true), report: report)
            }
        }
    }

    static func append(_ sources: [URL], to directory: URL, version: String, build: String,
                       signer: () throws -> Curve25519.Signing.PrivateKey) throws -> Output {
        guard !sources.isEmpty && sources.count <= maximumBatch else { throw Failure.selection }
        return try VerifiedCopy.withLocalDirectory(directory) { folder in
            try withLock(folder, exclusive: true) {
                let history = try readHistory(folder)
                let updated = try appendCheckpoint(from: sources, to: folder, at: directory, after: history,
                                                   version: version, build: build, signer: signer)
                return Output(directory: directory, report: try updated.report(expectedSigner: nil, expectedCheckpoint: nil))
            }
        }
    }

    static func verify(_ directory: URL, expectedSigner: String? = nil, expectedCheckpoint: String? = nil) throws -> Report {
        try VerifiedCopy.withLocalDirectory(directory) { folder in
            try withLock(folder, exclusive: false) {
                try readHistory(folder).report(expectedSigner: expectedSigner, expectedCheckpoint: expectedCheckpoint)
            }
        }
    }

    static func verifiedSnapshot(_ directory: URL, expectedSigner: String?, expectedCheckpoint: String?) throws -> VerifiedSnapshot {
        try VerifiedCopy.withLocalDirectory(directory) { folder in
            try withLock(folder, exclusive: false) {
                let history = try readHistory(folder, collectAdmissions: true)
                return VerifiedSnapshot(
                    report: try history.report(expectedSigner: expectedSigner, expectedCheckpoint: expectedCheckpoint),
                    admissions: history.admissions
                )
            }
        }
    }

    static func compareCheckpoints(_ directory: URL, expectedSigner: String, expectedCheckpoint: String,
                                   previousCheckpoint: String) throws -> CheckpointDelta {
        let snapshot = try verifiedSnapshot(directory, expectedSigner: expectedSigner, expectedCheckpoint: expectedCheckpoint)
        return try compareSnapshot(snapshot, previousCheckpoint: previousCheckpoint)
    }

    static func compareSnapshot(_ snapshot: VerifiedSnapshot, previousCheckpoint: String) throws -> CheckpointDelta {
        guard let boundary = snapshot.admissions.lastIndex(where: { $0.checkpointSHA256 == previousCheckpoint }) else {
            throw Failure.unknownPreviousCheckpoint
        }
        let added = snapshot.admissions.suffix(from: snapshot.admissions.index(after: boundary))
        var checkpoints = [String]()
        var admissions = [CheckpointDelta.Admission]()
        for admission in added {
            if checkpoints.last != admission.checkpointSHA256 {
                checkpoints.append(admission.checkpointSHA256)
            }
            admissions.append(CheckpointDelta.Admission(ordinal: admission.event.ordinal,
                                                          acquisitionID: admission.event.acquisitionID,
                                                          checkpointSHA256: admission.checkpointSHA256,
                                                          receiptSHA256: admission.event.receiptSHA256,
                                                          audio: admission.event.audio))
        }
        return CheckpointDelta(verification: snapshot.report, previousCheckpointSHA256: previousCheckpoint,
                               addedCheckpointsSHA256: checkpoints, addedAdmissions: admissions)
    }

    private static func withLock<T>(_ folder: Int32, exclusive: Bool, operation: () throws -> T) throws -> T {
        if flock(folder, (exclusive ? LOCK_EX : LOCK_SH) | LOCK_NB) != 0 {
            if errno == EWOULDBLOCK { throw Failure.busy }
            _ = try VerifiedCopy.checkPOSIX(-1)
        }
        defer { flock(folder, LOCK_UN) }
        return try operation()
    }

    private static func openDirectory(_ parent: Int32, _ name: String) throws -> Int32 {
        let descriptor = try VerifiedCopy.checkPOSIX(openat(parent, name, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC))
        do {
            try VerifiedCopy.requireLocal(descriptor)
            return descriptor
        } catch {
            close(descriptor)
            throw error
        }
    }

    private static func entries(_ folder: Int32) throws -> Set<String> {
        let descriptor = try openDirectory(folder, ".")
        guard let directory = fdopendir(descriptor) else {
            close(descriptor)
            throw Failure.invalidHistory
        }
        defer { closedir(directory) }
        var result = Set<String>()
        while true {
            errno = 0
            guard let entry = readdir(directory) else {
                if errno != 0 { throw Failure.invalidHistory }
                return result
            }
            let name = withUnsafePointer(to: &entry.pointee.d_name) {
                $0.withMemoryRebound(to: CChar.self, capacity: Int(entry.pointee.d_namlen) + 1) {
                    String(validatingUTF8: $0)
                }
            }
            guard let name else { throw Failure.invalidHistory }
            if name != "." && name != ".." && name != ".DS_Store" { result.insert(name) }
        }
    }

    private static func withStagingDirectory<T>(in parent: Int32, at location: URL,
                                                 operation: (Int32, URL) throws -> T) throws -> T {
        let name = ".custody-\(UUID().uuidString).partial"
        let url = location.appendingPathComponent(name, isDirectory: true)
        _ = try VerifiedCopy.checkPOSIX(mkdirat(parent, name, 0o700))
        let folder: Int32
        do {
            folder = try openDirectory(parent, name)
        } catch {
            unlinkat(parent, name, AT_REMOVEDIR)
            throw error
        }
        defer {
            var staged = stat()
            var current = stat()
            if fstat(folder, &staged) == 0, fstatat(parent, name, &current, AT_SYMLINK_NOFOLLOW) == 0,
               staged.st_dev == current.st_dev && staged.st_ino == current.st_ino {
                try? FileManager.default.removeItem(at: url)
            }
            close(folder)
        }
        return try operation(folder, url)
    }

    private static func publish(from parent: Int32, _ stagedName: String, as name: String) throws {
        try Task.checkCancellation()
        _ = try VerifiedCopy.checkPOSIX(renameatx_np(parent, stagedName, parent, name, UInt32(RENAME_EXCL)))
    }

    private static func checkpointName(_ sequence: Int) -> String {
        String(format: "Checkpoint-%06d", sequence)
    }

    private static func clock() -> ISO8601DateFormatter {
        let iso = ISO8601DateFormatter()
        iso.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        return iso
    }

    private static func appendCheckpoint(from sources: [URL], to parent: Int32, at location: URL,
                                         after history: History, version: String, build: String,
                                         signer: () throws -> Curve25519.Signing.PrivateKey) throws -> History {
        guard history.checkpointCount < maximumCheckpoints, let caseID = history.caseID else { throw Failure.limits }
        return try withStagingDirectory(in: parent, at: location) { staged, stagedURL in
            let iso = clock()
            let key = try signer()
            let publicKey = key.publicKey.rawRepresentation
            let keyDigest = VerifiedCopy.sha256(publicKey)
            if let existingSigner = history.signer, keyDigest != existingSigner { throw Failure.unexpectedKey }

            var admitted = history.sources
            var previousEvent = history.eventDigest
            var events = [Event]()
            for source in sources {
                try Task.checkCancellation()
                let sourceAssessment = try VerifiedCopy.archive(from: source) { receipt in
                    guard admitted.insert(receipt.acquisitionID).inserted else { throw Failure.duplicateSource }
                    let name = receipt.acquisitionID.uuidString
                    _ = try VerifiedCopy.checkPOSIX(mkdirat(staged, name, 0o700))
                    return try openDirectory(staged, name)
                }
                guard let receipt = sourceAssessment.receipt, let receiptDigest = sourceAssessment.receiptSHA256,
                      let sourceSigner = sourceAssessment.signerSHA256 else { throw Failure.invalidSource }
                let event = Event(ordinal: history.sources.count + events.count + 1, previousSHA256: previousEvent,
                                  action: sourceAction, recordedAt: iso.string(from: Date()),
                                  acquisitionID: receipt.acquisitionID, audio: receipt.copy, receiptSHA256: receiptDigest,
                                  sourceSignerSHA256: sourceSigner)
                previousEvent = VerifiedCopy.sha256(try VerifiedCopy.encode(event))
                events.append(event)
            }

            let sequence = history.checkpointCount + 1
            let checkpoint = Checkpoint(schema: schema, caseID: caseID, sequence: sequence,
                                        previousCheckpointSHA256: history.latestDigest,
                                        recordedAt: iso.string(from: Date()), clock: "local-system-clock",
                                        appVersion: version, appBuild: build, events: events)
            let payload = try VerifiedCopy.encode(checkpoint)
            let envelope = try VerifiedCopy.Envelope(algorithm: "Ed25519", publicKey: publicKey,
                                                    signerSHA256: keyDigest, payload: payload,
                                                    signature: key.signature(for: domain + payload))
            let writer = try VerifiedCopy.openWrite(staged, envelopeName)
            defer { try? writer.close() }
            try writer.write(contentsOf: VerifiedCopy.encode(envelope))
            try writer.synchronize()

            var updated = history
            try validateCheckpoint(staged, after: &updated, clock: iso)
            try publish(from: parent, stagedURL.lastPathComponent, as: checkpointName(sequence))
            return updated
        }
    }

    private static func visibleCheckpoints(_ folder: Int32) throws -> Set<String> {
        try entries(folder).filter { name in
            if !name.hasPrefix(".custody-") || !name.hasSuffix(".partial") { return true }
            let id = name.dropFirst(".custody-".count).dropLast(".partial".count)
            return UUID(uuidString: String(id)) == nil
        }
    }

    private static func readHistory(_ folder: Int32, collectAdmissions: Bool = false) throws -> History {
        let names = try visibleCheckpoints(folder)
        guard !names.isEmpty && names.count <= maximumCheckpoints,
              names == Set((1...names.count).map(checkpointName)) else { throw Failure.invalidHistory }
        var history = History()
        let iso = clock()
        for sequence in 1...names.count {
            try Task.checkCancellation()
            let checkpoint = try openDirectory(folder, checkpointName(sequence))
            defer { close(checkpoint) }
            try validateCheckpoint(checkpoint, after: &history, clock: iso, collectAdmissions: collectAdmissions)
        }
        guard try visibleCheckpoints(folder) == names else { throw Failure.invalidHistory }
        return history
    }

    private static func validateCheckpoint(_ folder: Int32, after history: inout History,
                                           clock: ISO8601DateFormatter, collectAdmissions: Bool = false) throws {
        let raw = try VerifiedCopy.readStable(folder, envelopeName, maximumBytes: 64 * 1024)
        let decoder = JSONDecoder()
        guard let envelope = try? decoder.decode(VerifiedCopy.Envelope.self, from: raw),
              envelope.algorithm == "Ed25519", envelope.signerSHA256 == VerifiedCopy.sha256(envelope.publicKey),
              let publicKey = try? Curve25519.Signing.PublicKey(rawRepresentation: envelope.publicKey),
              publicKey.isValidSignature(envelope.signature, for: domain + envelope.payload) else {
            throw Failure.invalidSignature
        }
        if let signer = history.signer, envelope.signerSHA256 != signer { throw Failure.unexpectedKey }
        guard let checkpoint = try? decoder.decode(Checkpoint.self, from: envelope.payload),
              checkpoint.schema == schema, checkpoint.clock == "local-system-clock",
              checkpoint.sequence == history.checkpointCount + 1, checkpoint.previousCheckpointSHA256 == history.latestDigest,
              history.caseID == nil || checkpoint.caseID == history.caseID,
              clock.date(from: checkpoint.recordedAt) != nil,
              checkpoint.events.count >= (checkpoint.sequence == 1 ? 2 : 1),
              checkpoint.events.count <= maximumBatch else { throw Failure.invalidHistory }
        let declaredNames = Set(checkpoint.events.map { $0.acquisitionID.uuidString }).union([envelopeName])
        guard try entries(folder) == declaredNames else { throw Failure.invalidHistory }
        for event in checkpoint.events {
            try Task.checkCancellation()
            guard event.ordinal == history.sources.count + 1, event.previousSHA256 == history.eventDigest,
                  event.action == sourceAction, clock.date(from: event.recordedAt) != nil,
                  history.sources.insert(event.acquisitionID).inserted else { throw Failure.invalidHistory }
            let archived = try openDirectory(folder, event.acquisitionID.uuidString)
            defer { close(archived) }
            let source = VerifiedCopy.assess(archived)
            try Task.checkCancellation()
            guard source.integrity == .matches, let receipt = source.receipt,
                  receipt.acquisitionID == event.acquisitionID, receipt.copy == event.audio,
                  source.receiptSHA256 == event.receiptSHA256, source.signerSHA256 == event.sourceSignerSHA256,
                  try entries(archived) == [receipt.copyFilename, VerifiedCopy.receiptName] else { throw Failure.sourceMismatch }
            history.eventDigest = VerifiedCopy.sha256(try VerifiedCopy.encode(event))
            history.sourceSigners.insert(event.sourceSignerSHA256)
        }
        guard try VerifiedCopy.readStable(folder, envelopeName, maximumBytes: 64 * 1024) == raw,
              try entries(folder) == declaredNames else { throw Failure.invalidHistory }
        history.caseID = checkpoint.caseID
        history.signer = envelope.signerSHA256
        history.checkpointCount = checkpoint.sequence
        let checkpointDigest = VerifiedCopy.sha256(raw)
        history.latestDigest = checkpointDigest
        if collectAdmissions {
            history.admissions.append(contentsOf: checkpoint.events.map {
                VerifiedAdmission(event: $0, checkpointSHA256: checkpointDigest)
            })
        }
    }
}
