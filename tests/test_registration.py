import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from backend.app.main import create_app
from backend.app.models import Participant, ParticipantCodeSequence, StudyInvitation, StudySession, utc_now
from backend.app.services.registration import reserve_follow_up

ENDPOINT = "/api/sessions/registration"
VERSION = "piloto-2026-11-28-r2"
TECHNICAL = {"code": "TEST-027", "consent": True, "consent_version": "piloto-2026-11-16-r2"}
FINISH = {"skipped_samples": 0, "unconfirmed_samples": 0}


def registration(**changes):
    return {"age": 34, "consent": True, "consent_version": VERSION, "registration_id": str(uuid4()), **changes}


def recover(client, payload):
    return client.get(ENDPOINT, headers={"X-Registration-Id": payload["registration_id"]})


def test_registration_validates_consent_demographics_version_and_id(tmp_path):
    app = create_app(tmp_path / "validation.sqlite3")
    with TestClient(app) as client:
        for changes in ({"consent": False}, {"consent": "true"}, {"age": None}, {"age": ""}, {"age": -5},
                        {"age": 0}, {"age": 22.5}, {"age": 22.0}, {"age": "25"}, {"age": True}, {"age": 131},
                        {"gender": ""}, {"gender": "otro"}, {"gender": ["Otro"]}, {"gender": "No aplica"},
                        {"code": "P-001"}, {"consent_version": "piloto-2026-11-28"}, {"registration_id": "bad"}):
            assert client.post(ENDPOINT, json=registration(**changes)).status_code == 422
        for field in ("consent", "age", "registration_id"):
            payload = registration()
            del payload[field]
            assert client.post(ENDPOINT, json=payload).status_code == 422
        assert client.get(ENDPOINT).status_code == 422
        with Session(app.state.engine) as db:
            assert not db.exec(select(Participant)).all()
            assert not db.exec(select(StudySession)).all()
            assert db.get(ParticipantCodeSequence, 1) is None


def test_registration_assigns_consecutive_codes_and_persists_demographics_per_session(tmp_path):
    app = create_app(tmp_path / "demographics.sqlite3")
    with TestClient(app) as client:
        technician = client.post("/api/sessions", json=TECHNICAL)
        assert technician.status_code == 201
        demographics = [(1, "Femenino"), (130, None), (30, "Otro"), (31, "Prefiero no responder"),
                        (28, "Masculino"), (29, "No binario")]
        for index, (age, gender) in enumerate(demographics, start=1):
            payload = registration(age=age, **({"gender": gender} if gender is not None else {}))
            reply = client.post(ENDPOINT, json=payload)
            assert reply.status_code == 201
            assert reply.headers["cache-control"] == "no-store"
            saved = reply.json()
            assert (saved["age"], saved["gender"], saved["code"]) == (age, gender, f"P-{index:03d}")
            assert saved["started_at"].endswith("Z")
            assert recover(client, payload).json() == saved
            with Session(app.state.engine) as db:
                study = db.get(StudySession, saved["id"])
                assert (study.age, study.gender, study.consent_version) == (age, gender, VERSION)
                assert study.started_at == study.consented_at and study.consented_at is not None
                assert db.get(Participant, study.participant_id).code == saved["code"]


def test_registration_concurrency_retries_and_conflicts(tmp_path):
    app = create_app(tmp_path / "concurrent.sqlite3")
    payload = registration(gender="Otro")
    with TestClient(app) as client:
        assert recover(client, payload).status_code == 404
        with ThreadPoolExecutor(max_workers=8) as pool:
            requests = [payload, payload, *(registration() for _ in range(6))]
            replies = list(pool.map(lambda attempt: client.post(ENDPOINT, json=attempt), requests))
        assert all(reply.status_code == 201 for reply in replies)
        initial = replies[0].json()
        assert replies[1].json() == initial
        assert {reply.json()["code"] for reply in replies} == {f"P-{index:03d}" for index in range(1, 8)}
        assert len({reply.json()["id"] for reply in replies}) == 7
        assert client.post(ENDPOINT, json={**payload, "age": 40}).status_code == 409
        assert client.post(ENDPOINT, json={**payload, "gender": None}).status_code == 409
        closed = client.post(f"/api/sessions/{initial['id']}/finish", json=FINISH).json()
        assert closed["ended_at"]
        assert client.post(ENDPOINT, json=payload).json() == {**initial, "ended_at": closed["ended_at"]}
        assert recover(client, payload).headers["cache-control"] == "no-store"
        with Session(app.state.engine) as db:
            assert len(db.exec(select(Participant)).all()) == 7
            assert len(db.exec(select(StudySession)).all()) == 7


def test_sequence_respects_existing_codes_grows_after_999_and_does_not_reuse(tmp_path):
    app = create_app(tmp_path / "sequence.sqlite3")
    with TestClient(app) as client:
        with Session(app.state.engine) as db:
            db.add_all([Participant(code="P-998"), Participant(code="P-0997"), Participant(code="TEST-9999")])
            db.commit()
        assert client.post("/api/sessions", json={**TECHNICAL, "code": "p-999"}).status_code == 422
        assert client.post(ENDPOINT, json=registration()).json()["code"] == "P-999"
        saved = client.post(ENDPOINT, json=registration()).json()
        assert saved["code"] == "P-1000"
        with Session(app.state.engine) as db:
            study = db.get(StudySession, saved["id"])
            participant = db.get(Participant, study.participant_id)
            db.delete(study)
            db.flush()
            db.delete(participant)
            db.commit()
        assert client.post(ENDPOINT, json=registration()).json()["code"] == "P-1001"
        with Session(app.state.engine) as db:
            assert {"P-998", "P-0997", "TEST-9999"} <= set(db.exec(select(Participant.code)))


def test_registration_rolls_back_code_and_participant_when_session_insert_fails(tmp_path):
    app = create_app(tmp_path / "rollback.sqlite3")
    with TestClient(app, raise_server_exceptions=False) as client:
        with app.state.engine.begin() as db:
            db.exec_driver_sql("""
                CREATE TRIGGER reject_test_session BEFORE INSERT ON study_session
                BEGIN SELECT RAISE(ABORT, 'synthetic session failure'); END
            """)
        payload = registration()
        assert client.post(ENDPOINT, json=payload).status_code == 500
        assert recover(client, payload).status_code == 404
        with Session(app.state.engine) as db:
            assert not db.exec(select(Participant)).all()
            assert db.get(ParticipantCodeSequence, 1) is None
        with app.state.engine.begin() as db:
            db.exec_driver_sql("DROP TRIGGER reject_test_session")
        assert client.post(ENDPOINT, json=payload).json()["code"] == "P-001"


def test_investigator_invitation_creates_follow_up_with_its_own_responses(tmp_path):
    app = create_app(tmp_path / "followup.sqlite3")
    with TestClient(app) as client:
        first = client.post(ENDPOINT, json=registration(age=26)).json()
        assert client.post("/api/sessions", json={**TECHNICAL, "code": first["code"]}).status_code == 422
        assert client.post("/api/sessions", json=TECHNICAL).status_code == 201
        with Session(app.state.engine) as db:
            with pytest.raises(ValueError):
                reserve_follow_up(db, TECHNICAL["code"])
            invitation_id = reserve_follow_up(db, first["code"])
        invited = registration(registration_id=invitation_id, age=27, gender="Prefiero no responder")
        assert recover(client, invited).status_code == 404
        assert client.post("/api/sessions", json={**TECHNICAL, "registration_id": invitation_id}).status_code == 409
        assert client.post(ENDPOINT, json={**invited, "age": -1}).status_code == 422
        paired = client.post(ENDPOINT, json=invited).json()
        assert paired["code"] == first["code"] and paired["id"] != first["id"]
        assert client.post(ENDPOINT, json=invited).json() == paired
        with Session(app.state.engine) as db:
            initial, follow_up = db.get(StudySession, first["id"]), db.get(StudySession, paired["id"])
            assert initial.participant_id == follow_up.participant_id
            assert (initial.age, initial.gender, follow_up.age, follow_up.gender) == (26, None, 27, "Prefiero no responder")
            assert db.get(StudyInvitation, invitation_id) is None
        assert client.post(ENDPOINT, json=registration()).json()["code"] == "P-002"


def test_migration_preserves_technical_and_legacy_participant_sessions(tmp_path):
    path = tmp_path / "before-questionnaire.sqlite3"
    app = create_app(path)
    legacy_id = str(uuid4())
    with TestClient(app) as client:
        previous = client.post("/api/sessions", json=TECHNICAL).json()
        ended = client.post(f"/api/sessions/{previous['id']}/finish",
                            json={"skipped_samples": 2, "unconfirmed_samples": 1}).json()["ended_at"]
        with Session(app.state.engine) as db:
            legacy = Participant(code="LEGACY-TS27")
            db.add(legacy)
            db.flush()
            db.add(StudySession(participant_id=legacy.id, consented_at=utc_now(),
                                consent_version="piloto-2026-11-28", registration_id=legacy_id))
            db.commit()
    with sqlite3.connect(path) as db:
        db.execute("ALTER TABLE study_session DROP COLUMN age")
        db.execute("ALTER TABLE study_session DROP COLUMN gender")
        db.execute("DROP TABLE participant_code_sequence")
        db.execute("DROP TABLE study_invitation")

    for _ in range(2):
        with TestClient(app) as client:
            legacy = recover(client, {"registration_id": legacy_id}).json()
            assert (legacy["code"], legacy["age"], legacy["gender"]) == ("LEGACY-TS27", None, None)
            old_request = {**TECHNICAL, "code": legacy["code"], "consent_version": "piloto-2026-11-28",
                           "registration_id": legacy_id}
            assert client.post("/api/sessions", json=old_request).json()["id"] == legacy["id"]
            assert client.post("/api/sessions", json={**TECHNICAL, "code": legacy["code"]}).status_code == 422
            with Session(app.state.engine) as db:
                old = db.get(StudySession, previous["id"])
                assert db.get(Participant, old.participant_id).code == TECHNICAL["code"]
                assert old.consented_at and old.consent_version == TECHNICAL["consent_version"]
                assert old.ended_at == datetime.fromisoformat(ended)
                assert (old.skipped_samples, old.unconfirmed_samples, old.registration_id, old.age, old.gender) == (2, 1, None, None, None)
    with sqlite3.connect(path) as db:
        assert any(name == "ix_study_session_registration_id" and unique
                   for _, name, unique, _, _ in db.execute("PRAGMA index_list(study_session)"))
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
