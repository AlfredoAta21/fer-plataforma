import os
from contextlib import suppress
from hashlib import file_digest
from pathlib import Path, PureWindowsPath
from tempfile import NamedTemporaryFile

from sqlmodel import Session, select

from backend.app.models import StudySession
from backend.app.models.deferred import DeferredCapture, DeferredFrame

MAX_PNG_BYTES = 2 * 1024 * 1024
ROOT = Path(__file__).resolve().parents[3]


def external_path(path: Path) -> Path:
    if not path.is_absolute():
        raise ValueError("Indica una ruta absoluta en un disco local.")
    resolved = path.resolve()
    if path.drive.startswith("\\\\") or resolved.drive.startswith("\\\\"):
        raise ValueError("Usa un disco local para el diagnóstico.")
    if resolved.is_relative_to(ROOT) or ROOT.is_relative_to(resolved):
        raise ValueError("Usa una ubicación de prueba fuera del repositorio.")
    return resolved


def frame_path(participant_id: int, session_id: int, presentation_id: int | None, frame_id: str) -> str:
    presentation = f"presentacion-{presentation_id}" if presentation_id is not None else "sin-presentacion"
    return f"participante-{participant_id}/sesion-{session_id}/{presentation}/{frame_id}.png"


def confined_file(root: Path, relative: str) -> Path:
    parts = relative.split("/")
    if any(part in ("", ".", "..") or ":" in part or "\\" in part or PureWindowsPath(part).is_reserved()
           for part in parts):
        raise ValueError("Ruta de almacenamiento inválida.")
    path = root.joinpath(*parts)
    if path.resolve() != path:
        raise ValueError("La ruta contiene un enlace o sale del almacenamiento autorizado.")
    return path


def checked_frame_path(root: Path, frame: DeferredFrame, participant_id: int) -> Path:
    expected = frame_path(participant_id, frame.session_id, frame.presentation_id, frame.id)
    if frame.relative_path != expected:
        raise ValueError("La ruta no corresponde al identificador y a la sesión del fotograma.")
    return confined_file(root, expected)


def file_status(path: Path, size_bytes: int, sha: str) -> str:
    try:
        with path.open("rb") as file:
            if not path.is_file() or os.fstat(file.fileno()).st_size != size_bytes:
                return "corrupt"
            return "valid" if file_digest(file, "sha256").hexdigest() == sha else "corrupt"
    except FileNotFoundError:
        return "missing"
    except OSError:
        return "unreadable"


def store_original(root: Path, relative: str, png: bytes, sha: str) -> None:
    path = confined_file(root, relative)
    path.parent.mkdir(parents=True, exist_ok=True)
    status = file_status(path, len(png), sha)
    if status == "valid":
        return
    if status != "missing":
        raise FileExistsError("Existe un archivo que no coincide con el fotograma esperado.")
    temporary = None
    try:
        with NamedTemporaryFile(dir=path.parent, prefix=f".{path.stem}.", suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(png)
            stream.flush()
            os.fsync(stream.fileno())
        if file_status(temporary, len(png), sha) != "valid":
            raise OSError("La comprobación de la escritura falló.")
        # Publishing a hard link is atomic and rejects an existing destination.
        os.link(temporary, confined_file(root, relative))
    finally:
        if temporary is not None:
            with suppress(OSError):
                temporary.unlink(missing_ok=True)


def audit_storage(db: Session, root: Path) -> dict:
    db.connection().exec_driver_sql("BEGIN IMMEDIATE")
    rows = db.exec(select(DeferredFrame, StudySession.participant_id).join(
        StudySession, StudySession.id == DeferredFrame.session_id,
    ))
    expected = {frame.relative_path: (frame, participant_id) for frame, participant_id in rows}
    details = {"missing": [], "corrupt": [], "unreadable": [], "unsafe": [], "orphans": [], "temporary": []}
    valid = 0
    for relative, (frame, participant_id) in sorted(expected.items()):
        try:
            status = file_status(checked_frame_path(root, frame, participant_id), frame.size_bytes, frame.sha256)
        except (ValueError, RuntimeError, OSError):
            status = "unsafe"
        if status == "valid":
            valid += 1
        else:
            details[status].append(relative)
    for directory, folders, files in os.walk(root, followlinks=False):
        parent = Path(directory)
        for name in sorted(folders):
            relative = (parent / name).relative_to(root).as_posix()
            try:
                confined_file(root, relative)
            except (ValueError, RuntimeError, OSError):
                folders.remove(name)
                details["unsafe"].append(relative)
        for name in sorted(files):
            path = parent / name
            relative = path.relative_to(root).as_posix()
            if relative in expected:
                continue
            try:
                confined_file(root, relative)
            except (ValueError, RuntimeError, OSError):
                details["unsafe"].append(relative)
                continue
            if name.endswith(".tmp"):
                details["temporary"].append(relative)
            elif name.endswith(".png"):
                details["orphans"].append(relative)
    captures = db.exec(select(DeferredCapture.session_id, DeferredCapture.status).order_by(DeferredCapture.session_id)).all()
    return {"records": len(expected), "valid": valid, **details,
            "open_sessions": [session_id for session_id, status in captures if status == "open"],
            "interrupted_sessions": [session_id for session_id, status in captures if status == "interrupted"]}
