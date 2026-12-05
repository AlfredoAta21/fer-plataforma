from collections import Counter
from datetime import datetime, timezone
from math import ceil, isfinite
from statistics import median

from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.orm import aliased
from sqlmodel import Session

from backend.app.models import StudySession
from backend.app.models.deferred import DeferredCapture, DeferredFrame
from backend.app.models.deferred_processing import ProcessingAttempt, ProcessingInput, ProcessingResult, ProcessingRun

TOOL_KEYS = ("pyfeat", "emotiefflib")
PROCESSED = ("ok", "no_face", "multiple_faces")


def sessions(db: Session, has_runs: bool) -> list[dict]:
    counts = (select(DeferredFrame.session_id, func.count().label("stored"))
              .group_by(DeferredFrame.session_id).subquery())
    runs = db.execute(select(ProcessingRun.session_id, ProcessingRun.status)
                      .order_by(ProcessingRun.id.desc())) if has_runs else ()
    run_states = {}
    for session_id, status in runs:
        run_states.setdefault(session_id, []).append(status)
    rows = db.execute(select(DeferredCapture, StudySession.started_at, func.coalesce(counts.c.stored, 0))
                      .join(StudySession, StudySession.id == DeferredCapture.session_id)
                      .outerjoin(counts, counts.c.session_id == DeferredCapture.session_id)
                      .order_by(DeferredCapture.session_id.desc()))
    options = []
    for capture, started, stored in rows:
        states = run_states.get(capture.session_id, [])
        options.append({"session_id": capture.session_id, "source": capture.source, "started_at": started,
                        "capture_status": capture.status, "stored": stored, "run_count": len(states),
                        "processing_status": states[0] if states else None})
    return options


def runs_for_session(db: Session, session_id: int) -> list[dict]:
    return [{"run_id": item.id, "status": item.status, "created_at": item.created_at}
            for item in db.scalars(select(ProcessingRun).where(ProcessingRun.session_id == session_id)
                                   .order_by(ProcessingRun.id.desc()))]


def paired_query(run_id: int):
    tool_attempts = []
    query = select(ProcessingInput, DeferredFrame.stimulus_ms).select_from(ProcessingInput).join(
        DeferredFrame, DeferredFrame.id == ProcessingInput.frame_id,
    ).where(ProcessingInput.run_id == run_id)
    for key in TOOL_KEYS:
        head, attempt = aliased(ProcessingResult), aliased(ProcessingAttempt)
        query = query.outerjoin(head, and_(head.run_id == ProcessingInput.run_id,
                                         head.frame_id == ProcessingInput.frame_id, head.tool == key))
        query = query.outerjoin(attempt, and_(attempt.run_id == head.run_id, attempt.frame_id == head.frame_id,
                                             attempt.tool == head.tool, attempt.attempt == head.latest_attempt))
        tool_attempts.append(attempt)
    return query, tool_attempts


def usable(attempt):
    scores = func.json_each(attempt.original_scores).table_valued("key", "type")
    selected_score = (select(1).select_from(scores).where(scores.c.key == attempt.predicted_emotion,
                       scores.c.type.in_(("integer", "real"))).correlate(attempt).exists())
    return and_(attempt.status == "ok", attempt.face_count == 1,
                attempt.predicted_emotion != "", func.json_type(attempt.original_scores) == "object", selected_score)


def label_column(attempt):
    return case((usable(attempt), attempt.predicted_emotion), else_=None)


def comparison_column(tools, mode: str):
    def comparable_label(attempt):
        label = attempt.predicted_emotion
        if mode == "literal":
            return label
        return case({"Happiness": "Happy", "Sadness": "Sad"}, value=label, else_=label)

    left, right = tools
    return case((and_(usable(left), usable(right)),
                 case((comparable_label(left) == comparable_label(right), "match"), else_="difference")),
                else_="not_comparable")


def count_if(condition):
    return func.count(case((condition, 1), else_=None))


def capture_counts(db: Session, session_id: int) -> dict:
    capture = db.get(DeferredCapture, session_id)
    counters = capture.client_counts or {}
    stored, last = db.execute(select(func.count(), func.max(DeferredFrame.sequence))
                              .where(DeferredFrame.session_id == session_id)).one()
    return {"opportunities": counters.get("opportunities"), "stored": stored, "skipped": counters.get("skipped"),
            "gaps": (last or 0) - stored,
            "omitted_sequences": [item["sequence"] for item in (counters.get("omissions") or [])][:20]}


def overview(db: Session, run: ProcessingRun) -> dict:
    base, tools = paired_query(run.id)
    left, right = tools
    totals = db.execute(base.with_only_columns(func.count(),
        count_if(left.status.is_not(None)) + count_if(right.status.is_not(None)),
        count_if(and_(left.status.is_not(None), right.status.is_not(None))),
        count_if(and_(left.status.in_(PROCESSED), right.status.in_(PROCESSED))),
        count_if(usable(left)) + count_if(usable(right)), count_if(and_(usable(left), usable(right))),
        count_if(left.status == "error") + count_if(right.status == "error"))).one()
    label_sets = [set(), set()]
    for labels in db.execute(base.with_only_columns(*(label_column(tool) for tool in tools)).distinct()):
        for values, label in zip(label_sets, labels, strict=True):
            if label is not None:
                values.add(label)
    keys = ("selected", "terminal_results", "terminal_pairs", "processed_pairs", "usable_predictions", "usable_pairs", "errors")
    return {"session_id": run.session_id, "run_id": run.id, "status": run.status,
            **capture_counts(db, run.session_id), **dict(zip(keys, totals, strict=True)),
            "labels": dict(zip(TOOL_KEYS, map(sorted, label_sets), strict=True))}


def first_capture(db: Session, session_id: int) -> datetime | None:
    return db.scalar(select(DeferredFrame.captured_at).where(DeferredFrame.session_id == session_id)
                     .order_by(DeferredFrame.sequence).limit(1))


def utc(timestamp: datetime) -> datetime:
    return timestamp.astimezone(timezone.utc) if timestamp.tzinfo else timestamp.replace(tzinfo=timezone.utc)


def frame_row(item: ProcessingInput, stimulus, start, left, right, agreement: str) -> dict:
    delta = 0 if start is None else (utc(datetime.fromisoformat(item.captured_at)) - utc(start)).total_seconds() * 1000
    return {"frame_id": item.frame_id, "sequence": item.sequence,
            "relative_ms": delta if stimulus is None else stimulus,
            "time_origin": "first_frame" if stimulus is None else "presentation", "agreement": agreement,
            "tools": dict(zip(TOOL_KEYS, (left, right), strict=True))}


def rows_page(db: Session, run: ProcessingRun, mode: str, agreement: str | None, emotions: tuple,
              status: str | None, sequence: int | None, page: int, page_size: int) -> dict:
    base, tools = paired_query(run.id)
    outcome = comparison_column(tools, mode)
    labels = [label_column(tool) for tool in tools]
    for column, emotion in zip(labels, emotions, strict=True):
        if emotion is not None:
            base = base.where(column == emotion)
    if agreement is not None:
        base = base.where(outcome == agreement)
    if status is not None:
        base = base.where(or_(*(func.coalesce(tool.status, "pending") == status for tool in tools)))
    if sequence is not None:
        base = base.where(ProcessingInput.sequence == sequence)
    total = db.scalar(base.with_only_columns(func.count()))
    query = (base.add_columns(*(tool.status for tool in tools), *labels, outcome)
             .order_by(ProcessingInput.sequence).offset((page - 1) * page_size).limit(page_size))
    start = first_capture(db, run.session_id)
    frames = [frame_row(item, stimulus, start, {"status": ls or "pending", "emotion": ll},
                       {"status": rs or "pending", "emotion": rl}, comparison)
              for item, stimulus, ls, rs, ll, rl, comparison in db.execute(query)]
    return {"total": total, "page": page, "page_size": page_size, "mode": mode, "frames": frames}


def tool_detail(key: str, attempt: ProcessingAttempt | None, label: str | None,
                item: ProcessingInput, provenance: dict) -> dict:
    config = provenance.get("tools", {}).get(key, {})
    detail = {"status": "pending", "emotion": label, "selected_score": None, "scores": None,
              "score_type": "softmax" if key == "pyfeat" else "logits", "face_count": None,
              "regions": None, "inference_ms": None, "library_version": config.get("library_version"),
              "model": config.get("model"), "identity_confirmed": False, "error_kind": None}
    if attempt is not None:
        detail.update(status=attempt.status, selected_score=attempt.original_scores.get(label) if label else None,
                      scores=attempt.original_scores, face_count=attempt.face_count, regions=attempt.regions,
                      inference_ms=attempt.timings.get("inference_ms"), error_kind=attempt.error_kind,
                      identity_confirmed=(attempt.confirmed_sha256, attempt.confirmed_captured_at) == (item.sha256, item.captured_at))
    return detail


def detail_for_frame(db: Session, run: ProcessingRun, frame_id: str, mode: str) -> dict | None:
    base, tools = paired_query(run.id)
    query = base.where(ProcessingInput.frame_id == frame_id).add_columns(
        *tools, *(label_column(tool) for tool in tools), comparison_column(tools, mode),
    )
    row = db.execute(query).one_or_none()
    if row is None:
        return None
    item, stimulus, left, right, left_label, right_label, agreement = row
    left_detail = tool_detail("pyfeat", left, left_label, item, run.provenance)
    right_detail = tool_detail("emotiefflib", right, right_label, item, run.provenance)
    confirmations = left_detail["identity_confirmed"] + right_detail["identity_confirmed"]
    input_error = any(detail["error_kind"] == "integrity" for detail in (left_detail, right_detail))
    integrity = "integrity_error" if input_error else ("not_confirmed", "partially_verified", "verified")[confirmations]
    return {**frame_row(item, stimulus, first_capture(db, run.session_id), left_detail, right_detail, agreement),
            "captured_at": item.captured_at, "width": item.width, "height": item.height, "integrity": integrity}


def inference_stats(samples: list[float]) -> dict | None:
    if not samples:
        return None
    samples.sort()
    return {"count": len(samples), "mean": sum(samples) / len(samples), "median": median(samples),
            "p95": samples[ceil(len(samples) * .95) - 1], "min": samples[0], "max": samples[-1]}


def performance(db: Session, run: ProcessingRun) -> dict:
    base, tools = paired_query(run.id)
    columns = [column for tool in tools for column in
               (tool.status, usable(tool), tool.timings["inference_ms"].as_float())]
    rows = list(db.execute(base.with_only_columns(*columns)))
    measurements = {}
    for index, key in enumerate(TOOL_KEYS):
        offset = 3 * index
        counts = Counter(row[offset] for row in rows)
        samples = [row[offset + 2] for row in rows if isinstance(row[offset + 2], (int, float)) and isfinite(row[offset + 2])]
        elapsed = [stage["elapsed_ms"] for stage in run.stages if stage.get("tool") == key and stage.get("elapsed_ms") is not None]
        stage_ms = sum(elapsed) if elapsed else None
        processed = sum(counts[state] for state in PROCESSED)
        measurements[key] = {"processed": processed, "usable": sum(bool(row[offset + 1]) for row in rows),
                             "no_face": counts["no_face"], "multiple_faces": counts["multiple_faces"],
                             "errors": counts["error"], "inference_ms": inference_stats(samples), "stage_ms": stage_ms,
                             "frames_per_second": processed * 1000 / stage_ms if stage_ms else None}
    return measurements
