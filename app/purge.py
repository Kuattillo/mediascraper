"""Borrado de títulos: definitivo o a la papelera de la propia biblioteca."""
from __future__ import annotations

import json
import os
import shutil
import time

from . import config

BASURA = ("#recycle", "@eaDir", ".@__thumb", ".trash")


def _es_papelera(ruta: str) -> bool:
    return any(f"/{b}/" in ruta or ruta.endswith(f"/{b}") for b in BASURA)


def _carpeta_titulo(row) -> str:
    """Carpeta que representa el título (serie completa o película)."""
    ruta = row["path"]
    carpeta = os.path.dirname(ruta)
    base = os.path.basename(carpeta).lower()
    # si estamos en una carpeta de temporada, el título es la de arriba
    if base.startswith(("season", "temporada", "temp", "specials")) or \
            (len(base) <= 6 and base[:2] in ("s0", "s1", "s2", "s3", "s4", "s5",
                                             "s6", "s7", "s8", "s9", "t0", "t1",
                                             "t2", "t3", "t4", "t5", "t6", "t7",
                                             "t8", "t9")):
        carpeta = os.path.dirname(carpeta)
    return carpeta


def _tamano(carpeta: str) -> tuple[int, int]:
    total = ficheros = 0
    for base, _dirs, nombres in os.walk(carpeta):
        for n in nombres:
            try:
                total += os.path.getsize(os.path.join(base, n))
                ficheros += 1
            except OSError:
                continue
    return ficheros, total


def previsualizar(file_ids: list[int]) -> list[dict]:
    """Qué se borraría para cada título seleccionado (sin tocar nada)."""
    with config.connect(busy=3000) as conn:
        filas = conn.execute(
            f"SELECT * FROM files WHERE id IN ({','.join('?' * len(file_ids))})",
            file_ids).fetchall() if file_ids else []
        libs = {l["id"]: l for l in config.libraries()}
    vistos: set[str] = set()
    out = []
    for row in filas:
        carpeta = _carpeta_titulo(row)
        if carpeta in vistos:
            continue
        vistos.add(carpeta)
        lib = libs.get(row["root_id"]) or {}
        raiz = (lib.get("path") or "").rstrip("/")
        if not carpeta or not os.path.isdir(carpeta) or _es_papelera(carpeta):
            continue
        if raiz and os.path.normpath(carpeta) == os.path.normpath(raiz):
            # nunca se borra la raíz de una biblioteca
            continue
        ficheros, bytes_ = _tamano(carpeta)
        payload = json.loads(row["payload"] or "{}")
        out.append({
            "id": row["id"],
            "titulo": payload.get("title") or row["title"] or row["name"],
            "carpeta": carpeta,
            "ficheros": ficheros,
            "gb": round(bytes_ / 1024 ** 3, 2),
            "root": row["root_id"],
        })
    return out


def _mover_a_papelera(carpeta: str, raiz: str) -> str:
    sello = time.strftime("%Y%m%d-%H%M%S")
    destino_base = os.path.join(raiz or os.path.dirname(carpeta), ".trash", sello)
    relativa = os.path.relpath(carpeta, raiz) if raiz else os.path.basename(carpeta)
    destino = os.path.join(destino_base, relativa)
    os.makedirs(os.path.dirname(destino), exist_ok=True)
    shutil.move(carpeta, destino)
    return destino


def ejecutar(file_ids: list[int], modo: str = "trash") -> dict:
    """Borra los títulos indicados. `modo`: trash (papelera) o delete (definitivo)."""
    if config.get_setting("delete_enabled", "0") != "1":
        return {"ok": False, "detalle": "el borrado está desactivado en Ajustes"}
    modo = "delete" if modo == "delete" else "trash"
    with config.connect(busy=3000) as conn:
        libs = {l["id"]: l for l in config.libraries()}
    resumen = {"ok": True, "modo": modo, "borrados": [], "errores": [],
               "ficheros": 0, "gb": 0.0}
    for item in previsualizar(file_ids):
        lib = libs.get(item["root"]) or {}
        raiz = (lib.get("path") or "").rstrip("/")
        try:
            if modo == "trash":
                destino = _mover_a_papelera(item["carpeta"], raiz)
                detalle = f"a la papelera: {destino}"
            else:
                shutil.rmtree(item["carpeta"])
                detalle = "borrado definitivo"
            resumen["borrados"].append(item["titulo"])
            resumen["ficheros"] += item["ficheros"]
            resumen["gb"] = round(resumen["gb"] + item["gb"], 2)
            estado = "ok"
        except OSError as exc:
            resumen["errores"].append(f"{item['titulo']}: {exc}")
            detalle = str(exc)[:200]
            estado = "error"
        with config.connect(busy=3000) as conn:
            conn.execute(
                "INSERT INTO ops(ts, action, src, dst, status, detail) VALUES (?,?,?,?,?,?)",
                (time.time(), "borrado", item["titulo"], item["carpeta"], estado, detalle))
            if estado == "ok":
                conn.execute("UPDATE files SET status='ignored', note='borrado'"
                             " WHERE path LIKE ?", (item["carpeta"] + "/%",))
            conn.commit()
    return resumen


# ------------------------------------------------------------------ papelera
def _raiz_de(ruta: str) -> str:
    """Devuelve la biblioteca a la que pertenece una carpeta de la papelera."""
    marca = "/.trash/"
    if marca not in ruta:
        return ""
    return ruta.split(marca, 1)[0]


def listar_papelera() -> list[dict]:
    """Títulos que están en <biblioteca>/.trash/<fecha>/..."""
    salida = []
    for lib in config.libraries():
        raiz = (lib.get("path") or "").rstrip("/")
        base = os.path.join(raiz, ".trash")
        if not os.path.isdir(base):
            continue
        for sello in sorted(os.listdir(base), reverse=True):
            carpeta_sello = os.path.join(base, sello)
            if not os.path.isdir(carpeta_sello):
                continue
            for nombre in sorted(os.listdir(carpeta_sello)):
                ruta = os.path.join(carpeta_sello, nombre)
                if not os.path.isdir(ruta):
                    continue
                ficheros, bytes_ = _tamano(ruta)
                salida.append({
                    "titulo": nombre, "ruta": ruta, "sello": sello,
                    "biblioteca": raiz, "ficheros": ficheros,
                    "gb": round(bytes_ / 1024 ** 3, 2),
                })
    return salida


def restaurar(ruta: str) -> dict:
    raiz = _raiz_de(ruta)
    if not raiz or not os.path.isdir(ruta):
        return {"ok": False, "detalle": "no es una carpeta de la papelera"}
    relativa = ruta.split("/.trash/", 1)[1]
    resto = relativa.split("/", 1)[1] if "/" in relativa else relativa
    destino = os.path.join(raiz, resto)
    if os.path.exists(destino):
        destino = destino + " (restaurado)"
    os.makedirs(os.path.dirname(destino), exist_ok=True)
    try:
        shutil.move(ruta, destino)
    except OSError as exc:
        return {"ok": False, "detalle": str(exc)[:200]}
    return {"ok": True, "destino": destino}


def vaciar(ruta: str) -> dict:
    if "/.trash/" not in ruta or not os.path.isdir(ruta):
        return {"ok": False, "detalle": "no es una carpeta de la papelera"}
    try:
        shutil.rmtree(ruta)
    except OSError as exc:
        return {"ok": False, "detalle": str(exc)[:200]}
    return {"ok": True}
