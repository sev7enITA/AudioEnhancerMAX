# Acoustic similarity in Studio

In Studio, import two media files, open **Assets → Compare sources**, and choose
a reference and candidate. The comparison uses the first 30 seconds of each
asset's prepared audio, mixed to mono and sampled at 16 kHz. It measures
similarity in 24 spectral bands with 20 ms alignment steps and searches offsets
within 1.5 seconds. The candidate offset is positive when the candidate lags
the reference.

The report records original file SHA-256 values separately from the acoustic
score. Review the aligned interval and listen before confirming a candidate.
Short passages, silence, steady sounds, or too little shared informative audio
can produce an abstention. Scores below the threshold only describe the
tested prefix and offset range. A score of 0.90 is the initial pilot threshold.
Collection-wide precision and recall need an independent corpus.

Studio keeps the comparison in memory. An explicit download produces an
unsigned report with the saved revision, source and prepared-media digests,
method, overlap, score, and review status. The report excludes audio,
fingerprint feature vectors, transcripts, filenames and filesystem paths.
No timeline edit or approval is made when the comparison runs.
