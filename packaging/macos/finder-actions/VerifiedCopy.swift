import CryptoKit
import Darwin
import Foundation

/// Portable custody evidence for one byte-preserving acquisition.
enum VerifiedCopy {
    static let schema = "audioenhancermax.verified-copy/v1"
    static let receiptName = "Receipt.json"
    static let packageExtension = "aemverifiedcopy"
    static let packageType = "com.fabriziodegni.audioenhancermax.verified-copy-package"
    private static let domain = Data("audioenhancermax.verified-copy.receipt/v1\n".utf8)
    private static let stages = ["finder-source-opened", "copy-readback-verified", "receipt-issued"]

    struct Artifact: Codable, Equatable {
        let bytes: Int64
        let sha256: String
    }

    struct Event: Codable {
        let sequence: Int
        let action: String
        let recordedAt: String
        let previousSHA256: String?
    }

    struct Receipt: Codable {
        let schema: String
        let acquisitionID: UUID
        let sourceDisplayName: String
        let sourceAccess: String
        let scope: String
        let clock: String
        let appVersion: String
        let appBuild: String
        let copyFilename: String
        let source: Artifact
        let copy: Artifact
        let events: [Event]
    }

    struct Envelope: Codable {
        let algorithm: String
        let publicKey: Data
        let signerSHA256: String
        let payload: Data
        let signature: Data
    }

    struct Output {
        let directory: URL
        let signerSHA256: String
        let receipt: Receipt
    }

    struct Check: Encodable {
        let acquisitionID: UUID
        let bytes: Int64
        let sha256: String
        let signerSHA256: String
        let signerTrust: String
        let eventsVerified: Int
    }

    struct Assessment {
        enum Integrity: Equatable { case unchecked, matches, mismatch, unavailable }
        enum Signature: Equatable { case unchecked, valid, invalid }
        enum Trust: Equatable { case unchecked, unconfirmed, matches, mismatch }

        var integrity = Integrity.unchecked
        var signature = Signature.unchecked
        var signerSHA256: String?
        var receipt: Receipt?
        var receiptSHA256: String?
        var detail: String?

        func trust(expected: String?) -> Trust {
            guard signature == .valid, let signerSHA256 else { return .unchecked }
            guard let expected else { return .unconfirmed }
            return signerSHA256 == expected ? .matches : .mismatch
        }
    }

    static func normalizeFingerprint(_ input: String) -> String? {
        let value = input.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        return value.utf8.count == 64 && value.utf8.allSatisfy {
            (48...57).contains($0) || (97...102).contains($0)
        } ? value : nil
    }

    enum Failure: LocalizedError {
        case unsupportedVolume, sourceChanged, copyMismatch, invalidReceipt, unexpectedSigner

        var errorDescription: String? {
            switch self {
            case .unsupportedVolume: "Choose local storage outside iCloud Drive, CloudStorage and network volumes."
            case .sourceChanged: "The source changed during acquisition. No verified copy was published."
            case .copyMismatch: "The audio bytes do not match the expected SHA-256."
            case .invalidReceipt: "The signed receipt or its custody chain is invalid."
            case .unexpectedSigner: "The receipt signature is valid but the signing key differs from the expected fingerprint."
            }
        }
    }

    private struct FileState: Equatable {
        let info: stat

        static func == (lhs: FileState, rhs: FileState) -> Bool {
            let a = lhs.info
            let b = rhs.info
            return a.st_dev == b.st_dev && a.st_ino == b.st_ino && a.st_mode == b.st_mode
                && a.st_size == b.st_size && a.st_mtimespec.tv_sec == b.st_mtimespec.tv_sec
                && a.st_mtimespec.tv_nsec == b.st_mtimespec.tv_nsec
                && a.st_ctimespec.tv_sec == b.st_ctimespec.tv_sec
                && a.st_ctimespec.tv_nsec == b.st_ctimespec.tv_nsec
        }
    }

    static func checkPOSIX(_ result: Int32) throws -> Int32 {
        guard result >= 0 else { throw POSIXError(POSIXErrorCode(rawValue: errno) ?? .EIO) }
        return result
    }

    private static func state(_ descriptor: Int32) throws -> FileState {
        var info = stat()
        _ = try checkPOSIX(fstat(descriptor, &info))
        guard (info.st_mode & S_IFMT) == S_IFREG else { throw CocoaError(.fileReadUnsupportedScheme) }
        return FileState(info: info)
    }

    private static func requireLocalPath(_ url: URL) throws {
        guard url.isFileURL, try url.resourceValues(forKeys: [.isUbiquitousItemKey]).isUbiquitousItem != true else {
            throw Failure.unsupportedVolume
        }
        let components = url.resolvingSymlinksInPath().pathComponents
        for (parent, child) in zip(components, components.dropFirst()) {
            if parent == "Library", ["CloudStorage", "Mobile Documents"].contains(child) {
                throw Failure.unsupportedVolume
            }
        }
    }

    static func requireLocal(_ descriptor: Int32) throws {
        var volume = statfs()
        _ = try checkPOSIX(fstatfs(descriptor, &volume))
        guard volume.f_flags & UInt32(MNT_LOCAL) != 0 else { throw Failure.unsupportedVolume }
    }

    private static func digest(_ bytes: some Sequence<UInt8>) -> String {
        bytes.map { String(format: "%02x", $0) }.joined()
    }

    static func sha256(_ data: Data) -> String { digest(SHA256.hash(data: data)) }

    static func encode<T: Encodable>(_ value: T) throws -> Data {
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.sortedKeys, .withoutEscapingSlashes]
        return try encoder.encode(value)
    }

    private static func event(_ index: Int, after previous: Event?, at clock: ISO8601DateFormatter) throws -> Event {
        Event(sequence: index + 1, action: stages[index], recordedAt: clock.string(from: Date()),
              previousSHA256: try previous.map { sha256(try encode($0)) })
    }

    private static func stream(_ input: FileHandle, limit: Int64, into output: FileHandle? = nil) throws -> Artifact {
        var sha = SHA256()
        var bytes: Int64 = 0
        while let chunk = try input.read(upToCount: 1024 * 1024), !chunk.isEmpty {
            try Task.checkCancellation()
            bytes += Int64(chunk.count)
            guard bytes <= limit else { throw Failure.sourceChanged }
            try output?.write(contentsOf: chunk)
            sha.update(data: chunk)
        }
        return Artifact(bytes: bytes, sha256: digest(sha.finalize()))
    }

    private static func openRead(_ parent: Int32, _ name: String) throws -> FileHandle {
        FileHandle(fileDescriptor: try checkPOSIX(openat(parent, name, O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC)),
                   closeOnDealloc: true)
    }

    static func openWrite(_ parent: Int32, _ name: String) throws -> FileHandle {
        FileHandle(fileDescriptor: try checkPOSIX(openat(parent, name, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC, 0o600)),
                   closeOnDealloc: true)
    }

    private static func readBack(_ folder: Int32, _ name: String, matching expected: Artifact) throws -> Artifact {
        let file = try openRead(folder, name)
        defer { try? file.close() }
        let before = try state(file.fileDescriptor)
        guard before.info.st_size == expected.bytes else { throw Failure.copyMismatch }
        let value = try stream(file, limit: expected.bytes)
        var current = stat()
        _ = try checkPOSIX(fstatat(folder, name, &current, AT_SYMLINK_NOFOLLOW))
        guard value == expected, try state(file.fileDescriptor) == before, FileState(info: current) == before else {
            throw Failure.copyMismatch
        }
        return value
    }

    static func create(from source: URL, in destination: URL, version: String, build: String,
                       signer: () throws -> Curve25519.Signing.PrivateKey) throws -> Output {
        try requireLocalPath(source)
        try requireLocalPath(destination)
        try AudioFacts.requireLocalAudio(source)
        let clock = ISO8601DateFormatter()
        clock.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        let reader = try openRead(AT_FDCWD, source.path)
        defer { try? reader.close() }
        try requireLocal(reader.fileDescriptor)
        let before = try state(reader.fileDescriptor)
        let opened = try event(0, after: nil, at: clock)

        let parent = try checkPOSIX(open(destination.path, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC))
        defer { close(parent) }
        try requireLocal(parent)
        let id = UUID()
        let temporaryName = ".aemax-\(id.uuidString).partial"
        let finalName = "Verified Copy \(id.uuidString).\(packageExtension)"
        let audioName = "Audio.\(source.pathExtension.lowercased())"
        _ = try checkPOSIX(mkdirat(parent, temporaryName, 0o700))
        defer { unlinkat(parent, temporaryName, AT_REMOVEDIR) }
        let staging = try checkPOSIX(openat(parent, temporaryName, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC))
        defer { close(staging) }
        var committed = false
        defer {
            if !committed {
                unlinkat(staging, audioName, 0)
                unlinkat(staging, receiptName, 0)
            }
        }

        let writer = try openWrite(staging, audioName)
        defer { try? writer.close() }
        let original = try stream(reader, limit: before.info.st_size, into: writer)
        try writer.synchronize()
        try writer.close()
        let copy = try readBack(staging, audioName, matching: original)
        try sourceUnchanged(source, reader: reader, before: before, bytes: original.bytes)
        let verified = try event(1, after: opened, at: clock)
        let issued = try event(2, after: verified, at: clock)
        let receipt = Receipt(schema: schema, acquisitionID: id, sourceDisplayName: source.lastPathComponent,
                              sourceAccess: "read-only", scope: "data-fork-bytes", clock: "local-system-clock",
                              appVersion: version, appBuild: build, copyFilename: audioName,
                              source: original, copy: copy, events: [opened, verified, issued])
        let message = try encode(receipt)
        let key = try signer()
        let publicKey = key.publicKey.rawRepresentation
        let fingerprint = sha256(publicKey)
        let envelope = try Envelope(algorithm: "Ed25519", publicKey: publicKey, signerSHA256: fingerprint,
                                    payload: message, signature: key.signature(for: domain + message))
        let receiptFile = try openWrite(staging, receiptName)
        defer { try? receiptFile.close() }
        try receiptFile.write(contentsOf: encode(envelope))
        try receiptFile.synchronize()
        try receiptFile.close()
        _ = try verify(staging, expectedSigner: fingerprint)
        try sourceUnchanged(source, reader: reader, before: before, bytes: original.bytes)
        try Task.checkCancellation()
        // Bundle visibility changes in one exclusive rename on the same volume.
        _ = try checkPOSIX(renameatx_np(parent, temporaryName, parent, finalName, UInt32(RENAME_EXCL)))
        committed = true
        return Output(directory: destination.appendingPathComponent(finalName, isDirectory: true),
                      signerSHA256: fingerprint, receipt: receipt)
    }

    private static func sourceUnchanged(_ source: URL, reader: FileHandle, before: FileState, bytes: Int64) throws {
        var current = stat()
        guard lstat(source.path, &current) == 0, bytes == before.info.st_size,
              try state(reader.fileDescriptor) == before, FileState(info: current) == before else {
            throw Failure.sourceChanged
        }
    }

    static func withLocalDirectory<T>(_ directory: URL, check: (Int32) throws -> T) throws -> T {
        try requireLocalPath(directory)
        let folder = try checkPOSIX(open(directory.path, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC))
        defer { close(folder) }
        try requireLocal(folder)
        return try check(folder)
    }

    static func assess(_ directory: URL) -> Assessment {
        do {
            return try withLocalDirectory(directory, check: assess)
        } catch {
            return Assessment(detail: error.localizedDescription)
        }
    }

    static func verify(_ directory: URL, expectedSigner: String?) throws -> Check {
        try withLocalDirectory(directory) { folder in
            try verify(folder, expectedSigner: expectedSigner)
        }
    }

    private static func verify(_ folder: Int32, expectedSigner: String?) throws -> Check {
        let assessment = assess(folder)
        try Task.checkCancellation()
        guard assessment.signature == .valid, let fingerprint = assessment.signerSHA256 else {
            throw Failure.invalidReceipt
        }
        let trust = assessment.trust(expected: expectedSigner)
        if trust == .mismatch { throw Failure.unexpectedSigner }
        guard let receipt = assessment.receipt else { throw Failure.invalidReceipt }
        guard assessment.integrity == .matches else { throw Failure.copyMismatch }
        return Check(acquisitionID: receipt.acquisitionID, bytes: receipt.copy.bytes, sha256: receipt.copy.sha256,
                     signerSHA256: fingerprint, signerTrust: trust == .matches ? "expected-key-matched" : "unconfirmed",
                     eventsVerified: receipt.events.count)
    }

    static func assess(_ folder: Int32) -> Assessment {
        var result = Assessment()
        let raw: Data
        do {
            raw = try readStable(folder, receiptName, maximumBytes: 64 * 1024)
        } catch Failure.invalidReceipt {
            result.signature = .invalid
            result.detail = "The receipt exceeds the size limit or changed during the read."
            return result
        } catch {
            result.detail = "The local receipt could not be read."
            return result
        }
        result.receiptSHA256 = sha256(raw)
        guard let envelope = try? JSONDecoder().decode(Envelope.self, from: raw),
              envelope.algorithm == "Ed25519",
              let key = try? Curve25519.Signing.PublicKey(rawRepresentation: envelope.publicKey),
              key.isValidSignature(envelope.signature, for: domain + envelope.payload) else {
            result.signature = .invalid
            result.detail = "The receipt does not contain a valid Ed25519 signature."
            return result
        }
        let fingerprint = sha256(envelope.publicKey)
        result.signature = .valid
        result.signerSHA256 = fingerprint
        guard envelope.signerSHA256 == fingerprint, let receipt = try? validateCustody(envelope) else {
            result.detail = "The receipt metadata or custody chain is invalid."
            return result
        }
        result.receipt = receipt
        do {
            _ = try readBack(folder, receipt.copyFilename, matching: receipt.copy)
            result.integrity = .matches
        } catch Failure.copyMismatch {
            result.integrity = .mismatch
            result.detail = "The audio bytes differ from the signed receipt."
        } catch Failure.sourceChanged {
            result.integrity = .mismatch
            result.detail = "The audio changed during the read."
        } catch {
            result.integrity = .unavailable
            result.detail = "The referenced local audio could not be read safely."
        }
        return result
    }

    static func readStable(_ folder: Int32, _ name: String, maximumBytes: Int) throws -> Data {
        let reader = try openRead(folder, name)
        defer { try? reader.close() }
        let before = try state(reader.fileDescriptor)
        guard before.info.st_size <= maximumBytes,
              let raw = try reader.read(upToCount: maximumBytes + 1), raw.count == before.info.st_size else {
            throw Failure.invalidReceipt
        }
        var current = stat()
        _ = try checkPOSIX(fstatat(folder, name, &current, AT_SYMLINK_NOFOLLOW))
        guard try state(reader.fileDescriptor) == before, FileState(info: current) == before else {
            throw Failure.invalidReceipt
        }
        return raw
    }

    /// Stage only the exact F01 evidence covered by its v1 receipt.
    static func archive(from source: URL, prepare: (Receipt) throws -> Int32) throws -> Assessment {
        try withLocalDirectory(source) { folder in
            let original = assess(folder)
            guard original.integrity == .matches, let receipt = original.receipt,
                  let receiptDigest = original.receiptSHA256 else { throw Failure.invalidReceipt }
            let target = try prepare(receipt)
            defer { close(target) }

            let receiptBytes = try readStable(folder, receiptName, maximumBytes: 64 * 1024)
            guard sha256(receiptBytes) == receiptDigest else { throw Failure.sourceChanged }
            let reader = try openRead(folder, receipt.copyFilename)
            defer { try? reader.close() }
            let before = try state(reader.fileDescriptor)
            guard before.info.st_size == receipt.copy.bytes else { throw Failure.copyMismatch }
            let writer = try openWrite(target, receipt.copyFilename)
            defer { try? writer.close() }
            let copied = try stream(reader, limit: receipt.copy.bytes, into: writer)
            guard copied == receipt.copy, try state(reader.fileDescriptor) == before else { throw Failure.copyMismatch }
            try writer.synchronize()
            let evidence = try openWrite(target, receiptName)
            defer { try? evidence.close() }
            try evidence.write(contentsOf: receiptBytes)
            try evidence.synchronize()
            let archived = assess(target)
            guard archived.integrity == .matches, archived.receiptSHA256 == receiptDigest else { throw Failure.copyMismatch }
            return archived
        }
    }

    private static func validateCustody(_ envelope: Envelope) throws -> Receipt {
        let receipt = try JSONDecoder().decode(Receipt.self, from: envelope.payload)
        guard receipt.schema == schema, receipt.sourceAccess == "read-only", receipt.scope == "data-fork-bytes",
              receipt.clock == "local-system-clock", receipt.source == receipt.copy,
              receipt.copy.bytes >= 0, receipt.events.count == stages.count,
              receipt.copyFilename.range(of: #"\AAudio\.[a-z0-9]{1,24}\z"#, options: .regularExpression) != nil else {
            throw Failure.invalidReceipt
        }
        let clock = ISO8601DateFormatter()
        clock.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        var previous: Event?
        for (index, item) in receipt.events.enumerated() {
            guard item.sequence == index + 1, item.action == stages[index], clock.date(from: item.recordedAt) != nil,
                  item.previousSHA256 == (try previous.map { sha256(try encode($0)) }) else { throw Failure.invalidReceipt }
            previous = item
        }
        return receipt
    }
}
