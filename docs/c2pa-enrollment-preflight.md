# C2PA public enrollment preflight

After the organization obtains a candidate C2PA certificate, inspect its public
PEM chain against the public certificate signing request before configuring
Studio to use it. Order the certificates with the leaf first. Obtain the
terminal certificate fingerprint independently if the issuing authority
supplies a pinned chain.

```sh
/Applications/AudioEnhancerMAX.app/Contents/MacOS/AudioEnhancerMAX --c2pa-preflight \
  --request Product.csr.pem --chain Signing-chain.pem \
  --expect-anchor '<independently obtained terminal certificate SHA-256>'
```

The check compares CSR and leaf public keys, validates the CSR signature and
ordered issuer signatures, and reports the certificate validity period
against the Mac clock. It checks the P-256 leaf, claim signing EKU and signing
key usage. The JSON includes SHA-256 for the public inputs and the observed
terminal certificate, independent pin status, and a field for subject
comparison with the CSR. A failed check exits with status 1.

Only the public inputs are read. Separate organizational review establishes
the connection to a legal entity and the authorized signing roles. A separate
C2PA validation checks a delivered manifest and its applicable trust list.
Revocation and trusted timestamp checks remain outside this enrollment
preflight. The CLI leaves installed credentials and signing settings untouched.

[C2PA Content Credentials specification](https://spec.c2pa.org/specifications/specifications/2.5/specs/ContentCredentials.html)
