#!/bin/sh
# Monta las carpetas de red declaradas y arranca la aplicación con el usuario del host.
set -e

PUID="${PUID:-1000}"
PGID="${PGID:-1000}"
DATOS="${MC_DATA:-/data}"
FICHERO="$DATOS/mounts.json"

montar() {
  nombre="$1"; tipo="$2"; servidor="$3"; ruta="$4"; usuario="$5"; clave="$6"
  destino="/mnt/$nombre"
  mkdir -p "$destino"
  # ya montado (reinicio del contenedor): no se toca
  if mountpoint -q "$destino" 2>/dev/null; then
    echo "[montaje] $destino ya estaba montado"
    return 0
  fi
  case "$tipo" in
    smb)
      opciones="username=$usuario,password=$clave,uid=$PUID,gid=$PGID,iocharset=utf8,vers=3.0,file_mode=0775,dir_mode=0775,nobrl"
      if mount -t cifs "//$servidor/$ruta" "$destino" -o "$opciones"; then
        echo "[montaje] SMB //$servidor/$ruta -> $destino"
      else
        echo "[montaje] ERROR al montar SMB //$servidor/$ruta" >&2
      fi
      ;;
    nfs)
      if mount -t nfs -o vers=4,rw,soft,timeo=30 "$servidor:$ruta" "$destino"; then
        echo "[montaje] NFS $servidor:$ruta -> $destino"
      else
        echo "[montaje] ERROR al montar NFS $servidor:$ruta" >&2
      fi
      ;;
    *) echo "[montaje] tipo desconocido: $tipo" >&2 ;;
  esac
}

if [ -f "$FICHERO" ]; then
  echo "[montaje] leyendo $FICHERO"
  # formato: una línea por recurso, campos separados por tabulador:
  # tipo<TAB>nombre<TAB>servidor<TAB>ruta<TAB>usuario<TAB>clave
  while IFS='	' read -r tipo nombre servidor ruta usuario clave; do
    case "$tipo" in ""|\#*) continue ;; esac
    montar "$nombre" "$tipo" "$servidor" "$ruta" "$usuario" "$clave"
  done < "$FICHERO"
else
  echo "[montaje] sin carpetas de red configuradas"
fi

chown -R "$PUID:$PGID" "$DATOS" 2>/dev/null || true

exec gosu "$PUID:$PGID" "$@"
