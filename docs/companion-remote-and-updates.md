# Companion remote jobs and app updates

## Use a paired Mac for a job

In supported beta combinations, open **Connections & Edge Cluster** on a compatible direct Mac beta and pair the phone on the same trusted Wi-Fi. Confirm the pairing code on both devices or use the Mac pairing QR. Select the original audio or current mobile edit, then start **Voice EQ + level** or **Level only**. Companion can show job status, recover a pending job after interruption and retrieve the result and matching report. Access is scoped to the paired session's imports and jobs. **Stop and revoke** closes the session on the Mac.

Companion can also edit audio on the phone. Foreground **Worker** mode is a separate workflow through which a phone contributes Voice EQ processing to a Mac job. The official guide names Mac direct beta 4.1.6, build 4.1.10, for nearby pairing. Check your exact package before relying on remote jobs.

[Pairing and modes](https://www.fabriziodegni.com/AudioEnhancerMAX/companion.html#features) · [4.1.6 Mac beta notes](https://github.com/sev7enITA/AudioEnhancerMAX/releases/tag/v4.1.6-beta.1) · [4.1.17 gateway source](https://github.com/sev7enITA/AudioEnhancerMAX/blob/v4.1.17-beta.1/desktop/companion/gateway.py)

## Update by installation channel

| Package | Update path |
| --- | --- |
| Apple App Store editions | Use the App Store for the supported Mac, iPhone and iPad editions. |
| Direct Mac DMG | Use the published [download channels](../README.md#downloads), verify the checksum and follow the release installation notes. |
| Direct Android Companion beta | Download the signed APK and matching SHA-256 from the [release page](https://github.com/sev7enITA/AudioEnhancerMAX/releases/tag/v4.1.10-mobile-beta.1). Open the verified APK in Android Files and confirm installation. |
| Earlier iOS developer archive | The archived update workflow could check, verify and save a developer archive. Device installation requires Apple-authorized distribution or developer signing and provisioning. |

**Android in-app updates.** The **About → Updates** workflow was documented in [Companion 4.1.1 beta, Android build 18](https://github.com/sev7enITA/AudioEnhancerMAX/releases/tag/v4.1.1-mobile-beta.2). It checks signed release data, downloads and verifies an APK, and leaves installation to Android after the user saves and opens the file.

**Known limitation in Android 4.1.10 beta, build 24.** The published APK references the update verification key but lacks the required `assets/companion-update-public.pem` resource. The update client reads that asset before requesting the feed. On 12 December 2026 the public feed signature, APK SHA-256, size and signing certificate were verified separately. Use the direct APK procedure above for build 24.

[Build 24 release and checksum](https://github.com/sev7enITA/AudioEnhancerMAX/releases/tag/v4.1.10-mobile-beta.1) · [Update client at the release tag](https://github.com/sev7enITA/AudioEnhancerMAX/blob/v4.1.10-mobile-beta.1/android-worker/app/src/main/java/com/audioenhancermax/worker/CompanionUpdateClient.kt)

[Share test feedback](https://github.com/sev7enITA/AudioEnhancerMAX/issues/new?template=research_feedback.md) · [Report a reproducible bug](https://github.com/sev7enITA/AudioEnhancerMAX/issues/new?template=bug_report.md)
