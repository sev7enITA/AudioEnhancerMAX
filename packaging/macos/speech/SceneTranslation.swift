import Foundation
#if canImport(Translation)
import Translation
#endif

private struct TranslationInput: Decodable {
    let source: String
    let target: String
    let lines: [String]
}

@main
struct SceneTranslation {
    static func main() async {
        #if canImport(Translation)
        if #available(macOS 26, *) {
            if CommandLine.arguments == [CommandLine.arguments[0], "--available"] { return }
            do {
                guard CommandLine.arguments.count == 2 else { exit(2) }
                let path = URL(fileURLWithPath: CommandLine.arguments[1])
                let request = try JSONDecoder().decode(TranslationInput.self, from: Data(contentsOf: path))
                let source = Locale.Language(identifier: request.source)
                let target = Locale.Language(identifier: request.target)
                guard request.lines.count <= 312,
                      request.lines.allSatisfy({ !$0.isEmpty && $0.count <= 2000 }) else { exit(2) }
                let session = TranslationSession(installedSource: source, target: target)
                guard await session.isReady else { exit(3) }
                var translated: [String] = []
                for line in request.lines {
                    translated.append(try await session.translate(line).targetText)
                }
                FileHandle.standardOutput.write(try JSONEncoder().encode(translated))
                return
            } catch {
                exit(4)
            }
        }
        #endif
        exit(3)
    }
}
