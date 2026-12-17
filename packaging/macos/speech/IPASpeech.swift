import AVFoundation
import Foundation

private struct Span: Decodable {
    let start: Int
    let length: Int
    let ipa: String
}

private struct SpeechRequest: Decodable {
    let voice: String
    let text: String
    let ipa: [Span]
}

private enum SpeechFailure: LocalizedError {
    case request, range, voice, timeout, empty
    var errorDescription: String? {
        switch self {
        case .request: return "Invalid IPA speech request."
        case .range: return "An IPA span does not match the written text."
        case .voice: return "The selected compact speech voice is not installed."
        case .timeout: return "The system voice did not finish writing speech."
        case .empty: return "The system voice returned no audio."
        }
    }
}

private let compactVoices: Set<String> = [
    "com.apple.voice.compact.it-IT.Alice",
    "com.apple.voice.compact.en-US.Samantha",
    "com.apple.voice.compact.en-GB.Daniel",
]

private final class SpeechWriter: NSObject, AVSpeechSynthesizerDelegate {
    private let lock = NSLock()
    private let destination: URL
    private var file: AVAudioFile?
    private var error: Error?
    private var finished = false
    private var frames: AVAudioFramePosition = 0

    init(destination: URL) {
        self.destination = destination
    }

    var done: Bool {
        lock.withLock { finished || error != nil }
    }

    func write(_ buffer: AVAudioBuffer) {
        guard let pcm = buffer as? AVAudioPCMBuffer, pcm.frameLength > 0 else { return }
        lock.withLock {
            guard error == nil && !finished else { return }
            do {
                if file == nil {
                    file = try AVAudioFile(
                        forWriting: destination, settings: pcm.format.settings,
                        commonFormat: pcm.format.commonFormat, interleaved: pcm.format.isInterleaved
                    )
                }
                try file?.write(from: pcm)
                frames += AVAudioFramePosition(pcm.frameLength)
            } catch {
                self.error = error
            }
        }
    }

    func speechSynthesizer(_ synthesizer: AVSpeechSynthesizer, didFinish utterance: AVSpeechUtterance) {
        lock.withLock { finished = true }
    }

    func speechSynthesizer(_ synthesizer: AVSpeechSynthesizer, didCancel utterance: AVSpeechUtterance) {
        lock.withLock { error = SpeechFailure.timeout }
    }

    func close() throws {
        try lock.withLock {
            file = nil
            if let error { throw error }
            guard finished else { throw SpeechFailure.timeout }
            guard frames > 100 else { throw SpeechFailure.empty }
        }
    }
}

private func run() throws {
    let arguments = CommandLine.arguments
    if arguments.count == 2 && arguments[1] == "--voices" {
        let installed = AVSpeechSynthesisVoice.speechVoices().map(\.identifier).filter(compactVoices.contains)
        FileHandle.standardOutput.write(try JSONEncoder().encode(installed.sorted()))
        return
    }

    guard arguments.count == 3 else { throw SpeechFailure.request }
    let input = try Data(contentsOf: URL(fileURLWithPath: arguments[1]))
    let request = try JSONDecoder().decode(SpeechRequest.self, from: input)
    guard !request.text.isEmpty, request.text.utf16.count <= 4000 else { throw SpeechFailure.request }
    guard compactVoices.contains(request.voice),
          AVSpeechSynthesisVoice.speechVoices().contains(where: { $0.identifier == request.voice }),
          let voice = AVSpeechSynthesisVoice(identifier: request.voice) else { throw SpeechFailure.voice }

    let text = NSMutableAttributedString(string: request.text)
    let attribute = NSAttributedString.Key(AVSpeechSynthesisIPANotationAttribute)
    var end = 0
    for span in request.ipa {
        guard span.start >= end, span.start <= text.length, span.length > 0,
              span.length <= text.length - span.start, !span.ipa.isEmpty else { throw SpeechFailure.range }
        let range = NSRange(location: span.start, length: span.length)
        guard Range(range, in: request.text) != nil else { throw SpeechFailure.range }
        text.addAttribute(attribute, value: span.ipa, range: range)
        end = NSMaxRange(range)
    }

    let utterance = AVSpeechUtterance(attributedString: text)
    utterance.voice = voice
    utterance.rate = AVSpeechUtteranceDefaultSpeechRate
    let writer = SpeechWriter(destination: URL(fileURLWithPath: arguments[2]))
    let synth = AVSpeechSynthesizer()
    synth.delegate = writer
    synth.write(utterance, toBufferCallback: writer.write)

    let deadline = Date().addingTimeInterval(90)
    while !writer.done && Date() < deadline {
        _ = RunLoop.current.run(mode: .default, before: Date().addingTimeInterval(0.03))
    }
    try writer.close()
    withExtendedLifetime(synth) {}
}

do {
    try run()
} catch {
    let message = "\(error.localizedDescription)\n"
    FileHandle.standardError.write(Data(message.utf8))
    exit(1)
}
