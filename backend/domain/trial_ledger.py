"""Persistence and workflow for lost-label shade trials."""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from core.errors import DomainError
from domain.fixtures import Ref, fixture
from domain.trials import Candidate, Grade, Reading, Retained, evaluate


MAX_ROUNDS_PER_GRADE = 2
DEFAULT_BUDGET_SECONDS = 360


class TrialInput(BaseModel):
    piece_ref: Ref
    fixture_code: Ref


class ReadingInput(BaseModel):
    client_ref: str = Field(min_length=1, max_length=80)
    grade_code: Ref
    lux: float = Field(ge=0, le=100_000)
    observed_at: datetime


class LabelInput(BaseModel):
    label_ref: Ref


def _grades(conn) -> list[Grade]:
    rows = conn.execute(
        "SELECT code, ordinal, duration_seconds FROM shade_trial_grades ORDER BY ordinal"
    ).fetchall()
    return [Grade(row["code"], row["ordinal"], row["duration_seconds"]) for row in rows]


def _retained(conn) -> dict[str, tuple[Retained, ...]]:
    found: dict[str, tuple[Retained, ...]] = {}
    for row in conn.execute(
        "SELECT lot_code, grade_code, min_lux, max_lux, sample_count "
        "FROM shade_retained_samples ORDER BY grade_code"
    ).fetchall():
        found.setdefault(row["lot_code"], []).append(
            Retained(row["grade_code"], row["min_lux"], row["max_lux"], row["sample_count"])
        )
    return {lot: tuple(samples) for lot, samples in found.items()}


def _candidates(conn, physical) -> list[Candidate]:
    """Lots whose colour and mount grade could physically be this piece."""
    frequencies = {
        row["lot_code"]: row["occurrences"]
        for row in conn.execute("SELECT lot_code, occurrences FROM shade_lot_frequencies").fetchall()
    }
    retained = _retained(conn)
    rows = conn.execute(
        "SELECT code FROM shade_lots WHERE color_k=%s AND mount_grade=%s ORDER BY code",
        (physical["color_k"], physical["mount_grade"]),
    ).fetchall()
    candidates = [
        Candidate(row["code"], frequencies.get(row["code"], 0), retained.get(row["code"], ()))
        for row in rows
    ]
    return [candidate for candidate in candidates if candidate.retained]


def _readings(conn, session_id: int) -> list[Reading]:
    rows = conn.execute(
        "SELECT grade_code, lux, client_ref FROM shade_trial_readings "
        "WHERE session_id=%s ORDER BY observed_at, id",
        (session_id,),
    ).fetchall()
    return [Reading(row["grade_code"], row["lux"], row["client_ref"]) for row in rows]


def _session(conn, session_id: int):
    row = conn.execute("SELECT * FROM shade_trial_sessions WHERE id=%s", (session_id,)).fetchone()
    if row is None:
        raise DomainError(404, "Shade trial not found")
    return row


def _candidate_catalogue(conn, physical) -> list[Candidate]:
    # No matching lot at all is not an error: the trial opens and immediately
    # hands to manual with the no_catalogue_lot reason.
    return _candidates(conn, physical)


def _candidate_payload(candidates, verdict) -> list[dict]:
    ordered = sorted(
        candidates,
        key=lambda candidate: (verdict.probabilities.get(candidate.lot_code, 0.0), candidate.occurrences),
        reverse=True,
    )
    return [
        {
            "lot_code": candidate.lot_code,
            "occurrences": candidate.occurrences,
            "probability": round(verdict.probabilities.get(candidate.lot_code, 0.0), 4),
            "outside_readings": verdict.mismatches.get(candidate.lot_code, 0),
            "plausible": verdict.plausible.get(candidate.lot_code, False),
            "retained_ranges": {
                sample.grade_code: {
                    "min_lux": sample.min_lux,
                    "max_lux": sample.max_lux,
                    "sample_count": sample.sample_count,
                }
                for sample in candidate.retained
            },
        }
        for candidate in ordered
    ]


def session_view(conn, session_id: int) -> dict:
    session = _session(conn, session_id)
    physical = fixture(conn, session["fixture_code"])
    grades = _grades(conn)
    readings = _readings(conn, session_id)
    candidates = _candidates(conn, physical)
    verdict = evaluate(candidates, grades, readings, session["budget_seconds"])
    label = conn.execute(
        "SELECT * FROM shade_piece_labels WHERE session_id=%s", (session_id,)
    ).fetchone()
    return {
        "id": session["id"],
        "piece_ref": session["piece_ref"],
        "fixture_code": session["fixture_code"],
        "status": session["status"],
        "status_reason": session["status_reason"],
        "identified_lot": session["identified_lot"],
        "budget_seconds": session["budget_seconds"],
        "consumed_seconds": verdict.consumed_seconds,
        "remaining_seconds": verdict.remaining_seconds,
        "grades": [
            {"grade_code": grade.code, "ordinal": grade.ordinal, "duration_seconds": grade.duration_seconds}
            for grade in grades
        ],
        "readings": [
            {"client_ref": reading.client_ref, "grade_code": reading.grade_code, "lux": reading.lux}
            for reading in readings
        ],
        "candidates": _candidate_payload(candidates, verdict),
        "next_grade": verdict.next_grade,
        "label": label,
    }


def open_trial(conn, body: TrialInput) -> dict:
    physical = fixture(conn, body.fixture_code)
    if conn.execute(
        "SELECT 1 FROM shade_trial_sessions WHERE piece_ref=%s", (body.piece_ref,)
    ).fetchone():
        raise DomainError(409, "This shade piece already has a trial; resume it instead")
    candidates = _candidate_catalogue(conn, physical)
    grades = _grades(conn)
    session = conn.execute(
        "INSERT INTO shade_trial_sessions(piece_ref, fixture_code, budget_seconds) "
        "VALUES (%s, %s, %s) RETURNING *",
        (body.piece_ref, physical["code"], DEFAULT_BUDGET_SECONDS),
    ).fetchone()
    readings: list[Reading] = []
    verdict = evaluate(candidates, grades, readings, session["budget_seconds"])
    if verdict.status == "manual":
        conn.execute(
            "UPDATE shade_trial_sessions SET status='manual', status_reason=%s, closed_at=now() WHERE id=%s",
            (verdict.reason, session["id"]),
        )
    return session_view(conn, session["id"])


def _rounds(readings: list[Reading]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for reading in readings:
        counts[reading.grade_code] = counts.get(reading.grade_code, 0) + 1
    return counts


def _reject(status: int, reason: str, state: dict, **extra) -> DomainError:
    return DomainError(status, {"rejection": reason, "state": state, **extra})


def attach_reading(conn, session_id: int, body: ReadingInput) -> dict:
    # Lock the session so a burst of retried uploads serialises: whichever
    # arrives second sees the first one's row and treats itself as a duplicate.
    session = conn.execute(
        "SELECT * FROM shade_trial_sessions WHERE id=%s FOR UPDATE", (session_id,)
    ).fetchone()
    if session is None:
        raise DomainError(404, "Shade trial not found")
    existing = conn.execute(
        "SELECT 1 FROM shade_trial_readings WHERE session_id=%s AND client_ref=%s",
        (session_id, body.client_ref),
    ).fetchone()
    if existing:
        # A device may retry after reconnecting; the reading joins the original
        # trial and is never counted twice.
        return {**session_view(conn, session_id), "duplicate": True}

    state = session_view(conn, session_id)
    if session["status"] != "open":
        raise _reject(409, "trial_closed", state)
    grades = _grades(conn)
    durations = {grade.code: grade.duration_seconds for grade in grades}
    if body.grade_code not in durations:
        raise _reject(409, "unknown_exposure_grade", state)
    physical = fixture(conn, session["fixture_code"])
    candidates = _candidates(conn, physical)
    readings = _readings(conn, session_id)
    duration = durations[body.grade_code]
    if duration > state["remaining_seconds"]:
        raise _reject(422, "time_budget_exhausted", state)
    if _rounds(readings).get(body.grade_code, 0) >= MAX_ROUNDS_PER_GRADE:
        raise _reject(422, "exposure_grade_exhausted", state)

    conn.execute(
        "INSERT INTO shade_trial_readings(session_id, client_ref, grade_code, lux, observed_at) "
        "VALUES (%s, %s, %s, %s, %s)",
        (session_id, body.client_ref, body.grade_code, body.lux, body.observed_at),
    )
    verdict = evaluate(candidates, grades, _readings(conn, session_id), session["budget_seconds"])
    if verdict.status == "identified":
        conn.execute(
            "UPDATE shade_trial_sessions SET status='identified', identified_lot=%s, closed_at=now() "
            "WHERE id=%s",
            (verdict.identified_lot, session_id),
        )
    elif verdict.status == "manual":
        conn.execute(
            "UPDATE shade_trial_sessions SET status='manual', status_reason=%s, closed_at=now() WHERE id=%s",
            (verdict.reason, session_id),
        )
    return session_view(conn, session_id)


def by_piece(conn, piece_ref: str) -> dict:
    row = conn.execute(
        "SELECT id FROM shade_trial_sessions WHERE piece_ref=%s", (piece_ref,)
    ).fetchone()
    if row is None:
        raise DomainError(404, "No trial recorded for this shade piece")
    return session_view(conn, row["id"])


def record_label(conn, session_id: int, body: LabelInput) -> dict:
    session = _session(conn, session_id)
    state = session_view(conn, session_id)
    if session["status"] != "identified" or not session["identified_lot"]:
        raise _reject(409, "trial_not_identified", state)
    physical = fixture(conn, session["fixture_code"])
    lot = conn.execute(
        "SELECT * FROM shade_lots WHERE code=%s", (session["identified_lot"],)
    ).fetchone()
    if lot["color_k"] != physical["color_k"] or lot["mount_grade"] != physical["mount_grade"]:
        raise _reject(409, "recovered_lot_incompatible", state)
    existing = conn.execute(
        "SELECT * FROM shade_piece_labels WHERE piece_ref=%s", (session["piece_ref"],)
    ).fetchone()
    if existing:
        if existing["label_ref"] != body.label_ref:
            raise _reject(409, "piece_already_labelled", state)
        return {**existing, "requires_on_site_signoff": True}
    return {
        **conn.execute(
            "INSERT INTO shade_piece_labels(piece_ref, session_id, lot_code, fixture_code, label_ref) "
            "VALUES (%s, %s, %s, %s, %s) RETURNING *",
            (session["piece_ref"], session_id, session["identified_lot"], physical["code"], body.label_ref),
        ).fetchone(),
        # The reclamation only restores the lot number on the tag; the release
        # still needs the real same-position, same-lot witness measurement.
        "requires_on_site_signoff": True,
    }
