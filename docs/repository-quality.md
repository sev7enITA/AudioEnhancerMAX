# Repository quality

The README badges point to evidence for the public source repository. The CI and assessment badges show the latest push run on `main`. CI runs the core and frontend regressions on Ubuntu. Store builds, direct betas and device qualification have their own release evidence.

| Signal | Evidence | Scope |
| --- | --- | --- |
| CI | [GitHub Actions CI](https://github.com/sev7enITA/AudioEnhancerMAX/actions/workflows/ci.yml) | Python compilation, typed-schema smoke check, public-site and interface policies, Python regressions, and Node frontend state tests |
| Repository assessment | [Assessment runs](https://github.com/sev7enITA/AudioEnhancerMAX/actions/workflows/repository-assessment.yml) | Homepage structure, local documentation targets, evidence links, release channel rows and issue template label defaults |
| Quality gate | [SonarCloud](https://sonarcloud.io/dashboard?id=sev7enITA_AudioEnhancerMAX) | Static analysis of the revision displayed by SonarCloud and the rules configured for that gate |

SonarCloud can lag GitHub. Check the analysis revision before using the badge to assess a change. The gate can pass with existing findings and duplication. CI runs regression tests, and its badge gives no coverage percentage. Consult the release notes for signing, notarization, device, and distribution evidence.

## Reproduce the repository checks

From the repository root, use Python 3.11 and Node 22 to match CI.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --only-binary=:all: --require-hashes -r .github/requirements-ci.lock
python -m compileall -q app
python -m pytest -q
node --test tests/test_review_state.cjs tests/test_music_assistant_state.cjs
python scripts/assess_repository_docs.py
```

The documentation assessment runs offline. On release updates, separately verify the store versions, GitHub release assets, checksum links and platform availability. Open [GitHub Latest](https://github.com/sev7enITA/AudioEnhancerMAX/releases/latest) and confirm that it points to the current public release. Keep direct beta installers marked as pre-releases. Use the README download table as the GitHub reference and keep the Wiki pointed at that table. Update the channel checks when channel names or destination types change.

## Issue and pull request labels

Use a type label such as `bug`, `enhancement`, or `documentation` and add a component or platform label when the affected surface is known.

| Label | Use when |
| --- | --- |
| `area: ci` | Tests, GitHub Actions, or repository assessment |
| `area: release` | Packaging, distribution, or release metadata |
| `area: worker` | Standalone Android compute worker, LAN discovery, or pairing with a worker |
| `platform: macos` | Mac application or macOS integration |
| `platform: ios` | iPhone or iPad Companion |
| `platform: android` | Android Companion or Android worker app |
| `platform: linux` | Linux source runs and desktop pilot |

Include the version, build and installation channel in product bug reports. Use the documentation template for stale download links and Wiki corrections.
