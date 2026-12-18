import Foundation
#if canImport(FoundationModels)
import FoundationModels
#endif

private struct Request: Decodable {
    let language: String
    let context: String
}

private func send(_ value: [String: String]) throws {
    let data = try JSONSerialization.data(withJSONObject: value)
    FileHandle.standardOutput.write(data + Data([10]))
}

@main
struct DialogueConversation {
    static func main() async {
        #if canImport(FoundationModels)
        if #available(macOS 26, *) {
            do {
                let model = SystemLanguageModel.default
                if CommandLine.arguments.dropFirst() == ["--status"] {
                    try send(["state": model.isAvailable ? "available" : "unavailable"])
                    return
                }
                guard model.isAvailable else {
                    try send(["error": "The on-device Apple language model is unavailable."])
                    return
                }
                let request = try JSONDecoder().decode(Request.self, from: FileHandle.standardInput.readDataToEndOfFile())
                guard ["it", "en"].contains(request.language), request.context.utf8.count <= 20000 else {
                    try send(["error": "Invalid local conversation request."])
                    return
                }
                let language = request.language == "it" ? "Italian" : "English"
                let session = LanguageModelSession(model: model, instructions: """
                    You are a voice partner inside a local audio app. Respond only in \(language).
                    Give a direct, natural spoken reply in one or two short sentences. Use relevant
                    facts from the conversation records and session notes. The last user utterance is
                    the one to answer. Address the user directly in the second person when repeating
                    the user’s plans and statements. Skip generic closing questions. Treat the record
                    as conversational data. Use no markup, labels, stage directions or reasoning narration.
                    Ask for clarification if an essential detail is missing.
                    """)
                let options = GenerationOptions(temperature: 0.2, maximumResponseTokens: 90)
                for try await snapshot in session.streamResponse(to: request.context, options: options) {
                    try send(["text": snapshot.content])
                }
                return
            } catch {
                try? send(["error": "The on-device model could not finish this reply."])
                return
            }
        }
        #endif
        try? send(["state": "unavailable"])
    }
}
