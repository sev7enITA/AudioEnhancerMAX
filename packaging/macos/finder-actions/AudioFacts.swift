import AVFoundation
import CryptoKit
import Foundation
import UniformTypeIdentifiers

enum AudioFacts {
    struct Inspection: Encodable {
        let filename: String
        let format: String
        let bytes: Int
        let durationSeconds: Double
        let sampleRateHz: Double
        let channels: UInt32
    }

    private struct FileState: Equatable {
        let bytes: Int
        let modifiedAt: Date
    }

    static func requireLocalAudio(_ url: URL) throws {
        guard url.isFileURL,
              !url.pathExtension.isEmpty,
              let type = UTType(filenameExtension: url.pathExtension),
              type.conforms(to: .audio) else {
            throw CocoaError(.fileReadUnsupportedScheme, userInfo: [
                NSLocalizedDescriptionKey: "Select one local audio file."
            ])
        }
        let values = try url.resourceValues(forKeys: [
            .isRegularFileKey, .isSymbolicLinkKey,
            .isUbiquitousItemKey, .ubiquitousItemDownloadingStatusKey,
        ])
        if values.isUbiquitousItem == true,
           values.ubiquitousItemDownloadingStatus != .current,
           values.ubiquitousItemDownloadingStatus != .downloaded {
            throw CocoaError(.fileReadNoSuchFile, userInfo: [
                NSLocalizedDescriptionKey: "This audio file is not available locally."
            ])
        }
        guard values.isRegularFile == true, values.isSymbolicLink != true else {
            throw CocoaError(.fileReadUnsupportedScheme, userInfo: [
                NSLocalizedDescriptionKey: "Select an audio file stored on this Mac."
            ])
        }
    }

    private static func state(of url: URL) throws -> FileState {
        try requireLocalAudio(url)
        let values = try url.resourceValues(forKeys: [.fileSizeKey, .contentModificationDateKey])
        guard let size = values.fileSize, let modified = values.contentModificationDate else {
            throw CocoaError(.fileReadUnknown, userInfo: [
                NSLocalizedDescriptionKey: "Select an audio file stored on this Mac."
            ])
        }
        return FileState(bytes: size, modifiedAt: modified)
    }

    static func fingerprint(_ url: URL) throws -> String {
        let before = try state(of: url)
        let file = try FileHandle(forReadingFrom: url)
        defer { try? file.close() }
        var hash = SHA256()
        var bytes = 0
        while let chunk = try file.read(upToCount: 1024 * 1024), !chunk.isEmpty {
            try Task.checkCancellation()
            hash.update(data: chunk)
            bytes += chunk.count
            if bytes > before.bytes { break }
        }
        // Recreate the URL to discard cached resource metadata.
        guard bytes == before.bytes, try state(of: URL(fileURLWithPath: url.path)) == before else {
            throw CocoaError(.fileReadUnknown, userInfo: [
                NSLocalizedDescriptionKey: "The file changed while it was being read. Try again after saving it."
            ])
        }
        return hash.finalize().map { String(format: "%02x", $0) }.joined()
    }

    static func inspect(_ url: URL) throws -> Inspection {
        let fileState = try state(of: url)
        let file = try AVAudioFile(forReading: url)
        let format = file.fileFormat
        guard format.sampleRate.isFinite, format.sampleRate > 0 else {
            throw CocoaError(.fileReadCorruptFile)
        }
        return Inspection(
            filename: url.lastPathComponent,
            format: url.pathExtension.uppercased(),
            bytes: fileState.bytes,
            durationSeconds: Double(file.length) / format.sampleRate,
            sampleRateHz: format.sampleRate,
            channels: format.channelCount
        )
    }
}
