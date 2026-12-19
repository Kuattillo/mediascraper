"""Gestor de tareas: ejecución inmediata, cola, concurrencia y cancelación."""
from __future__ import annotations

import threading
import time
import uuid
from dataclasses import dataclass, field


class Cancelled(Exception):
    """Se lanza cuando el usuario cancela la tarea en curso."""


@dataclass
class Job:
    id: str
    kind: str
    label: str
    steps: list[str]
    scope: dict
    limit: int | None = None
    status: str = "queued"          # queued | running | done | cancelled | error
    created: float = field(default_factory=time.time)
    started: float | None = None
    finished: float | None = None
    total: int = 0
    done: int = 0
    message: str = ""
    error: str = ""
    log: list = field(default_factory=list)
    _cancel: bool = False

    # ---------------------------------------------------------------- control
    def cancel(self) -> None:
        self._cancel = True
        self.message = "cancelando…"

    def cancelled(self) -> bool:
        return self._cancel

    def check(self) -> None:
        if self._cancel:
            raise Cancelled()

    def set_total(self, n: int) -> None:
        self.total = max(self.total, n)

    def tick(self, n: int = 1, message: str | None = None) -> None:
        self.done += n
        if message:
            self.message = message
        if self.total and self.done % 25 == 0:
            self.check()

    def say(self, text: str) -> None:
        self.message = text
        self.log.append((time.time(), text))
        if len(self.log) > 120:
            self.log = self.log[-120:]

    # ------------------------------------------------------------------ vista
    def as_dict(self) -> dict:
        pct = round(min(100, self.done * 100 / self.total), 1) if self.total else None
        return {
            "id": self.id, "kind": self.kind, "label": self.label, "steps": self.steps,
            "status": self.status, "total": self.total, "done": self.done,
            "percent": pct, "message": self.message, "error": self.error,
            "started": self.started, "finished": self.finished, "scope": self.scope,
            "elapsed": round((self.finished or time.time()) - (self.started or self.created), 1),
            "log": [t for _, t in self.log[-8:]],
        }


LOCK = threading.RLock()
JOBS: dict[str, Job] = {}
QUEUE: list[str] = []
RUNNING: set[str] = set()
MAX_PARALLEL = 3

# kind -> (etiqueta, función que la ejecuta)
RUNNERS: dict = {}


def register(kind: str, runner) -> None:
    RUNNERS[kind] = runner


def enviar_apprise(titulo: str, cuerpo: str, tipo: str = "info") -> bool:
    """Manda un aviso por el Apprise configurado. Devuelve si lo consiguió."""
    try:
        from . import extras2
        extras2.aviso(titulo, cuerpo, tipo)      # también al navegador (avisos locales)
    except Exception:  # noqa: BLE001
        pass
    try:
        from . import config
        url = config.get_setting("apprise_url", "")
        if not url:
            return False
        import httpx
        r = httpx.post(url, json={"title": titulo, "body": cuerpo, "type": tipo}, timeout=8)
        return r.status_code < 400
    except Exception:  # noqa: BLE001
        return False


def _aviso(job: "Job") -> None:
    """Aviso al terminar una tarea: al navegador siempre que importe y, si hay URL, por Apprise."""
    try:
        from . import config
        duracion = (job.finished or time.time()) - (job.started or job.created)
        cuerpo = f"{job.status} · {job.done} elementos · {round(duracion / 60, 1)} min"
        if job.error:
            cuerpo += f"\n{job.error[:300]}"
        try:
            from . import extras2
            if job.status in ("error", "cancelled") or duracion >= 60:
                extras2.aviso(("Tarea " + ("fallida" if job.status == "error" else
                                           "cancelada" if job.status == "cancelled" else "terminada")
                               + ": " + job.label), cuerpo,
                              "warning" if job.status in ("error", "cancelled") else "info")
        except Exception:  # noqa: BLE001
            pass
        url = config.get_setting("apprise_url", "")
        if not url:
            return
        # los fallos se avisan siempre; las tareas correctas, solo si son largas
        if job.status == "done" and duracion < 120 and job.done < 500:
            return
        import httpx
        httpx.post(url, json={"title": f"Mediascraper · {job.label}", "body": cuerpo,
                              "type": "info" if job.status == "done" else "warning"},
                   timeout=8)
    except Exception:  # noqa: BLE001
        pass


def _run(job: Job) -> None:
    with LOCK:
        RUNNING.add(job.id)
        job.status = "running"
        job.started = time.time()
    try:
        RUNNERS[job.kind](job)
        if job.cancelled():
            job.status = "cancelled"
            job.message = "cancelada por el usuario"
        else:
            job.status = "done"
    except Cancelled:
        job.status = "cancelled"
        job.message = "cancelada por el usuario"
    except Exception as exc:  # noqa: BLE001
        job.status = "error"
        job.error = f"{type(exc).__name__}: {exc}"
    finally:
        job.finished = time.time()
        with LOCK:
            RUNNING.discard(job.id)
        _aviso(job)


def _dispatch_loop() -> None:
    while True:
        time.sleep(1.0)
        with LOCK:
            if len(RUNNING) >= MAX_PARALLEL or not QUEUE:
                continue
            jid = QUEUE.pop(0)
            job = JOBS.get(jid)
            if not job or job.status != "queued":
                continue
            threading.Thread(target=_run, args=(job,), daemon=True).start()


def start(kind: str, label: str, steps: list[str], scope: dict,
          limit: int | None = None, queue: bool = False) -> Job:
    job = Job(id=uuid.uuid4().hex[:8], kind=kind, label=label, steps=steps,
              scope=scope, limit=limit)
    with LOCK:
        JOBS[job.id] = job
        # poda de tareas antiguas
        for old in [j for j in JOBS.values() if j.status in ("done", "cancelled", "error")]:
            if time.time() - (old.finished or 0) > 3600:
                JOBS.pop(old.id, None)
        if queue or len(RUNNING) >= MAX_PARALLEL:
            job.status = "queued"
            job.message = "en cola"
            QUEUE.append(job.id)
        else:
            threading.Thread(target=_run, args=(job,), daemon=True).start()
    return job


def get(job_id: str) -> Job | None:
    return JOBS.get(job_id)


def list_jobs() -> list[dict]:
    with LOCK:
        jobs = sorted(JOBS.values(), key=lambda j: j.created, reverse=True)
    active = [j.as_dict() for j in jobs if j.status in ("running", "queued")]
    return active + [j.as_dict() for j in jobs if j.status not in ("running", "queued")][:15]


def cancel(job_id: str) -> bool:
    with LOCK:
        job = JOBS.get(job_id)
        if not job:
            return False
        if job.status == "queued":
            if job_id in QUEUE:
                QUEUE.remove(job_id)
            job.status = "cancelled"
            job.message = "cancelada antes de empezar"
            job.finished = time.time()
            return True
        job.cancel()
        return True


def boot() -> None:
    threading.Thread(target=_dispatch_loop, daemon=True).start()


def probar_aviso() -> dict:
    """Manda un aviso de prueba al Apprise configurado."""
    try:
        from . import config
        url = config.get_setting("apprise_url", "")
        if not url:
            return {"ok": False, "detalle": "Falta la URL de Apprise"}
        import httpx
        r = httpx.post(url, json={"title": "MediaScraper · prueba",
                                  "body": "Aviso de prueba desde Ajustes.", "type": "info"},
                       timeout=8)
        return {"ok": r.status_code < 400, "detalle": f"HTTP {r.status_code}"}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "detalle": str(exc)[:150]}
