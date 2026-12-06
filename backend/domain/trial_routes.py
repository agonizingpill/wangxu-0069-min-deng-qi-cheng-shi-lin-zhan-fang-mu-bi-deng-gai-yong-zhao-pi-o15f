"""Expose lost-label shade trial sessions and recovered lot labels."""
from fastapi import APIRouter, Depends

from core.access import allow
from core.db import transaction
from domain.trial_ledger import (
    LabelInput,
    ReadingInput,
    TrialInput,
    attach_reading,
    by_piece,
    open_trial,
    record_label,
    session_view,
)

router = APIRouter(tags=["Lost shade label trials"])


@router.post("/shade-trials", status_code=201)
def open_session(body: TrialInput, _actor=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        return open_trial(conn, body)


@router.get("/shade-trials/by-piece/{piece_ref}")
def read_piece(piece_ref: str, _actor=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        return by_piece(conn, piece_ref)


@router.get("/shade-trials/{session_id}")
def read_session(session_id: int, _actor=Depends(allow())):
    with transaction() as conn:
        return session_view(conn, session_id)


@router.post("/shade-trials/{session_id}/readings")
def add_reading(session_id: int, body: ReadingInput, _actor=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        return attach_reading(conn, session_id, body)


@router.post("/shade-trials/{session_id}/label", status_code=201)
def fill_label(session_id: int, body: LabelInput, _actor=Depends(allow("admin", "operator"))):
    with transaction() as conn:
        return record_label(conn, session_id, body)
