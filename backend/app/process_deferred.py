"""Local PowerShell entry point for sequential processing of stored FER captures."""

import argparse
import json
import sys
from pathlib import Path

from sqlalchemy import inspect
from sqlalchemy.exc import SQLAlchemyError
from sqlmodel import Session

from backend.app.database.deferred_processing import (
    open_readonly, prepare_processing_schema, processing_active, processing_lock, require_capture_schema,
)
from backend.app.database.sqlite import open_database
from backend.app.services.deferred_processing import (
    capture_context, create_run, execute_run, get_run, list_sessions, require_authorization, summary, verify_capture,
)
from backend.app.services.deferred_storage import external_path
from backend.app.services.processing_inputs import input_metadata, installed_provenance

DEFAULT_DIRECTORY = Path(__file__).resolve().parents[3] / "Estudio-FER-Diferido"


def arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Procesamiento diferido FER en CPU local, con un worker por etapa.")
    parser.add_argument("--database", type=Path, default=DEFAULT_DIRECTORY / "captura.sqlite3")
    parser.add_argument("--images", type=Path, default=DEFAULT_DIRECTORY / "imagenes")
    parser.add_argument("--json", action="store_true", help="Imprime el resultado en JSON en la salida estándar.")
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("list", help="Enumera las sesiones de captura.")
    commands.add_parser("frames", help="Lista los fotogramas almacenados de una sesión finalizada.").add_argument("session_id", type=int)
    commands.add_parser("verify", help="Audita el almacén local en modo de solo lectura.").add_argument("session_id", type=int)
    commands.add_parser("status", help="Muestra el estado y los resultados agregados.").add_argument("run_id", type=int)
    for action, description, identifier in (
        ("start", "Crea y procesa una nueva ejecución con ambas herramientas.", "session_id"),
        ("resume", "Continúa una ejecución pendiente o interrumpida.", "run_id"),
        ("retry-errors", "Reintenta una vez los errores de una ejecución terminada.", "run_id"),
    ):
        command = commands.add_parser(action, help=description)
        command.add_argument(identifier, type=int)
        command.add_argument("--authorize-webcam", action="store_true", help="Autoriza procesar tu propia prueba técnica de cámara.")
    return parser.parse_args()


def display_progress(tool: dict) -> None:
    progress = 100 * tool["terminal"] / tool["selected"]
    print(f"{tool['library']} · {tool['terminal']} de {tool['selected']} terminales ({progress:.2f} %) · "
          f"Correctos {tool['ok']} · Sin rostro {tool['no_face']} · Múltiples {tool['multiple_faces']} · "
          f"Errores {tool['error']}", file=sys.stderr, flush=True)


def show(action: str, result, as_json: bool) -> None:
    if as_json:
        print(json.dumps(result, indent=2, ensure_ascii=True, allow_nan=False))
    elif action == "list":
        if not result:
            print("Todavía no hay sesiones de captura.")
        for item in result:
            print(f"Sesión {item['session_id']} · {item['source']} · {item['status']} · {item['stored']} PNG")
    elif action == "verify":
        print(f"Sesión {result['session_id']} · {result['source']} · {result['valid']} de {result['stored']} PNG válidos.")
        print(f"Secuencias {result['first_sequence']} a {result['last_sequence']} · "
              f"{result['sequence_gaps']} huecos · {result['bytes_total']} bytes")
        for item in result["errors"]:
            print(f"Secuencia {item['sequence']} · {item['error']}")
    elif action == "frames":
        print(f"Sesión {result['session_id']} · {result['source']} · {len(result['frames'])} PNG")
        for item in result["frames"]:
            print(f"{item['sequence']} · {item['frame_id']} · {item['captured_at']} · {item['sha256']}")
    else:
        print(f"Ejecución {result['run_id']} · sesión {result['session_id']} · {result['source']} · {result['status']}")
        print(f"Pares terminales {result['terminal_pairs']}/{result['selected']} · "
              f"Entradas confirmadas por ambas herramientas {result['verified_input_pairs']} · "
              f"Pares de emociones utilizables {result['usable_emotion_pairs']}")
        if result["last_error"]:
            print(result["last_error"])
        for tool in result["tools"].values():
            print(f"{tool['library']} · Procesados {tool['processed']} · Pendientes {tool['pending']} · "
                  f"Correctos {tool['ok']} · Sin rostro {tool['no_face']} · Múltiples {tool['multiple_faces']} · "
                  f"Errores {tool['error']}")
            timings = tool["timings"]["inference_ms"]
            if timings:
                print(f"  Inferencia media {timings['mean']:.2f} ms · P95 {timings['p95']:.2f} ms · "
                      f"Etapa {tool['elapsed_ms'] / 1000:.2f} s")


def run(args: argparse.Namespace) -> int:
    database = external_path(args.database)
    root = external_path(args.images)
    if not database.is_file():
        raise ValueError("Indica una base de captura diferida existente.")
    if database.is_relative_to(root):
        raise ValueError("Ubica la base SQLite fuera del directorio de imágenes.")
    readonly = open_readonly(database)
    try:
        require_capture_schema(readonly)
        with Session(readonly) as db:
            if args.action == "list":
                result = list_sessions(db)
            elif args.action == "frames":
                capture, _, frames = capture_context(db, args.session_id)
                result = {"session_id": args.session_id, "source": capture.source,
                          "frames": [input_metadata(frame) for frame in frames]}
            elif args.action == "verify":
                result = verify_capture(db, root, args.session_id)
            elif args.action == "status":
                if not inspect(readonly).has_table("processing_run"):
                    raise ValueError("Todavía no hay ejecuciones de procesamiento.")
                result = summary(db, args.run_id)
                if result["status"] == "running" and not processing_active(database):
                    result["status"] = "interrupted"
                    result["last_error"] = "El proceso terminó sin cerrar la ejecución. Usa resume."
            else:
                if args.action == "start":
                    capture, _, _ = capture_context(db, args.session_id)
                    source = capture.source
                else:
                    if not inspect(readonly).has_table("processing_run"):
                        raise ValueError("Todavía no hay ejecuciones de procesamiento.")
                    source = get_run(db, args.run_id).source
                require_authorization(source, args.authorize_webcam)
                result = None
    finally:
        readonly.dispose()
    if result is None:
        with processing_lock(database):
            engine = open_database(database)
            try:
                prepare_processing_schema(engine)
                provenance = installed_provenance()
                if args.action == "start":
                    run_id = create_run(engine, args.session_id, provenance, authorized=args.authorize_webcam)
                else:
                    run_id = args.run_id
                print(f"Procesando ejecución {run_id} en CPU local.", file=sys.stderr, flush=True)
                result = execute_run(engine, root, run_id, provenance, authorized=args.authorize_webcam,
                                     retry_errors=args.action == "retry-errors", progress=display_progress)
            finally:
                engine.dispose()
    show(args.action, result, args.json)
    return 2 if args.action == "verify" and result["errors"] else 0


def main() -> int:
    try:
        return run(arguments())
    except KeyboardInterrupt:
        print("Procesamiento detenido. Consulta la ejecución y usa resume para continuar.", file=sys.stderr)
        return 130
    except (ValueError, OSError, RuntimeError, SQLAlchemyError) as exc:
        print(f"Error de procesamiento. {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
