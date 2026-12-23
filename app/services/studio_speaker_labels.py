"""Consolidate repeated diarization labels within one audio interval."""

from itertools import combinations

import numpy as np

from app.services.studio_speaker_models import RATE

MIN_CLEAN_SECONDS = 0.65
MAX_CLEAN_SECONDS = 10
JOIN_COSINE = 0.62
MEMBER_COSINE = 0.50


def reconcile(samples, ranges, models):
    labels = sorted({speaker for _, _, active in ranges for speaker in active})
    groups = {speaker: {speaker} for speaker in labels}
    mapping = {speaker: speaker for speaker in labels}
    clean = {speaker: [] for speaker in labels}
    coactive = set()
    for start, end, active in ranges:
        if len(active) == 1:
            clean[active[0]].append(samples[start:end])
        coactive.update(combinations(active, 2))

    vectors = {}
    evidence = {}
    for speaker, parts in clean.items():
        seconds = sum(map(len, parts)) / RATE
        evidence[speaker] = round(seconds, 4)
        if seconds >= MIN_CLEAN_SECONDS:
            probe = np.concatenate(parts)[:MAX_CLEAN_SECONDS * RATE]
            vector = models.embed(probe, minimum_seconds=MIN_CLEAN_SECONDS)
            if vector is not None:
                vectors[speaker] = vector

    scores = {(a, b): float(vectors[a] @ vectors[b]) for a, b in combinations(vectors, 2)}
    decisions = []
    for (a, b), score in sorted(scores.items(), key=lambda item: (-item[1], item[0])):
        if score < JOIN_COSINE:
            break
        left, right = mapping[a], mapping[b]
        if left == right:
            continue
        cross = [tuple(sorted((i, j))) for i in groups[left] for j in groups[right]]
        weakest = min(scores[pair] for pair in cross)
        decision = {"candidate": [a, b], "cosine": round(score, 4),
                    "lowest_member_cosine": round(weakest, 4)}
        if any(pair in coactive for pair in cross):
            decisions.append({**decision, "status": "blocked-coactivity"})
            continue
        if weakest < MEMBER_COSINE:
            decisions.append({**decision, "status": "blocked-member-disagreement"})
            continue
        keep, drop = sorted((left, right), key=lambda label: (-sum(evidence[s] for s in groups[label]), label))
        moved = sorted(groups[drop])
        groups[keep].update(groups.pop(drop))
        for speaker in moved:
            mapping[speaker] = keep
        decisions.append({**decision, "status": "merged", "absorbed_labels": moved, "kept_label": keep})

    combined = []
    for start, end, active in ranges:
        resolved = sorted(mapping[speaker] for speaker in active)
        if combined and combined[-1][2] == resolved:
            combined[-1] = (combined[-1][0], end, resolved)
        else:
            combined.append((start, end, resolved))
    return combined, {
        "method": "solo-evidence-constrained-cosine-v1",
        "scope": "within-analysis",
        "join_cosine": JOIN_COSINE, "minimum_member_cosine": MEMBER_COSINE,
        "minimum_clean_seconds": MIN_CLEAN_SECONDS, "maximum_clean_seconds": MAX_CLEAN_SECONDS,
        "coactivity_veto": True,
        "labels": [{"raw": s, "resolved": mapping[s], "clean_s": evidence[s], "embedded": s in vectors} for s in labels],
        "decisions": decisions,
    }
