"""Deterministic fictitious metadata for the results viewer, with no image files."""

from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import UUID

from fastapi.testclient import TestClient
from sqlmodel import Session

from backend.app.database.deferred_processing import prepare_processing_schema
from backend.app.deferred import create_deferred_app
from backend.app.models import Participant, Presentation, Stimulus, StudySession
from backend.app.models.deferred import DeferredCapture, DeferredFrame
from backend.app.models.deferred_processing import ProcessingAttempt, ProcessingInput, ProcessingResult, ProcessingRun

FIRST = datetime(2026, 1, 15, 20, 0, tzinfo=timezone.utc)
TOOLS = ("pyfeat", "emotiefflib")
PROVENANCE = {"tools": {"pyfeat": {"library_version": "2.1.5", "model": "Detectorv2 / RetinaFace R34 (ficticio)"},
                        "emotiefflib": {"library_version": "1.1.1", "model": "mbf_va_mtl / YuNet (ficticio)"}}}
REGION = {"box": [10.5, 21, 64, 64], "crop": [7, 18, 80, 80], "score": .97}


def attempt(db, item, tool, state, emotion, number=1, malformed=False):
    alternative = "Fear" if emotion != "Fear" else "Neutral"
    score = .8 if tool == "pyfeat" else 3.25
    scores = {emotion: score, alternative: .2 if tool == "pyfeat" else -.75} if emotion and not malformed else None
    db.add(ProcessingAttempt(run_id=item.run_id, frame_id=item.frame_id, tool=tool, attempt=number,
                             status=state, confirmed_sha256=None if state == "error" else item.sha256,
                             confirmed_captured_at=None if state == "error" else item.captured_at,
                             face_count={"ok": 1, "no_face": 0, "multiple_faces": 2}.get(state),
                             regions=[REGION] if state == "ok" else [REGION, REGION] if state == "multiple_faces" else [],
                             predicted_emotion=emotion, original_scores=scores,
                             error_kind="integrity" if state == "error" else None,
                             timings={"inference_ms": (800 if tool == "pyfeat" else 20) + item.sequence} if state != "error" else {}))


def seed_results(database: Path, images: Path):
    app = create_deferred_app(database, images)
    with TestClient(app) as client:
        engine = client.app.state.engine
        prepare_processing_schema(engine)
        with Session(engine) as db:
            for session_id in (1, 2):
                db.add(Participant(id=session_id, code=f"RESULTS-FIXTURE-{session_id}"))
                db.flush()
                db.add(StudySession(id=session_id, participant_id=session_id, started_at=FIRST,
                                    ended_at=FIRST + timedelta(minutes=1)))
                db.flush()
                db.add(DeferredCapture(session_id=session_id, status="finished",
                                       client_counts={"opportunities": 60, "skipped": 1,
                                                      "omissions": [{"sequence": 56, "reason": "busy"}]}
                                       if session_id == 1 else None))
            db.add(Stimulus(id=1, code="FICTICIO", title="Estímulo ficticio", local_path="inexistente"))
            db.flush()
            db.add(Presentation(id=1, session_id=1, stimulus_id=1, sequence=1, started_at=FIRST))
            for run_id in (1, 2):
                db.add(ProcessingRun(id=run_id, session_id=1, source="synthetic", status="completed", provenance=PROVENANCE,
                                     manifest_sha256="a" * 64, created_at=FIRST,
                                     stages=[{"tool": "pyfeat", "elapsed_ms": 59500},
                                             {"tool": "emotiefflib", "elapsed_ms": 2300}] if run_id == 1 else []))
            db.flush()
            for sequence in range(1, 61):
                if sequence == 56:
                    continue
                frame_id = str(UUID(int=sequence))
                capture_time = FIRST + timedelta(seconds=sequence - 1)
                attributes = {"sha256": f"{sequence:064x}", "relative_path": f"sintetico/{frame_id}.png",
                              "width": 640, "height": 360, "size_bytes": 1000}
                db.add(DeferredFrame(id=frame_id, session_id=1, sequence=sequence, captured_at=capture_time,
                                     presentation_id=1 if sequence == 3 else None, stimulus_ms=2500 if sequence == 3 else None,
                                     storage_ms=1, **attributes))
                db.flush()
                for run_id in ((1, 2) if sequence == 1 else (1,)):
                    item = ProcessingInput(run_id=run_id, frame_id=frame_id, sequence=sequence,
                                           captured_at=capture_time.isoformat(), **attributes)
                    db.add(item)
                    db.flush()
                    pairs = {
                        2: [("ok", "Sad"), ("ok", "Sadness")], 3: [("ok", "Neutral"), ("ok", "Neutral")],
                        4: [("ok", "Anger"), ("ok", "Contempt")], 5: [("no_face", None), ("ok", "Neutral")],
                        6: [("multiple_faces", None), ("ok", "Fear")], 7: [("error", None), ("no_face", None)],
                        8: [("pending", None), ("ok", "Disgust")], 9: [("ok", "Happy"), ("ok", "Surprise")],
                    }.get(sequence, [("ok", "Happy"), ("ok", "Happiness")])
                    if run_id == 2:
                        pairs = [("ok", "Fear"), ("ok", "Fear")]
                    for tool, (state, emotion) in zip(TOOLS, pairs, strict=True):
                        if state == "pending":
                            continue
                        retry = tool == "pyfeat" and sequence == 1 and run_id == 1
                        db.add(ProcessingResult(run_id=run_id, frame_id=frame_id, tool=tool,
                                                latest_attempt=2 if retry else 1))
                        db.flush()
                        if retry:
                            attempt(db, item, tool, "ok", "Disgust")
                        attempt(db, item, tool, state, emotion, number=2 if retry else 1,
                                malformed=sequence == 9 and tool == "pyfeat")
            db.commit()
    return app


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    seed_results(args.directory / "fixtures.sqlite3", args.directory / "images")
