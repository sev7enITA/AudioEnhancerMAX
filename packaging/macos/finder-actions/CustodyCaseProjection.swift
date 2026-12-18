import CryptoKit
import Foundation

/// A path-free CASE/UCO projection from the single verified, locked case snapshot.
enum CustodyCaseProjection {
    private static let context = [
        "case-investigation": "https://ontology.caseontology.org/case/investigation/",
        "uco-core": "https://ontology.unifiedcyberontology.org/uco/core/",
        "uco-action": "https://ontology.unifiedcyberontology.org/uco/action/",
        "uco-observable": "https://ontology.unifiedcyberontology.org/uco/observable/",
        "uco-types": "https://ontology.unifiedcyberontology.org/uco/types/",
        "xsd": "http://www.w3.org/2001/XMLSchema#",
        "aem": "https://www.fabriziodegni.com/AudioEnhancerMAX/ontology/custody/"
    ]

    static func encode(_ snapshot: CustodyCase.VerifiedSnapshot) throws -> Data {
        let report = snapshot.report
        let base = "urn:aemax:case:" + report.caseID.uuidString.lowercased()
        var objects: [[String: Any]] = []
        var objectIDs: [[String: String]] = []
        var previousAdmission: String?
        for record in snapshot.admissions {
            let item = record.event
            let prefix = item.acquisitionID.uuidString.lowercased()
            let audioID = objectID(report.caseID, name: prefix + ":audio")
            let receiptID = objectID(report.caseID, name: prefix + ":receipt")
            let admissionID = admissionID(caseID: report.caseID, acquisitionID: item.acquisitionID)
            objectIDs.append(contentsOf: [audioID, receiptID, admissionID].map { ["@id": $0] })
            var admission: [String: Any] = [
                    "@id": admissionID,
                    "@type": "case-investigation:InvestigativeAction",
                    "uco-core:name": "Verified audio admitted to custody case",
                    "uco-action:startTime": literal("xsd:dateTime", item.recordedAt),
                    "uco-action:object": [["@id": receiptID]],
                    "uco-action:result": [["@id": audioID]],
                    "aem:ordinal": item.ordinal,
                    "aem:custodyEventReference": base + ":" + prefix + ":admission",
                    "aem:clockBasis": "local-system-clock",
                    "aem:checkpointSHA256": literal("xsd:hexBinary", record.checkpointSHA256),
                    "aem:sourceSignerSHA256": literal("xsd:hexBinary", item.sourceSignerSHA256)
            ]
            if let previousAdmission, let previousDigest = item.previousSHA256 {
                admission["aem:previousAdmission"] = ["@id": previousAdmission]
                admission["aem:previousEventSHA256"] = literal("xsd:hexBinary", previousDigest)
            }
            objects.append(contentsOf: [
                file(report.caseID, id: audioID, digest: item.audio.sha256, bytes: item.audio.bytes),
                file(report.caseID, id: receiptID, digest: item.receiptSHA256, bytes: nil),
                admission
            ])
            previousAdmission = admissionID
        }
        let bundle: [String: Any] = [
            "@id": base,
            "@type": "uco-core:Bundle",
            "uco-core:object": objectIDs,
            "aem:projectionVersion": "2",
            "aem:caseOntologyVersion": "1.5.0",
            "aem:latestCheckpointSHA256": literal("xsd:hexBinary", report.latestCheckpointSHA256),
            "aem:caseSignerSHA256": literal("xsd:hexBinary", report.caseSignerSHA256),
            "aem:caseSignerTrust": report.caseSignerTrust,
            "aem:checkpointPin": report.checkpointPin,
            "aem:sourceSignerTrust": report.sourceSignerTrust,
            "aem:verifiedSourceCount": report.sourcesVerified,
            "aem:verifiedCheckpointCount": report.checkpointsVerified
        ]
        return try JSONSerialization.data(withJSONObject: [
            "@context": context,
            "@graph": [bundle] + objects
        ], options: [.prettyPrinted, .sortedKeys, .withoutEscapingSlashes])
    }

    private static func file(_ namespace: UUID, id: String, digest: String, bytes: Int64?) -> [String: Any] {
        var facets: [[String: Any]] = [[
            "@id": objectID(namespace, name: id + ":content"),
            "@type": "uco-observable:ContentDataFacet",
            "uco-observable:hash": [[
                "@id": objectID(namespace, name: id + ":sha256"),
                "@type": "uco-types:Hash",
                "uco-types:hashMethod": "SHA256",
                "uco-types:hashValue": literal("xsd:hexBinary", digest)
            ]]
        ]]
        if let bytes {
            facets.append([
                "@id": objectID(namespace, name: id + ":file"),
                "@type": "uco-observable:FileFacet",
                "uco-observable:sizeInBytes": literal("xsd:integer", String(bytes))
            ])
        }
        return ["@id": id, "@type": "uco-observable:File", "uco-core:hasFacet": facets]
    }

    static func admissionID(caseID: UUID, acquisitionID: UUID) -> String {
        objectID(caseID, name: acquisitionID.uuidString.lowercased() + ":admission")
    }

    private static func objectID(_ namespace: UUID, name: String) -> String {
        // UUIDv5 names graph nodes deterministically. Evidence continues to use SHA-256.
        let namespaceBytes = withUnsafeBytes(of: namespace.uuid) { Data($0) }
        var bytes = Array(Insecure.SHA1.hash(data: namespaceBytes + Data(name.utf8)).prefix(16))
        bytes[6] = (bytes[6] & 0x0f) | 0x50
        bytes[8] = (bytes[8] & 0x3f) | 0x80
        let identifier = UUID(uuid: (
            bytes[0], bytes[1], bytes[2], bytes[3], bytes[4], bytes[5], bytes[6], bytes[7],
            bytes[8], bytes[9], bytes[10], bytes[11], bytes[12], bytes[13], bytes[14], bytes[15]
        ))
        return "urn:aemax:case-object:" + identifier.uuidString.lowercased()
    }

    private static func literal(_ type: String, _ value: Any) -> [String: Any] {
        ["@type": type, "@value": value]
    }
}
