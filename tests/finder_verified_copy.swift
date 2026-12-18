import CryptoKit
import Foundation

@main
struct FinderVerifiedCopyTests {
    enum TestError: Error { case expectedFailure(String), simulatedKeychainError }

    static func reject(_ label: String, _ operation: () throws -> Void) throws {
        do { try operation() }
        catch { print("PASS \(label): \(error.localizedDescription)"); return }
        throw TestError.expectedFailure(label)
    }

    static func main() async throws {
        let args = CommandLine.arguments.dropFirst()
        guard args.count == 2 || args.count == 4 else { fatalError("fixture.wav output-folder [full-source.wav full-disk-folder]") }
        let paths = args.map { URL(fileURLWithPath: $0) }
        let source = paths[0]
        let work = paths[1]
        let fm = FileManager.default
        let key = Curve25519.Signing.PrivateKey()
        let sign = { key }
        let original = try Data(contentsOf: source)
        let originalDate = try source.resourceValues(forKeys: [.contentModificationDateKey]).contentModificationDate
        let output = try VerifiedCopy.create(from: source, in: work, version: "4.2.18", build: "4.2.19", signer: sign)
        let directory = output.directory
        let receiptFile = directory.appendingPathComponent(VerifiedCopy.receiptName)
        let audioFile = directory.appendingPathComponent(output.receipt.copyFilename)
        let trust = try VerifiedCopy.verify(directory, expectedSigner: output.signerSHA256)
        let unknown = try VerifiedCopy.verify(directory, expectedSigner: nil)
        let audio = try Data(contentsOf: audioFile)
        let sourceAfter = try Data(contentsOf: source)
        let sourceDate = try source.resourceValues(forKeys: [.contentModificationDateKey]).contentModificationDate
        precondition(audio == original && sourceAfter == original && sourceDate == originalDate)
        precondition(trust.eventsVerified == 3 && trust.signerTrust == "expected-key-matched" && unknown.signerTrust == "unconfirmed")
        print("PASS source and copy are identical; source modification date unchanged")
        print("PASS three custody events; valid signature with independent expected fingerprint and with no trust assertion")
        precondition(directory.pathExtension == "aemverifiedcopy")
        let wrongKey = String(repeating: "0", count: 64)
        let intact = VerifiedCopy.assess(directory)
        precondition(intact.integrity == .matches && intact.signature == .valid && intact.receipt?.events.count == 3)
        precondition(intact.trust(expected: nil) == .unconfirmed)
        precondition(intact.trust(expected: output.signerSHA256) == .matches)
        precondition(intact.trust(expected: wrongKey) == .mismatch)
        precondition(VerifiedCopy.normalizeFingerprint("  \(output.signerSHA256.uppercased())\n") == output.signerSHA256)
        precondition(VerifiedCopy.normalizeFingerprint(String(repeating: "é", count: 64)) == nil)
        let legacy = work.appendingPathComponent("F01 legacy folder", isDirectory: true)
        try fm.copyItem(at: directory, to: legacy)
        let legacyResult = VerifiedCopy.assess(legacy)
        precondition(legacyResult.integrity == .matches && legacyResult.signature == .valid)
        print("PASS F04 independent intact/key states, package and legacy folder")

        try reject("wrong trusted key") { _ = try VerifiedCopy.verify(directory, expectedSigner: String(repeating: "0", count: 64)) }

        let receipt = try Data(contentsOf: receiptFile)
        let changedAudio = Data([audio[0] ^ 1]) + audio.dropFirst()
        try changedAudio.write(to: audioFile)
        let changedMedia = VerifiedCopy.assess(directory)
        precondition(changedMedia.integrity == .mismatch && changedMedia.signature == .valid)
        precondition(changedMedia.trust(expected: output.signerSHA256) == .matches)
        print("PASS F04 tampered audio keeps receipt signature and key match independent")
        try reject("same-length media tampering") { _ = try VerifiedCopy.verify(directory, expectedSigner: output.signerSHA256) }
        try audio.write(to: audioFile)

        let decoder = JSONDecoder()
        let envelope = try decoder.decode(VerifiedCopy.Envelope.self, from: receipt)
        let changed = VerifiedCopy.Envelope(algorithm: envelope.algorithm, publicKey: envelope.publicKey,
                                            signerSHA256: envelope.signerSHA256, payload: envelope.payload + Data([32]),
                                            signature: envelope.signature)
        try JSONEncoder().encode(changed).write(to: receiptFile)
        let changedReceipt = VerifiedCopy.assess(directory)
        precondition(changedReceipt.integrity == .unchecked && changedReceipt.signature == .invalid)
        precondition(changedReceipt.trust(expected: output.signerSHA256) == .unchecked)
        print("PASS F04 tampered receipt stops integrity and trust assertions")
        try reject("receipt re-encoding with modified signed bytes") { _ = try VerifiedCopy.verify(directory, expectedSigner: nil) }
        let report = try decoder.decode(VerifiedCopy.Receipt.self, from: envelope.payload)
        let truncated = VerifiedCopy.Receipt(schema: report.schema, acquisitionID: report.acquisitionID,
                                             sourceDisplayName: report.sourceDisplayName, sourceAccess: report.sourceAccess,
                                             scope: report.scope, clock: report.clock, appVersion: report.appVersion,
                                             appBuild: report.appBuild, copyFilename: report.copyFilename,
                                             source: report.source, copy: report.copy, events: Array(report.events.dropLast()))
        let payload = try JSONEncoder().encode(truncated)
        let attestation = try key.signature(for: Data("audioenhancermax.verified-copy.receipt/v1\n".utf8) + payload)
        let forgedChain = VerifiedCopy.Envelope(algorithm: envelope.algorithm, publicKey: envelope.publicKey,
                                               signerSHA256: envelope.signerSHA256, payload: payload, signature: attestation)
        try JSONEncoder().encode(forgedChain).write(to: receiptFile)
        let changedChain = VerifiedCopy.assess(directory)
        precondition(changedChain.integrity == .unchecked && changedChain.signature == .valid && changedChain.receipt == nil)
        precondition(changedChain.trust(expected: output.signerSHA256) == .matches)
        print("PASS F04 signed malformed custody is distinct from an invalid signature")
        try reject("truncated custody chain with a cryptographically valid signature") {
            _ = try VerifiedCopy.verify(directory, expectedSigner: output.signerSHA256)
        }
        try receipt.write(to: receiptFile)
        try fm.removeItem(at: audioFile)
        try fm.createSymbolicLink(at: audioFile, withDestinationURL: source)
        let unsupportedAudio = VerifiedCopy.assess(directory)
        precondition(unsupportedAudio.integrity == .unavailable && unsupportedAudio.signature == .valid)
        print("PASS F04 referenced symlink is unavailable and receipt signature stays valid")
        try reject("substituted symlink inside a verified directory") { _ = try VerifiedCopy.verify(directory, expectedSigner: nil) }
        try fm.removeItem(at: audioFile)
        try audio.write(to: audioFile)

        try fm.removeItem(at: receiptFile)
        let noReceipt = VerifiedCopy.assess(directory)
        precondition(noReceipt.integrity == .unchecked && noReceipt.signature == .unchecked)
        precondition(noReceipt.trust(expected: nil) == .unchecked)
        try receipt.write(to: receiptFile)
        print("PASS F04 missing receipt makes no positive assertions")

        let changedSource = work.appendingPathComponent("changed.wav")
        try original.write(to: changedSource)
        let before = try fm.contentsOfDirectory(atPath: work.path).sorted()
        try reject("source change before commit") {
            _ = try VerifiedCopy.create(from: changedSource, in: work, version: "4.2.18", build: "4.2.19") {
                try changedAudio.write(to: changedSource)
                return key
            }
        }
        try reject("signer failure") {
            _ = try VerifiedCopy.create(from: source, in: work, version: "4.2.18", build: "4.2.19") {
                throw TestError.simulatedKeychainError
            }
        }
        let after = try fm.contentsOfDirectory(atPath: work.path).sorted()
        precondition(before == after)
        print("PASS failure paths leave neither a published bundle nor a partial directory")

        let copies = try await withThrowingTaskGroup(of: URL.self) { group in
            for _ in 0..<4 {
                group.addTask {
                    let item = try VerifiedCopy.create(from: source, in: work, version: "4.2.18", build: "4.2.19", signer: sign)
                    _ = try VerifiedCopy.verify(item.directory, expectedSigner: output.signerSHA256)
                    return item.directory
                }
            }
            var results = Set<URL>()
            for try await url in group { results.insert(url) }
            return results
        }
        precondition(copies.count == 4)
        print("PASS four concurrent acquisitions published distinct verified bundles")
        if paths.count == 4 {
            let fullSource = paths[2]
            let fullDisk = paths[3]
            let before = try fm.contentsOfDirectory(atPath: fullDisk.path).sorted()
            do {
                _ = try VerifiedCopy.create(from: fullSource, in: fullDisk, version: "4.2.18", build: "4.2.19", signer: sign)
                throw TestError.expectedFailure("disk full")
            } catch let error as CocoaError where error.code == .fileWriteOutOfSpace {
                print("PASS physical ENOSPC on a small APFS image")
            }
            let after = try fm.contentsOfDirectory(atPath: fullDisk.path).sorted()
            precondition(before == after)
            print("PASS ENOSPC cleanup")
        }
        print("SAMPLE \(directory.path)")
        print("FINGERPRINT \(output.signerSHA256)")
    }
}
