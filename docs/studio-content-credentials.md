# Studio WAV with Content Credentials

Render the current saved Studio revision as WAV. Choose **Sign WAV locally** to create a separate signed copy and a validation report. Signing checks the unsigned WAV and its processing report against the render job, then verifies that signing preserved every PCM sample.

The C2PA manifest records creation and placement of prepared PCM components. The app-specific assertion maps timeline intervals whose sources have Studio evidence for synthesized speech or generated effects. It identifies whether that evidence comes from a local Studio receipt or an imported project declaration. For revisions with visible captions it includes the digest of the corresponding WebVTT bytes.

The manifest uses a generic title and keeps project names, imported filenames, scripts and caption text in the local project. Anyone receiving the signed copy can see its declared generated interval timings. The map describes known Studio sources. It leaves the origin of other regions open.

The direct Mac build uses a configured local P-256 identity. Studio signing performs local verification and leaves trusted timestamp status separate. Review voices, usage rights and source disclosure before sharing a signed copy.

[C2PA Content Credentials specification](https://spec.c2pa.org/specifications/specifications/2.5/specs/ContentCredentials.html)
