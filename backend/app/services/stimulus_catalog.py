from dataclasses import dataclass
from math import isfinite
from pathlib import Path
from uuid import UUID, uuid4
import json

from backend.app.services.deferred_storage import confined_file, external_path, file_status


@dataclass(frozen=True)
class PilotStimulus:
    code: str
    title: str
    relative_path: str
    path: Path
    sha256: str
    duration_ms: float
    token: UUID


def load_pilot(root: Path, code: str) -> PilotStimulus:
    root = external_path(root)
    try:
        catalog = json.loads(confined_file(root, "catalogo_estimulos.json").read_text(encoding="utf-8-sig"))
        if catalog["version"] != 1:
            raise ValueError
        entry, = (row for row in catalog["estimulos"] if row["id"] == code and row["estado_seleccion"] == "candidato")
        relative = entry["ruta_relativa"]
        path = confined_file(root, relative)
        duration = float(entry["duracion_segundos"]) * 1000
        if (not relative.startswith("videoclips/") or path.suffix.lower() != ".mp4" or entry["formato"] != "MP4"
                or not isfinite(duration) or not 1000 <= duration <= 600_000
                or file_status(path, entry["tamano_bytes"], entry["sha256"]) != "valid"):
            raise ValueError
        return PilotStimulus(code, entry["titulo"], relative, path, entry["sha256"], duration, uuid4())
    except (KeyError, ValueError, TypeError, AttributeError, OSError, RuntimeError) as exc:
        raise ValueError("Revisa el clip autorizado, su SHA-256 y el catálogo de estímulos.") from exc
