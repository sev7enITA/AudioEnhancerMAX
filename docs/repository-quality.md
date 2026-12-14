# Repository quality

The README badges point to evidence for the public source repository. The CI and assessment badges show the latest push run on `main`. CI runs the core and frontend regressions on Ubuntu. Store builds, direct betas and device qualification have their own release evidence.

| Signal | Evidence | Scope |
| --- | --- | --- |
| CI | [GitHub Actions CI](https://github.com/sev7enITA/AudioEnhancerMAX/actions/workflows/ci.yml) | Python compilation, typed-schema smoke check, public-site and interface policies, Python regressions, and all tracked Node test suites in `tests/` |
| Repository assessment | [Assessment runs](https://github.com/sev7enITA/AudioEnhancerMAX/actions/workflows/repository-assessment.yml) | Homepage structure, local documentation targets, evidence links, release channel rows and issue template label defaults |
| Quality gate | [SonarCloud](https://sonarcloud.io/dashboard?id=sev7enITA_AudioEnhancerMAX) | Static analysis of the revision displayed by SonarCloud and the configured new-code thresholds for reliability, security, maintainability, duplication and hotspot review |
| Source ratings and duplicated lines | [SonarQube Cloud dashboard](https://sonarcloud.io/dashboard?id=sev7enITA_AudioEnhancerMAX) | Reliability, security, maintainability and duplicate-line density for the full analyzed source snapshot |
| Python coverage | [CI run summaries](https://github.com/sev7enITA/AudioEnhancerMAX/actions/workflows/ci.yml?query=branch%3Amain+event%3Apush) | Statement and branch coverage from pytest for `app/` and `desktop/` on Ubuntu. The percentage shown combines statements and branches. |

Check the SonarQube analysis revision against GitHub before interpreting a badge. A passing gate can coexist with older findings and duplication. Follow the CI run summary for coverage at its exact commit. The current SonarQube gate does not include that CI coverage measure. Consult the release notes for signing, notarization, device and distribution evidence.

### External assurance

| Measure | What it would show | Status and next evidence |
| --- | --- | --- |
| [OpenSSF Best Practices](https://openssf.org/projects/best-practices-badge/) | Public, evidence-linked project self-assessment | Start with Passing. Link CI, license and contribution guidance, and document a vulnerability reporting channel and dependency maintenance process. Consider Silver after reviewing its additional criteria. |
| [OpenSSF Scorecard](https://github.com/ossf/scorecard) | Automated score for repository practices such as branch protection, workflow permissions and dependency updates | The public API returned no assessment for this repository on 14 December 2026. Run Scorecard and review individual checks before publishing a score badge. |
| [SLSA build provenance](https://slsa.dev/spec/v1.2/levels) | A traceable build origin for a specific artifact and digest | Start with [GitHub artifact attestations](https://docs.github.com/en/actions/how-tos/secure-your-work/use-artifact-attestations) for assets actually built by a release workflow. Publish verification commands per artifact. Mac notarization and store channel records remain separate evidence. |

The most useful measurements to track over time are Python statement and branch coverage, findings on new code, and the share of release assets with verified provenance. Publish a badge after its underlying evidence is available at a public URL.

## Reproduce the repository checks

From the repository root on Ubuntu x64, use Python 3.11 and Node 22 to match CI and its wheel lock.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --only-binary=:all: --require-hashes -r .github/requirements-ci.lock
python -m compileall -q app
python -m coverage run --branch --source=app,desktop -m pytest -q
python -m coverage report --skip-empty
node --test tests/*.cjs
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
