import Foundation

@main
struct CustodyCaseCLI {
    struct Mutation: Encodable {
        let directory: String
        let verification: CustodyCase.Report
    }

    private enum Usage: Error { case invalid }

    static func main() {
        do {
            try run(Array(CommandLine.arguments.dropFirst()))
        } catch Usage.invalid {
            writeError("""
            Usage:
              aem-custody-case create DESTINATION F01 F01 [F01 ...]
              aem-custody-case append CASE F01 [F01 ...]
              aem-custody-case verify CASE [--expect-signer SHA256] [--expect-checkpoint SHA256]
              aem-custody-case compare-checkpoints CASE --expect-signer SHA256 --expect-checkpoint SHA256 --from-checkpoint SHA256
              aem-custody-case export-jsonld CASE [--expect-signer SHA256] [--expect-checkpoint SHA256]
              aem-custody-case serve-mcp CASE --expect-signer SHA256 --expect-checkpoint SHA256 [--from-checkpoint SHA256]

            """)
            exit(64)
        } catch {
            writeError("Case operation failed: \(error.localizedDescription)\n")
            exit(1)
        }
    }

    private static func run(_ arguments: [String]) throws {
        guard arguments.count >= 2, !arguments[1].hasPrefix("--") else { throw Usage.invalid }
        let target = URL(fileURLWithPath: arguments[1], isDirectory: true)
        switch arguments[0] {
        case "create", "append":
            let sources = arguments.dropFirst(2)
            guard !sources.isEmpty, sources.allSatisfy({ !$0.hasPrefix("--") }) else { throw Usage.invalid }
            let urls = sources.map { URL(fileURLWithPath: $0, isDirectory: true) }
            let identity = buildIdentity()
            let signer = { try CustodySigningKey.load(service: CustodyCase.keyService) }
            let result = if arguments[0] == "create" {
                try CustodyCase.create(from: urls, in: target, version: identity.version, build: identity.build, signer: signer)
            } else {
                try CustodyCase.append(urls, to: target, version: identity.version, build: identity.build, signer: signer)
            }
            try printJSON(Mutation(directory: result.directory.path, verification: result.report))
        case "verify", "compare-checkpoints", "export-jsonld", "serve-mcp":
            let controls = Array(arguments.dropFirst(2))
            guard controls.count.isMultiple(of: 2) else { throw Usage.invalid }
            var expected = [String: String]()
            for index in stride(from: 0, to: controls.count, by: 2) {
                let key = controls[index]
                let acceptedControl = ["--expect-signer", "--expect-checkpoint"].contains(key)
                    || (["compare-checkpoints", "serve-mcp"].contains(arguments[0]) && key == "--from-checkpoint")
                guard acceptedControl, expected[key] == nil,
                      let digest = VerifiedCopy.normalizeFingerprint(controls[index + 1]) else { throw Usage.invalid }
                expected[key] = digest
            }
            let expectedSigner = expected["--expect-signer"]
            let expectedCheckpoint = expected["--expect-checkpoint"]
            if arguments[0] == "verify" {
                try printJSON(CustodyCase.verify(target, expectedSigner: expectedSigner,
                                                 expectedCheckpoint: expectedCheckpoint))
            } else if arguments[0] == "compare-checkpoints" {
                guard let expectedSigner, let expectedCheckpoint, let previous = expected["--from-checkpoint"] else {
                    throw Usage.invalid
                }
                try printJSON(CustodyCase.compareCheckpoints(target, expectedSigner: expectedSigner,
                                                             expectedCheckpoint: expectedCheckpoint, previousCheckpoint: previous))
            } else {
                let serve = arguments[0] == "serve-mcp"
                guard !serve || (expectedSigner != nil && expectedCheckpoint != nil) else { throw Usage.invalid }
                let snapshot = try CustodyCase.verifiedSnapshot(target, expectedSigner: expectedSigner,
                                                                expectedCheckpoint: expectedCheckpoint)
                if serve {
                    let delta = try expected["--from-checkpoint"].map {
                        try CustodyCase.compareSnapshot(snapshot, previousCheckpoint: $0)
                    }
                    var server = CustodyCaseMCP(snapshot: snapshot, delta: delta, appVersion: buildIdentity().version)
                    try server.serve()
                } else {
                    FileHandle.standardOutput.write(try CustodyCaseProjection.encode(snapshot))
                    FileHandle.standardOutput.write(Data("\n".utf8))
                }
            }
        default:
            throw Usage.invalid
        }
    }

    private static func buildIdentity() -> (version: String, build: String) {
        let plist = Bundle.main.executableURL?.deletingLastPathComponent().deletingLastPathComponent()
            .appendingPathComponent("Info.plist")
        let info = plist.flatMap { try? Data(contentsOf: $0) }
            .flatMap { try? PropertyListSerialization.propertyList(from: $0, format: nil) as? [String: Any] }
        return (info?["CFBundleShortVersionString"] as? String ?? "development",
                info?["CFBundleVersion"] as? String ?? "development")
    }

    private static func printJSON<T: Encodable>(_ value: T) throws {
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.prettyPrinted, .sortedKeys, .withoutEscapingSlashes]
        print(String(decoding: try encoder.encode(value), as: UTF8.self))
    }

    private static func writeError(_ message: String) {
        FileHandle.standardError.write(Data(message.utf8))
    }
}
