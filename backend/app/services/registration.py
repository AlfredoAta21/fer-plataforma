import argparse
import re
from pathlib import Path
from uuid import uuid4

from sqlmodel import Session, select

from backend.app.database.sqlite import create_tables, open_database
from backend.app.models import Participant, ParticipantCodeSequence, StudyInvitation, StudySession

PARTICIPANT_CODE = re.compile(r"P-[0-9]+", re.IGNORECASE)
PARTICIPANT_CONSENTS = ("piloto-2026-11-28", "piloto-2026-11-28-r2")


def next_participant_code(db: Session) -> str:
    # The registration route holds SQLite's write lock until the session commits.
    sequence = db.get(ParticipantCodeSequence, 1)
    if sequence is None:
        codes = db.exec(select(Participant.code).where(Participant.code.like("P-%")))
        last_number = max((int(code[2:]) for code in codes if PARTICIPANT_CODE.fullmatch(code)), default=0)
        sequence = ParticipantCodeSequence(last_number=str(last_number))
        db.add(sequence)
    number = int(sequence.last_number) + 1
    sequence.last_number = str(number)
    return f"P-{number:03d}"


def enrolled_participant(db: Session, code: str) -> Participant | None:
    return db.exec(select(Participant).join(StudySession).where(
        Participant.code == code, StudySession.consent_version.in_(PARTICIPANT_CONSENTS),
        StudySession.consented_at.is_not(None),
    ).limit(1)).first()


def reserve_follow_up(db: Session, code: str) -> str:
    participant = enrolled_participant(db, code.strip().upper())
    if participant is None:
        raise ValueError("No se encontró un participante con una sesión del estudio registrada.")
    reservation = StudyInvitation(registration_id=str(uuid4()), participant_id=participant.id)
    db.add(reservation)
    db.commit()
    return reservation.registration_id


def main() -> None:
    parser = argparse.ArgumentParser(description="Autoriza una nueva sesión para un participante del estudio.")
    parser.add_argument("--database", required=True, type=Path)
    parser.add_argument("code")
    args = parser.parse_args()
    if not args.database.is_file():
        parser.error("Indica la ubicación de una base SQLite existente.")
    engine = open_database(args.database)
    try:
        create_tables(engine)
        with Session(engine) as db:
            registration_id = reserve_follow_up(db, args.code)
    except ValueError as error:
        parser.error(str(error))
    finally:
        engine.dispose()
    print(f"http://127.0.0.1:5173/?invitacion#invitacion={registration_id}")


if __name__ == "__main__":
    main()
