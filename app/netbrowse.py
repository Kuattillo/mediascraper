"""Descubrimiento de equipos y recursos SMB de la red local."""
from __future__ import annotations

import ipaddress
import re
import subprocess

TIEMPO = 12


def _run(args: list[str], timeout: int = TIEMPO) -> tuple[int, str]:
    try:
        salida = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
        return salida.returncode, (salida.stdout or "") + (salida.stderr or "")
    except (subprocess.SubprocessError, OSError) as exc:
        return 1, f"{type(exc).__name__}: {exc}"


def hosts() -> list[dict]:
    """Equipos visibles: tabla ARP, NetBIOS del dominio y la puerta de enlace."""
    vistos: dict[str, dict] = {}
    try:
        with open("/proc/net/arp", encoding="utf-8") as fh:
            for linea in fh.read().splitlines()[1:]:
                campos = linea.split()
                if len(campos) < 4:
                    continue
                ip, flags, mac = campos[0], campos[2], campos[3]
                if flags == "0x0" or mac == "00:00:00:00:00:00":
                    continue                      # entrada incompleta
                if ip.startswith("172.") or ip.startswith("127."):
                    continue                      # puentes de docker y loopback
                vistos[ip] = {"ip": ip, "nombre": "", "origen": "arp"}
    except OSError:
        pass
    codigo, salida = _run(["nmblookup", "-d0", "*"], timeout=6)
    if codigo == 0:
        for linea in salida.splitlines():
            m = re.match(r"\s*(\S+)\s+<00>\s+-\s+.*?(\d+\.\d+\.\d+\.\d+)", linea)
            if m:
                nombre, ip = m.group(1), m.group(2)
                if ip.startswith("127."):
                    continue
                entrada = vistos.setdefault(ip, {"ip": ip, "nombre": "", "origen": "netbios"})
                entrada["nombre"] = nombre
    return sorted(vistos.values(), key=lambda x: ipaddress.ip_address(x["ip"]))


def shares(host: str, usuario: str = "", clave: str = "") -> list[dict]:
    """Lista los recursos compartidos de un equipo."""
    args = ["smbclient", "-L", f"//{host}", "-m", "SMB3"]
    if usuario:
        args += ["-U", f"{usuario}%{clave}"]
    else:
        args += ["-N"]
    codigo, salida = _run(args, timeout=20)
    if codigo != 0 and "NT_STATUS" not in salida:
        return []
    salida_recursos = []
    for linea in salida.splitlines():
        m = re.match(r"^\s*(\S+)\s+(Disk|IPC)\b", linea, re.I)
        if not m:
            continue
        nombre = m.group(1)
        if nombre.lower() in ("sharename",):
            continue
        salida_recursos.append({"nombre": nombre, "tipo": m.group(2).lower()})
    return salida_recursos


def test_smb(host: str, recurso: str, usuario: str = "", clave: str = "") -> tuple[bool, str]:
    """Comprueba que el recurso se puede abrir con esas credenciales.

    `recurso` puede ser `MUSIC` o una ruta anidada `users/Carlos/Downloads`: smbclient solo
    admite el nombre del recurso en la URL y el resto como ruta interna.
    """
    recurso = recurso.strip("/")
    partes = recurso.split("/", 1)
    nombre, subruta = partes[0], (partes[1] if len(partes) > 1 else "")
    orden = f"cd \"{subruta}\"; ls" if subruta else "ls"
    args = ["smbclient", f"//{host}/{nombre}", "-m", "SMB3", "-c", orden]
    if usuario:
        args += ["-U", f"{usuario}%{clave}"]
    else:
        args += ["-N"]
    codigo, salida = _run(args, timeout=20)
    if codigo == 0 and "NT_STATUS" not in salida:
        return True, f"Conexión correcta con //{host}/{recurso}"
    error = "desconocido"
    for patron in (r"(NT_STATUS_[A-Z_]+)", r"(mount error\(\d+\)[^\n]*)", r"(Connection refused)"):
        m = re.search(patron, salida)
        if m:
            error = m.group(1)
            break
    traduccion = {
        "NT_STATUS_LOGON_FAILURE": "usuario o contraseña incorrectos",
        "NT_STATUS_ACCESS_DENIED": "acceso denegado",
        "NT_STATUS_BAD_NETWORK_NAME": "el recurso no existe en ese equipo",
        "NT_STATUS_HOST_UNREACHABLE": "el equipo no responde",
        "NT_STATUS_CONNECTION_REFUSED": "el equipo rechaza la conexión (¿SMB desactivado?)",
        "NT_STATUS_IO_TIMEOUT": "el equipo no responde a tiempo",
    }
    detalle = traduccion.get(error, error)
    return False, f"No se pudo conectar: {detalle}"


def test_nfs(host: str, ruta: str) -> tuple[bool, str]:
    """Comprueba que el servidor exporta esa ruta a este equipo."""
    codigo, salida = _run(["showmount", "-e", host], timeout=15)
    if codigo != 0:
        return False, f"No se pudo consultar las exportaciones de {host}"
    exportadas = [l.split()[0] for l in salida.splitlines()[1:] if l.strip()]
    if ruta.rstrip("/") in [e.rstrip("/") for e in exportadas]:
        return True, f"{host} exporta {ruta}"
    return False, (f"{host} no exporta {ruta}. Exporta: "
                   + (", ".join(exportadas) or "ninguna"))
