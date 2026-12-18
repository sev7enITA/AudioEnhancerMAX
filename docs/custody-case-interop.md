# Verified custody case projection

Export a JSON-LD projection from the native custody case command. The source case stays in place. The command verifies the F01 receipts, audio bytes, event chain and signed checkpoints as one locked snapshot before it emits a result.

```sh
/Applications/AudioEnhancerMAX.app/Contents/MacOS/aem-custody-case export-jsonld "Case.aemcustodycase" \
   --expect-signer EXPECTED_KEY_SHA256 --expect-checkpoint EXPECTED_LATEST_CHECKPOINT_SHA256 > Case.jsonld
```

Obtain the expected key and checkpoint hashes separately before using the pin options. Omitted pins leave the corresponding trust fields unconfirmed. The projection lists audio and receipt hashes, event sequence and local time basis, checkpoint hashes and separate source-signer trust. It omits filenames, paths and audio bytes.

## Review a case update

Select one case in Finder and choose **Quick Actions → Audio Custody Case**. Enter the previously recorded checkpoint and the expected latest checkpoint and case key from an independent handover. **Verify Case** reports how many checkpoints and acquisitions were added since the earlier checkpoint. The signed checkpoint chain and audio stay in the case.

```sh
/Applications/AudioEnhancerMAX.app/Contents/MacOS/aem-custody-case compare-checkpoints "Case.aemcustodycase" \
   --expect-signer EXPECTED_KEY_SHA256 --expect-checkpoint EXPECTED_LATEST_CHECKPOINT_SHA256 \
   --from-checkpoint PREVIOUSLY_VERIFIED_CHECKPOINT_SHA256
```

The JSON result includes the verified case summary, the appended checkpoint hashes and the new acquisitions with audio and receipt hashes. Comparing a checkpoint with itself returns zero additions. A signer mismatch, a stale latest checkpoint or an earlier checkpoint absent from the verified chain stops the comparison.

The development receiving kit bundles signed Apple silicon and Intel command-line helpers with a synthetic F01 receipt and F02 case update. Check the ZIP against its separately delivered checksum and run `bash rehearse.sh` on the receiving Mac. Read the recorded architecture, signer and checkpoint outcomes. For an actual case handover, use the pins obtained directly from the sender and your own earlier checkpoint record. Exercise Finder Quick Actions and Quick Look separately with the installed Mac Direct app.

## Validate the CASE projection

The current export declares projection version 2 and CASE 1.5.0. Its
content, file-size and hash records have deterministic identifiers. Use the
CASE project’s offline validator (`case-utils==0.18.0`) and this repository’s additional
[custody profile](schemas/custody-case-projection-v2.ttl):

```sh
case_validate --built-version case-1.5.0 \
  --ontology-graph docs/schemas/custody-case-projection-v2.ttl Case.jsonld
```

The [version 1 profile](schemas/custody-case-projection-v1.ttl) is available
for earlier pilot projections. Retain the original signed case as authoritative evidence and compare the latest checkpoint hash when receiving a projection. Recipient-tool acceptance in Autopsy and OpenRelik remains a separate pilot.

[CASE ontology design](https://caseontology.org/resources/case_design_document.html)
