"""Decision-logic tests for staged lost-label shade trials."""
import math

from domain.trials import (
    Candidate,
    Grade,
    Reading,
    Retained,
    evaluate,
    mismatches,
    probabilities,
)


GRADES = [
    Grade("EXPOSURE-1", 1, 60),
    Grade("EXPOSURE-2", 2, 90),
    Grade("EXPOSURE-3", 3, 120),
]
BANDS = {
    "SHADE-WOOD-1": {"EXPOSURE-1": (36, 44), "EXPOSURE-2": (74, 88), "EXPOSURE-3": (118, 140)},
    "SHADE-WOOD-2": {"EXPOSURE-1": (30, 38), "EXPOSURE-2": (62, 76), "EXPOSURE-3": (100, 122)},
    "SHADE-WOOD-3": {"EXPOSURE-1": (42, 51), "EXPOSURE-2": (86, 101), "EXPOSURE-3": (136, 160)},
}
OCCURRENCES = {"SHADE-WOOD-1": 45, "SHADE-WOOD-2": 12, "SHADE-WOOD-3": 3}


def candidates():
    return [
        Candidate(lot, OCCURRENCES[lot], tuple(
            Retained(grade, low, high, 8) for grade, (low, high) in bands.items()
        ))
        for lot, bands in BANDS.items()
    ]


def test_common_lot_is_recognised_without_exhausting_the_trial():
    lots = candidates()
    verdict = evaluate(lots, GRADES, [Reading("EXPOSURE-1", 40), Reading("EXPOSURE-2", 80)], 360)
    assert verdict.status == "identified"
    assert verdict.identified_lot == "SHADE-WOOD-1"
    assert verdict.consumed_seconds == 150


def test_one_possible_misread_still_allows_recognition():
    lots = candidates()
    readings = [Reading("EXPOSURE-1", 40), Reading("EXPOSURE-2", 67), Reading("EXPOSURE-3", 130)]
    verdict = evaluate(lots, GRADES, readings, 360)
    assert verdict.status == "identified"
    assert verdict.identified_lot == "SHADE-WOOD-1"


def test_two_contradicted_readings_rule_a_lot_out():
    lot = candidates()[0]
    assert mismatches(lot, [Reading("EXPOSURE-1", 40), Reading("EXPOSURE-2", 30)]) == 1
    assert mismatches(lot, [Reading("EXPOSURE-1", 40), Reading("EXPOSURE-2", 30), Reading("EXPOSURE-3", 5)]) == 2


def test_no_plausible_lot_hands_off_to_manual():
    lots = candidates()
    # Both readings sit outside every lot's band, so each lot collects two misses.
    readings = [Reading("EXPOSURE-1", 5), Reading("EXPOSURE-2", 50)]
    verdict = evaluate(lots, GRADES, readings, 360)
    assert verdict.status == "manual"
    assert verdict.reason == "no_plausible_lot"
    assert verdict.next_grade is None


def test_rare_lot_still_gets_a_next_grade_instead_of_a_guess():
    lots = candidates()
    verdict = evaluate(lots, GRADES, [Reading("EXPOSURE-1", 47)], 360)
    assert verdict.status == "open"
    assert verdict.next_grade is not None
    assert verdict.next_grade["grade_code"] != "EXPOSURE-1"  # prefer an untried grade


def test_common_lot_dominates_the_posterior():
    lots = candidates()
    weights = probabilities(lots, [Reading("EXPOSURE-1", 40)])
    scores = dict(zip((lot.lot_code for lot in lots), weights, strict=True))
    assert scores["SHADE-WOOD-1"] > scores["SHADE-WOOD-3"]


def test_rounds_are_capped_when_time_runs_out():
    lots = candidates()
    readings = [
        Reading("EXPOSURE-1", 40, f"r{index}") for index in range(6)
    ]
    verdict = evaluate(lots, GRADES, readings, 360)
    # 6 low grades = 360 seconds; every reading is still explainable by the
    # common lot, so the trial reports it identified rather than over-time.
    assert verdict.consumed_seconds == 360
    assert verdict.remaining_seconds == 0
    assert verdict.status == "identified"


def test_over_budget_without_recognition_hands_to_manual():
    lots = candidates()
    # Six low-grade readings land inside two overlapping lots, so neither is
    # singled out, and the accumulated 360s blows a 300s budget.
    readings = [Reading("EXPOSURE-1", 43) for _ in range(6)]
    verdict = evaluate(lots, GRADES, readings, 300)
    assert verdict.consumed_seconds > 300
    assert verdict.status == "manual"
    assert verdict.reason == "time_budget_exhausted"


def test_probabilities_are_a_distribution():
    lots = candidates()
    weights = probabilities(lots, [Reading("EXPOSURE-1", 44), Reading("EXPOSURE-2", 85)])
    assert math.isclose(sum(weights), 1.0, rel_tol=1e-9)
