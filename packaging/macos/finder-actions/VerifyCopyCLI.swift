import Foundation

@main
struct VerifyCopyCLI {
    static func main() {
        let args = Array(CommandLine.arguments.dropFirst())
        let expected = args.count == 3 && args[1] == "--expect-signer" ? args[2].lowercased() : nil
        guard args.count == 1 || expected?.range(of: #"^[a-f0-9]{64}$"#, options: .regularExpression) != nil,
              let folder = args.first, !folder.hasPrefix("--") else {
            FileHandle.standardError.write(Data("Usage: aem-verify-copy BUNDLE-DIRECTORY [--expect-signer SHA256]\n".utf8))
            exit(64)
        }
        do {
            let report = try VerifiedCopy.verify(URL(fileURLWithPath: folder, isDirectory: true), expectedSigner: expected)
            let encoder = JSONEncoder()
            encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
            print(String(decoding: try encoder.encode(report), as: UTF8.self))
        } catch {
            FileHandle.standardError.write(Data("Verification failed: \(error.localizedDescription)\n".utf8))
            exit(1)
        }
    }
}
