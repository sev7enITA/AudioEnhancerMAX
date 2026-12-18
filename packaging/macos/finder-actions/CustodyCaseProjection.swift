import Foundation

/// A path-free CASE/UCO projection from the single verified, locked case snapshot.
enum CustodyCaseProjection {
    private static let context = [
        "case-investigation": "https://ontology.caseontology.org/case/investigation/",
        "uco-core": "https://ontology.unifiedcyberontology.org/uco/core/",
        "uco-action": "https://ontology.unifiedcyberontology.org/uco/action/",
        "uco-observable": "https://ontology.unifiedcyberontology.org/uco/observable/",
        "uco-types": "https://ontology.unifiedcyberontology.org/uco/types/",
        "uco-vocabulary": "https://ontology.unifiedcyberontology.org/uco/vocabulary/",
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
            let itemID = base + ":" + item.acquisitionID.uuidString.lowercased()
            let audioID = itemID + ":audio"
            let receiptID = itemID + ":receipt"
            let admissionID = itemID + ":admission"
            objectIDs.append(contentsOf: [audioID, receiptID, admissionID].map { ["@id": $0] })
            var admission: [String: Any] = [
                    "@id": admissionID,
                    "@type": "case-investigation:InvestigativeAction",
                    "uco-core:name": "Verified audio admitted to custody case",
                    "uco-action:startTime": literal("xsd:dateTime", item.recordedAt),
                    "uco-action:object": [["@id": receiptID]],
                    "uco-action:result": [["@id": audioID]],
                    "aem:ordinal": item.ordinal,
                    "aem:clockBasis": "local-system-clock",
                    "aem:checkpointSHA256": literal("xsd:hexBinary", record.checkpointSHA256),
                    "aem:sourceSignerSHA256": literal("xsd:hexBinary", item.sourceSignerSHA256)
            ]
            if let previousAdmission, let previousDigest = item.previousSHA256 {
                admission["aem:previousAdmission"] = ["@id": previousAdmission]
                admission["aem:previousEventSHA256"] = literal("xsd:hexBinary", previousDigest)
            }
            objects.append(contentsOf: [
                file(audioID, digest: item.audio.sha256, bytes: item.audio.bytes),
                file(receiptID, digest: item.receiptSHA256, bytes: nil),
                admission
            ])
            previousAdmission = admissionID
        }
        let bundle: [String: Any] = [
            "@id": base,
            "@type": "uco-core:Bundle",
            "uco-core:object": objectIDs,
            "aem:projectionVersion": "1",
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

    private static func file(_ id: String, digest: String, bytes: Int64?) -> [String: Any] {
        var facets: [[String: Any]] = [[
            "@type": "uco-observable:ContentDataFacet",
            "uco-observable:hash": [[
                "@type": "uco-types:Hash",
                "uco-types:hashMethod": literal("uco-vocabulary:HashNameVocab", "SHA256"),
                "uco-types:hashValue": literal("xsd:hexBinary", digest)
            ]]
        ]]
        if let bytes {
            facets.append([
                "@type": "uco-observable:FileFacet",
                "uco-observable:sizeInBytes": literal("xsd:long", bytes)
            ])
        }
        return ["@id": id, "@type": "uco-observable:File", "uco-core:hasFacet": facets]
    }

    private static func literal(_ type: String, _ value: Any) -> [String: Any] {
        ["@type": type, "@value": value]
    }
}
