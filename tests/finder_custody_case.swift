import CryptoKit
import Darwin
import Foundation

@main
struct FinderCustodyCaseTests {
    enum TestFailure: Error { case expectedFailure(String) }

    static func reject(_ label: String, _ operation: () throws -> Void) throws {
        do { try operation() }
        catch { print("PASS \(label): \(error.localizedDescription)"); return }
        throw TestFailure.expectedFailure(label)
    }

    static func testCopy(_ directory: URL, name: String, root: URL) throws -> URL {
        let copy = root.appendingPathComponent(name, isDirectory: true)
        try FileManager.default.copyItem(at: directory, to: copy)
        return copy
    }

    static func main() throws {
        guard CommandLine.arguments.count == 6 else { fatalError("WORKSPACE SOURCE1.wav SOURCE2.wav SOURCE3.wav SOURCE4.wav") }
        let urls = CommandLine.arguments.dropFirst().map { URL(fileURLWithPath: $0) }
        let root = urls[0]
        let media = Array(urls.dropFirst())
        let sourceKey = Curve25519.Signing.PrivateKey()
        let caseKey = Curve25519.Signing.PrivateKey()
        let fm = FileManager.default
        let version = "4.2.21"
        let build = "4.2.22"
        let sourceBytes = try media.map { try Data(contentsOf: $0) }
        let sourceTimes = try media.map { try $0.resourceValues(forKeys: [.contentModificationDateKey]).contentModificationDate }
        let acquisitions = try media.map {
            try VerifiedCopy.create(from: $0, in: root, version: version, build: build) { sourceKey }
        }
        let bundles = acquisitions.map(\.directory)

        let first = try CustodyCase.create(from: Array(bundles.prefix(2)), in: root, version: version, build: build) { caseKey }
        precondition(first.report.sourcesVerified == 2 && first.report.checkpointsVerified == 1)
        precondition(first.report.caseSignerTrust == "unconfirmed" && first.report.sourceSignerTrust == "unconfirmed")
        let updated = try CustodyCase.append([bundles[2]], to: first.directory, version: version, build: build) { caseKey }
        let expected = updated.report
        let verified = try CustodyCase.verify(first.directory, expectedSigner: expected.caseSignerSHA256,
                                               expectedCheckpoint: expected.latestCheckpointSHA256)
        precondition(verified.sourcesVerified == 3 && verified.custodyEventsVerified == 3 && verified.checkpointsVerified == 2)
        precondition(verified.caseSignerTrust == "matches" && verified.checkpointPin == "matches")
        precondition(verified.sourceSignersSHA256 == [acquisitions[0].signerSHA256])
        precondition(Set(acquisitions.prefix(3).map(\.receipt.copy.sha256)).count == 3)
        print("PASS three distinct F01 acquisitions, three custody events, two signed checkpoints")
        let snapshot = try CustodyCase.verifiedSnapshot(first.directory, expectedSigner: expected.caseSignerSHA256,
                                                        expectedCheckpoint: expected.latestCheckpointSHA256)
        precondition(snapshot.admissions.map { $0.event.ordinal } == [1, 2, 3])
        precondition(snapshot.admissions.last?.checkpointSHA256 == expected.latestCheckpointSHA256)
        precondition(snapshot.admissions.first?.checkpointSHA256 == first.report.latestCheckpointSHA256)
        print("PASS snapshot captures validated events and the digest of each containing checkpoint")

        let bogus = String(repeating: "0", count: 64)
        let delta = try CustodyCase.compareCheckpoints(first.directory, expectedSigner: expected.caseSignerSHA256,
                                                       expectedCheckpoint: expected.latestCheckpointSHA256,
                                                       previousCheckpoint: first.report.latestCheckpointSHA256)
        precondition(delta.previousCheckpointSHA256 == first.report.latestCheckpointSHA256)
        precondition(delta.addedCheckpointsSHA256 == [expected.latestCheckpointSHA256])
        precondition(delta.addedAdmissions.map(\.acquisitionID) == [acquisitions[2].receipt.acquisitionID])
        precondition(delta.addedAdmissions.map(\.audio) == [acquisitions[2].receipt.copy])
        precondition(delta.verification.caseSignerTrust == "matches" && delta.verification.checkpointPin == "matches")
        let unchangedDelta = try CustodyCase.compareCheckpoints(first.directory, expectedSigner: expected.caseSignerSHA256,
                                                                expectedCheckpoint: expected.latestCheckpointSHA256,
                                                                previousCheckpoint: expected.latestCheckpointSHA256)
        precondition(unchangedDelta.addedCheckpointsSHA256.isEmpty && unchangedDelta.addedAdmissions.isEmpty)
        print("PASS signed continuation reports only the new F01 admission and supports a zero-change comparison")
        try reject("comparison requires the earlier digest in the verified chain") {
            _ = try CustodyCase.compareCheckpoints(first.directory, expectedSigner: expected.caseSignerSHA256,
                                                   expectedCheckpoint: expected.latestCheckpointSHA256, previousCheckpoint: bogus)
        }
        try reject("expected signing key mismatch") {
            _ = try CustodyCase.verify(first.directory, expectedSigner: bogus)
        }
        try reject("expected latest checkpoint mismatch") {
            _ = try CustodyCase.verify(first.directory, expectedCheckpoint: first.report.latestCheckpointSHA256)
        }
        try reject("different signing key cannot append") {
            _ = try CustodyCase.append([bundles[3]], to: first.directory, version: version, build: build) { sourceKey }
        }
        try reject("duplicate acquisition cannot append") {
            _ = try CustodyCase.append([bundles[0]], to: first.directory, version: version, build: build) { caseKey }
        }

        let badF01 = try testCopy(bundles[2], name: "Unusable F01", root: root)
        try fm.removeItem(at: badF01.appendingPathComponent(VerifiedCopy.receiptName))
        try reject("batch with one valid and one invalid F01 is rejected atomically") {
            _ = try CustodyCase.append([bundles[3], badF01], to: first.directory, version: version, build: build) { caseKey }
        }
        let published = try fm.contentsOfDirectory(atPath: first.directory.path).sorted()
        precondition(published == ["Checkpoint-000001", "Checkpoint-000002"])
        let unchanged = try CustodyCase.verify(first.directory, expectedCheckpoint: expected.latestCheckpointSHA256)
        precondition(unchanged.sourcesVerified == 3)
        print("PASS refused batches leave two checkpoints and three sources, without staging residue")

        let damaged = try testCopy(first.directory, name: "Damaged Audio.aemcustodycase", root: root)
        let archivedAudio = damaged.appendingPathComponent("Checkpoint-000001")
            .appendingPathComponent(acquisitions[0].receipt.acquisitionID.uuidString)
            .appendingPathComponent(acquisitions[0].receipt.copyFilename)
        let archived = try Data(contentsOf: archivedAudio)
        try (Data([archived[0] ^ 1]) + archived.dropFirst()).write(to: archivedAudio)
        try reject("archived audio altered at identical length") { _ = try CustodyCase.verify(damaged) }

        let swapped = try testCopy(first.directory, name: "Swapped Receipt.aemcustodycase", root: root)
        let firstReceipt = swapped.appendingPathComponent("Checkpoint-000001")
            .appendingPathComponent(acquisitions[0].receipt.acquisitionID.uuidString)
            .appendingPathComponent(VerifiedCopy.receiptName)
        let otherReceipt = bundles[1].appendingPathComponent(VerifiedCopy.receiptName)
        try Data(contentsOf: otherReceipt).write(to: firstReceipt)
        try reject("archived F01 receipt substitution") { _ = try CustodyCase.verify(swapped) }

        let tampered = try testCopy(first.directory, name: "Modified Checkpoint.aemcustodycase", root: root)
        let seal = tampered.appendingPathComponent("Checkpoint-000002/Checkpoint.json")
        let envelope = try JSONDecoder().decode(VerifiedCopy.Envelope.self, from: Data(contentsOf: seal))
        let altered = VerifiedCopy.Envelope(algorithm: envelope.algorithm, publicKey: envelope.publicKey,
                                            signerSHA256: envelope.signerSHA256, payload: envelope.payload + Data([32]),
                                            signature: envelope.signature)
        try VerifiedCopy.encode(altered).write(to: seal)
        try reject("checkpoint payload changed while signature bytes stay unchanged") { _ = try CustodyCase.verify(tampered) }

        let truncated = try testCopy(first.directory, name: "Previous Prefix.aemcustodycase", root: root)
        try fm.removeItem(at: truncated.appendingPathComponent("Checkpoint-000002"))
        let prefix = try CustodyCase.verify(truncated)
        precondition(prefix.sourcesVerified == 2 && prefix.checkpointPin == "unconfirmed")
        try reject("rollback to an authentic prefix is flagged when latest digest is known") {
            _ = try CustodyCase.verify(truncated, expectedCheckpoint: expected.latestCheckpointSHA256)
        }
        try reject("comparison rejects an authentic rollback before reporting any additions") {
            _ = try CustodyCase.compareCheckpoints(truncated, expectedSigner: expected.caseSignerSHA256,
                                                   expectedCheckpoint: expected.latestCheckpointSHA256,
                                                   previousCheckpoint: first.report.latestCheckpointSHA256)
        }
        let gap = try testCopy(first.directory, name: "Missing Checkpoint.aemcustodycase", root: root)
        try fm.removeItem(at: gap.appendingPathComponent("Checkpoint-000001"))
        try reject("gap in checkpoint sequence") { _ = try CustodyCase.verify(gap) }

        try VerifiedCopy.withLocalDirectory(first.directory) { folder in
            precondition(flock(folder, LOCK_EX | LOCK_NB) == 0)
            defer { flock(folder, LOCK_UN) }
            try reject("exclusive append lock prevents overlapping verification") { _ = try CustodyCase.verify(first.directory) }
            try reject("exclusive append lock prevents another writer") {
                _ = try CustodyCase.append([bundles[3]], to: first.directory, version: version, build: build) { caseKey }
            }
        }

        let afterBytes = try media.map { try Data(contentsOf: $0) }
        let afterTimes = try media.map { try $0.resourceValues(forKeys: [.contentModificationDateKey]).contentModificationDate }
        precondition(afterBytes == sourceBytes && afterTimes == sourceTimes)
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
        try encoder.encode(verified).write(to: root.appendingPathComponent("VerifiedCase.json"))
        try (first.directory.path + "\n").write(to: root.appendingPathComponent("CasePath.txt"), atomically: true, encoding: .utf8)
        print("PASS source file contents and modification timestamps unchanged")
    }
}
