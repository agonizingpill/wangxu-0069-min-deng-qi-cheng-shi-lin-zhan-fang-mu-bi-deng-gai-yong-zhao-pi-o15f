"""Reclaim lost shade labels with staged, time-boxed trial illumination.

A trial shines a candidate lot's retained samples under successive exposure
grades and reads the resulting illuminance.  The model is deliberately
conservative: every reading may be a misread once.  A lot stays plausible
while at most one reading falls outside its retained bands for the shot
grades; only when exactly one lot stays plausible is the piece recognised.
"""
from __future__ import annotations

from dataclasses import dataclass
from math import exp, log
from typing import Iterable, Sequence

# One reading in eight may belong to a neighbouring band / be captured wrong.
MISREAD_RATE = 0.08
# Guard against floating point values landing a hair outside a documented band.
RANGE_TOLERANCE_LUX = 0.51
# An ambiguous trial is handed to a person when this little time is left.
MIN_REMAINING_SECONDS = 0


@dataclass(frozen=True)
class Grade:
    code: str
    ordinal: int
    duration_seconds: int


@dataclass(frozen=True)
class Retained:
    grade_code: str
    min_lux: float
    max_lux: float
    sample_count: int


@dataclass(frozen=True)
class Candidate:
    lot_code: str
    occurrences: int
    retained: tuple[Retained, ...]

    def band(self, grade_code: str) -> Retained | None:
        for sample in self.retained:
            if sample.grade_code == grade_code:
                return sample
        return None


@dataclass(frozen=True)
class Reading:
    grade_code: str
    lux: float
    client_ref: str = ""


@dataclass(frozen=True)
class Verdict:
    status: str
    reason: str | None
    identified_lot: str | None
    probabilities: dict[str, float]
    mismatches: dict[str, int]
    plausible: dict[str, bool]
    next_grade: dict | None
    consumed_seconds: int
    remaining_seconds: int


def mismatches(candidate: Candidate, readings: Sequence[Reading]) -> int:
    """Readings this lot cannot explain without assuming the reading was wrong."""
    count = 0
    for reading in readings:
        band = candidate.band(reading.grade_code)
        if band is None:
            count += 1
        elif not (band.min_lux - RANGE_TOLERANCE_LUX <= reading.lux
                  <= band.max_lux + RANGE_TOLERANCE_LUX):
            count += 1
    return count


def plausible(candidate: Candidate, readings: Sequence[Reading]) -> bool:
    """One possible misread is discounted; two unexplained readings rule a lot out."""
    return mismatches(candidate, readings) <= 1


def _coverage(band: Retained | None, lux: float) -> float:
    if band is None:
        return 0.0
    width = band.max_lux - band.min_lux
    if width <= 0:
        width = max(1.0, abs(band.min_lux) * 0.02)
    if lux < band.min_lux:
        distance = band.min_lux - lux
    elif lux > band.max_lux:
        distance = lux - band.max_lux
    else:
        return 1.0
    # Triangular spill keeps a slightly-outside reading supportive but weak.
    return max(0.0, 1.0 - distance / width)


def _likelihood(candidate: Candidate, reading: Reading) -> float:
    coverage = _coverage(candidate.band(reading.grade_code), reading.lux)
    return MISREAD_RATE + (1.0 - 2.0 * MISREAD_RATE) * coverage


def probabilities(candidates: Sequence[Candidate], readings: Sequence[Reading]) -> list[float]:
    """Posterior over lots, weighting by recorded occurrence frequency."""
    if not candidates:
        return []
    log_scores = []
    for candidate in candidates:
        # A lot with no recorded frequency stays possible; one occurrence is a
        # neutral pseudocount, never a prohibition.
        score = log(max(candidate.occurrences, 0) + 1.0)
        for reading in readings:
            score += log(_likelihood(candidate, reading))
        log_scores.append(score)
    top = max(log_scores)
    weights = [exp(value - top) for value in log_scores]
    total = sum(weights)
    return [weight / total for weight in weights]


def _entropy(weights: Sequence[float]) -> float:
    total = sum(weights)
    if total <= 0:
        return 0.0
    return -sum((w / total) * log(w / total) for w in weights if w > 0)


def consumed_seconds(grades: Iterable[Grade], readings: Sequence[Reading]) -> int:
    duration = {grade.code: grade.duration_seconds for grade in grades}
    return sum(duration.get(reading.grade_code, 0) for reading in readings)


def _segments(candidates: Sequence[Candidate], grade_code: str) -> list[tuple[float, float]]:
    edges = sorted({
        edge
        for candidate in candidates
        for sample in candidate.retained
        if sample.grade_code == grade_code
        for edge in (sample.min_lux, sample.max_lux)
    })
    return [(edges[index], edges[index + 1]) for index in range(len(edges) - 1)]


def _reading_distribution(
    candidates: Sequence[Candidate], weights: Sequence[float], grade_code: str,
    segments: Sequence[tuple[float, float]],
) -> list[float]:
    """Probability mass this next exposure would land in each illuminance segment."""
    if not segments:
        return []
    spread = 1.0 / len(segments)
    mass = [0.0] * len(segments)
    for candidate, weight in zip(candidates, weights, strict=True):
        band = candidate.band(grade_code)
        if band is None:
            # This lot left no sample at this grade: only a misread produces a value.
            for index in range(len(segments)):
                mass[index] += weight * MISREAD_RATE * spread
            continue
        width = band.max_lux - band.min_lux
        for index, (low, high) in enumerate(segments):
            if width <= 0:
                inside = 1.0 if low <= band.min_lux <= high else 0.0
            else:
                inside = max(0.0, min(high, band.max_lux) - max(low, band.min_lux)) / width
            mass[index] += weight * ((1.0 - MISREAD_RATE) * inside + MISREAD_RATE * spread)
    return mass


def expected_gain(
    candidates: Sequence[Candidate], readings: Sequence[Reading],
    grades: Sequence[Grade], grade: Grade, weights: Sequence[float],
) -> float:
    """Expected entropy reduction (in bits) from one more exposure at this grade."""
    segments = _segments(candidates, grade.code)
    if not segments or len(candidates) < 2:
        return 0.0
    mass = _reading_distribution(candidates, weights, grade.code, segments)
    if sum(mass) <= 0:
        return 0.0
    before = _entropy(weights)
    expected = 0.0
    for (low, high), share in zip(segments, mass, strict=True):
        if share <= 0:
            continue
        midpoint = (low + high) / 2.0
        after = probabilities(candidates, [*readings, Reading(grade.code, midpoint)])
        expected += share * _entropy(after)
    gain = before - expected
    return max(0.0, gain)


def recommend(
    candidates: Sequence[Candidate], grades: Sequence[Grade], readings: Sequence[Reading],
    weights: Sequence[float], remaining_seconds: int,
) -> dict | None:
    """Pick the next exposure grade by information per second of trial time."""
    best = None
    tried = {reading.grade_code for reading in readings}
    for grade in grades:
        if grade.duration_seconds > remaining_seconds:
            continue
        gain = expected_gain(candidates, readings, grades, grade, weights)
        rate = gain / grade.duration_seconds if grade.duration_seconds else gain
        candidate = {
            "grade_code": grade.code,
            "ordinal": grade.ordinal,
            "duration_seconds": grade.duration_seconds,
            "expected_information_gain": round(gain, 4),
            "gain_per_second": round(rate, 6),
            "already_tried": grade.code in tried,
            "retake": grade.code in tried,
        }
        # Try every distinct grade once before spending time on a retake; a fresh
        # grade carries new evidence, a retake only hardens an existing reading.
        key = (grade.code not in tried, rate, gain, -grade.ordinal)
        if best is None or key > best[0]:
            best = (key, candidate)
    return best[1] if best else None


def evaluate(
    candidates: Sequence[Candidate], grades: Sequence[Grade], readings: Sequence[Reading],
    budget_seconds: int,
) -> Verdict:
    """Derive the trial state purely from retained samples and observed readings."""
    consumed = consumed_seconds(grades, readings)
    remaining = budget_seconds - consumed
    weights = probabilities(candidates, readings)
    scores = {candidate.lot_code: weight for candidate, weight in zip(candidates, weights, strict=True)}
    misses = {candidate.lot_code: mismatches(candidate, readings) for candidate in candidates}
    open_lots = [candidate for candidate in candidates if misses[candidate.lot_code] <= 1]
    open_weights = [scores[candidate.lot_code] for candidate in open_lots]

    identified = None
    if readings and len(open_lots) == 1:
        only = open_lots[0]
        # At least one reading must genuinely support the lot; a lone catalog
        # entry contradicted by every reading is not a recognition.
        if misses[only.lot_code] < len(readings):
            identified = only.lot_code

    next_grade = None
    if identified is None and open_lots and remaining >= MIN_REMAINING_SECONDS:
        next_grade = recommend(open_lots, grades, readings, open_weights, remaining)

    reason = None
    if not candidates:
        status, reason = "manual", "no_catalogue_lot"
    elif identified is not None:
        status = "identified"
    elif not open_lots:
        # Discounting one misread per lot was not enough to keep any lot alive.
        status, reason = "manual", "no_plausible_lot"
    elif consumed > budget_seconds:
        status, reason = "manual", "time_budget_exhausted"
    elif next_grade is None:
        if remaining > 0 and all(
            expected_gain(candidates, readings, grades, grade, weights) <= 0.0
            for grade in grades if grade.duration_seconds <= remaining
        ):
            status, reason = "manual", "no_discriminating_sample"
        else:
            status, reason = "manual", "time_budget_exhausted"
    else:
        status = "open"

    return Verdict(
        status=status,
        reason=reason,
        identified_lot=identified,
        probabilities=scores,
        mismatches=misses,
        plausible={candidate.lot_code: misses[candidate.lot_code] <= 1 for candidate in candidates},
        next_grade=next_grade if status == "open" else None,
        consumed_seconds=consumed,
        remaining_seconds=max(0, remaining),
    )
