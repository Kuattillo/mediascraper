#!/bin/sh
# Monta las carpetas de red declaradas y arranca la aplicación con el usuario del host.
set -u

PUID="${PUID:-1000}"
PGID="${PGID:-1000}"
DATOS="${MC_DATA:-/data}"
FICHERO="$DATOS/mounts.json"
LOG="$DATOS/mounts.log"

: > "$LOG" 2>/dev/null || true

di() {
  echo "[montaje] $*"
  echo "$(date '+%Y-%m-%d %H:%M:%S') $*" >> "$LOG" 2>/dev/null || true
}

montar_smb() {
  nombre="$1"; servidor="$2"; recurso="$3"; usuario="$4"; clave="$5"
  destino="/mnt/$nombre"
  mkdir -p "$destino"
  if mountpoint -q "$destino" 2>/dev/null; then
    di "$destino ya estaba montado"
    return 0
  fi
  # credenciales en fichero aparte: comas, espacios o comillas en la contraseña no rompen nada
  cred="/tmp/.cred-$nombre"
  printf 'username=%s\npassword=%s\n' "$usuario" "$clave" > "$cred"
  chmod 600 "$cred"
  for dialecto in 3.0 2.1 1.0; do
    if mount -t cifs "//$servidor/$recurso" "$destino" \
        -o "credentials=$cred,uid=$PUID,gid=$PGID,iocharset=utf8,vers=$dialecto,file_mode=0775,dir_mode=0775,nobrl"; then
      di "SMB //$servidor/$recurso -> $destino (vers=$dialecto)"
      rm -f "$cred"
      return 0
    fi
    di "SMB //$servidor/$recurso falló con vers=$dialecto"
  done
  di "ERROR: no se pudo montar //$servidor/$recurso. Revisa usuario, contraseña y que el recurso exista."
  rm -f "$cred"
  return 1
}

montar_nfs() {
  nombre="$1"; servidor="$2"; ruta="$3"
  destino="/mnt/$nombre"
  mkdir -p "$destino"
  if mountpoint -q "$destino" 2>/dev/null; then
    di "$destino ya estaba montado"
    return 0
  fi
  for opciones in "vers=4.1" "vers=4.0" "vers=3,nolock"; do
    if mount -t nfs -o "rw,soft,timeo=30,$opciones" "$servidor:$ruta" "$destino"; then
      di "NFS $servidor:$ruta -> $destino ($opciones)"
      return 0
    fi
    di "NFS $servidor:$ruta falló con $opciones"
  done
  di "ERROR: no se pudo montar $servidor:$ruta. ¿El servidor permite a este equipo?"
  return 1
}

if [ -f "$FICHERO" ]; then
  di "leyendo $FICHERO"
  TABS=$(printf '\t')
  while IFS="$TABS" read -r tipo nombre servidor ruta usuario clave; do
    case "$tipo" in ""|\#*) continue ;; esac
    case "$tipo" in
      smb) montar_smb "$nombre" "$servidor" "$ruta" "$usuario" "$clave" ;;
      nfs) montar_nfs "$nombre" "$servidor" "$ruta" ;;
      *)   di "tipo desconocido: $tipo" ;;
    esac
  done < "$FICHERO"
else
  di "sin carpetas de red configuradas"
fi

chown -R "$PUID:$PGID" "$DATOS" 2>/dev/null || true

exec gosu "$PUID:$PGID" "$@"
