# Reviewer handoff preflight

In Studio, open **Export → Project package → Check reviewer handoff** before
sharing a consolidated project. Studio checks every Dialogue source the
package would carry. This includes muted clips and preserved takes that
currently appear in no clip.

The report records the saved revision and document hash, the source and
prepared-media hashes, any bound licence reference fingerprint and the
operator-declared scope. It includes the saved Studio review status separately.
Missing licence evidence, scope other than distribution, or missing or altered
media produces a hold. When the report reads **Ready for rights review**, it
means the declarations and local media checks are present. The operator still
confirms rights for the intended recipient and intended use.

The check makes no transfer, approval, or legal determination, and the report
is unsigned. Studio's **Consolidate project** remains the working package
export. It includes media and scripts, so review the actual package contents
before handing it off. The receiving reviewer records their own decision on
the received revision.

## Prepare a signed delivery

Once the package check clears, enter an intended recipient reference and a
reference to documented authorization. Confirm that you reviewed the complete
project contents for that recipient, then choose **Prepare signed handoff**.
Download the reviewer ZIP and its signed receipt together. The ZIP is a
working Studio project and can carry original audio, Dialogue scripts, voice
declarations and unused takes.

The receipt binds the entire ZIP, the saved Studio revision, the local
preflight and two reference fingerprints. It records the operator’s
disclosure declaration. The recipient can compare the signing key fingerprint
against an independent channel and verify the exact ZIP locally:

```sh
/Applications/AudioEnhancerMAX.app/Contents/MacOS/AudioEnhancerMAX \
  --verify-studio-handoff receipt.json project.zip --expect-signer EXPECTED_SHA256
```

With a matching ZIP and key fingerprint, reopen the project in Studio to
record the receiving reviewer’s independent decision.
