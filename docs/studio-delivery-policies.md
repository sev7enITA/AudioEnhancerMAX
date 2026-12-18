# Versioned Studio delivery policies

Project Studio Export offers the **WAV archive v1** policy alongside the standard export. A preflight checks that the current saved revision contains an audible timeline and that WAV is selected. Export enforces the same checks independently of the preflight button.

The candidate WAV is held privately while Studio verifies its top-level RIFF/WAVE structure, linear PCM format, 24-bit words, stereo, 48 kHz and absence of mix overload. A blocked candidate cannot be downloaded. A passing report embeds the policy version, policy SHA-256, observed rule results, revision and output SHA-256.

The separate minimized-delivery policy records validation of the WAV structure and silence at each selected frame. That proof is included in the shareable report. The internal report also binds the exact ranges and sources to the project revision.

The archive profile is an application technical policy. Use the existing loudness and subtitle checks for their respective workflows. The report records the specific archive checks and their results for the selected revision.
