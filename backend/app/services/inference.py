import base64
import json
import logging
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from pathlib import Path
from queue import Empty, Queue
from threading import Lock, Thread
from time import perf_counter

from backend.app.services.frames import SharedFrame

ROOT = Path(__file__).resolve().parents[3]
logger = logging.getLogger(__name__)
TOOLS = {
    "pyfeat": ("Py-Feat", "2.1.5 / Detectorv2 v28 + RetinaFace R34 / PyTorch CPU"),
    "emotiefflib": ("EmotiEffLib", "1.1.1 / mbf_va_mtl ONNX CPU + YuNet 2023mar"),
}


class Worker:
    def __init__(self, tool: str):
        self.tool = tool
        self.process = None
        self.responses = None
        self.requests = None
        self.writer = None
        self.reader = None
        self.state_lock = Lock()
        self.state = {"status": "uninitialized", "setup_ms": None, "warmup_ms": None, "detail": None}

    def set_state(self, **values) -> None:
        with self.state_lock:
            self.state.update(values)

    def snapshot(self) -> dict:
        with self.state_lock:
            if self.state["status"] == "ready" and (self.process is None or self.process.poll() is not None):
                self.state.update(status="error", detail="El worker se detuvo. Vuelve a prepararlo.")
            return {"tool": TOOLS[self.tool][0], **self.state}

    def open(self) -> None:
        python = ROOT / f".venv-{self.tool}" / "Scripts" / "python.exe"
        self.process = subprocess.Popen(
            [str(python), "-u", "-m", "backend.workers.serve", self.tool, str(ROOT / "data" / "models")],
            cwd=ROOT, env={**os.environ, "HF_HUB_OFFLINE": "1"}, stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, encoding="utf-8",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        self.responses = Queue()
        self.requests = Queue(maxsize=1)
        self.writer = Thread(target=self.write_requests, args=(self.process.stdin, self.requests, self.responses),
                             daemon=True)
        self.reader = Thread(target=self.read_responses, args=(self.process.stdout, self.responses), daemon=True)
        self.writer.start()
        self.reader.start()

    @staticmethod
    def write_requests(stream, requests, responses) -> None:
        try:
            while (packet := requests.get()) is not None:
                stream.write(packet)
                stream.flush()
                packet = None
        except OSError:
            responses.put(None)

    @staticmethod
    def read_responses(stream, responses) -> None:
        try:
            for line in stream:
                responses.put(line)
        except UnicodeError:
            pass
        finally:
            responses.put(None)

    def close(self) -> None:
        if self.process is None:
            return
        process, self.process = self.process, None
        if process.poll() is None:
            with suppress(ProcessLookupError):
                process.kill()
        process.wait()
        self.requests.put(None)
        self.writer.join()
        self.reader.join()
        with suppress(OSError):
            process.stdin.close()
        process.stdout.close()

    def exchange(self, packet: str) -> dict:
        if self.process is None or self.process.poll() is not None:
            self.close()
            self.open()
        self.requests.put(packet)
        line = self.responses.get(timeout=45)
        if line is None:
            raise RuntimeError("El worker terminó sin responder")
        result = json.loads(line)
        if not isinstance(result, dict) or result.get("tool") != self.tool:
            raise ValueError("Respuesta inválida del worker")
        return result

    def prepare(self) -> dict:
        label, model = TOOLS[self.tool]
        self.set_state(status="loading", detail=None)
        try:
            result = self.exchange('{"operation":"prepare"}\n')
            if result.get("operation") != "prepare" or result.get("status") not in ("ready", "error"):
                raise ValueError("El worker no confirmó la preparación")
        except (OSError, ValueError, RuntimeError, Empty) as exc:
            result = self.transport_error(exc)
        self.set_state(status=result["status"], detail=result.get("detail"),
                       setup_ms=result.get("setup_ms"), warmup_ms=result.get("warmup_ms"))
        return {**result, "tool": label, "model": model}

    def transport_error(self, exc: Exception) -> dict:
        self.close()
        detail = "Tiempo de espera agotado" if isinstance(exc, Empty) else str(exc)
        return {"status": "error", "detail": detail[:500]}

    def predict(self, frame: SharedFrame, packet: str) -> dict:
        started = perf_counter()
        label, model = TOOLS[self.tool]
        self.set_state(status="processing", detail=None)
        try:
            result = self.exchange(packet)
            if result.get("status") not in ("ok", "no_face", "multiple_faces", "error"):
                raise ValueError("Respuesta inválida del worker")
            if (result.get("frame_id"), result.get("sha256"),
                    result.get("captured_at")) != (frame.frame_id, frame.sha256, frame.captured_at):
                raise ValueError("El worker no confirmó la identidad del fotograma")
        except (OSError, ValueError, RuntimeError, Empty) as exc:
            result = self.transport_error(exc)
        elapsed = (perf_counter() - started) * 1000
        result.update(tool=label, model=model, worker_ms=elapsed)
        if result.get("execution_ms") is not None:
            result["ipc_ms"] = max(0, elapsed - result["execution_ms"])
        self.set_state(status="error" if result["status"] == "error" else "ready", detail=result.get("detail"))
        return result


class Coordinator:
    def __init__(self):
        self.slot = Lock()
        self.workers = [Worker(tool) for tool in TOOLS]
        self.pool = ThreadPoolExecutor(max_workers=len(self.workers))

    def predict(self, frame: SharedFrame) -> list[dict]:
        packet = json.dumps({
            "frame_id": frame.frame_id, "captured_at": frame.captured_at,
            "sha256": frame.sha256, "original": base64.b64encode(frame.original).decode("ascii"),
        }) + "\n"
        return self.run_pair(lambda worker: worker.predict(frame, packet))

    def prepare(self) -> list[dict]:
        return self.run_pair(Worker.prepare)

    def snapshot(self) -> list[dict]:
        return [worker.snapshot() for worker in self.workers]

    def run_pair(self, operation) -> list[dict]:
        calls = [self.pool.submit(operation, worker) for worker in self.workers]
        results = []
        for worker, call in zip(self.workers, calls, strict=True):
            try:
                results.append(call.result())
            except Exception as exc:
                logger.exception("Unexpected failure in worker %s", worker.tool)
                label, model = TOOLS[worker.tool]
                worker.set_state(status="error", detail=f"Error de transporte: {type(exc).__name__}")
                results.append({"tool": label, "model": model, "status": "error",
                                "detail": f"Error de transporte: {type(exc).__name__}"})
        return results

    def close(self) -> None:
        self.pool.shutdown()
        for worker in self.workers:
            worker.close()
