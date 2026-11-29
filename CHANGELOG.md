# Cambios

## 1.1.0 — 2026-11-29

### Distribución
- Imagen publicada en GitHub Container Registry: `ghcr.io/kuattillo/mediascraper`.
- `docker-compose.prod.yml` para desplegar sin compilar, con `pull_policy: always`.
- Construcción automática multi-arquitectura (amd64/arm64) en cada push a `main` y en cada tag.
- `HEALTHCHECK` y etiquetas OCI para que Dockhand, Portainer o Watchtower detecten versiones nuevas.
- Manual de uso (`MANUAL.md`) y capturas en `docs/`.

## 1.0.0 — 2026-11-29

Primera versión pública.

### Identificación
- Cadena de fuentes: metadatos locales (`.plexmatch`, `tvshow.nfo`, `movie.nfo`) → IMDb vía OMDb → TVDB → TMDB → TVmaze.
- Artwork en español con respaldo en inglés (TMDB, Fanart.tv, TVDB) y selector manual.
- Parser tolerante: `S01E02`, `T03E05`, `1x02`, `Capítulo 7`, carpetas `S01` / `Temporada 3` / `3ª Temporada` / `Show S04`,
  y orden por número inicial o posición para ficheros sin numerar.
- Puntuación por cobertura de longitud: evita falsos positivos por subcadena.

### Organización
- Estructura Plex/Jellyfin con `Season NN` y `Specials`.
- `movie.nfo`, `tvshow.nfo`, NFO por episodio, `poster.jpg`, `fanart.jpg`, `clearlogo.png`, `banner.jpg`, `theme.mp3`.
- Plantillas de renombrado editables con tokens (`{title}`, `{year}`, `{resolution}`, `{source}`, `{vcodec}`, `{acodec}`, `{lang}`…).

### Seguridad
- Nunca borra ni sobrescribe: `conflict` y `duplicate` quedan intactos.
- El renombrado es siempre manual, con alcance global, por ubicación, por título o por selección.
- Ubicaciones marcables como «No renombrar» (solo metadatos).
- Registro de operaciones con deshacer.

### Interfaz
- Biblioteca visual con carátulas, buscador, abecedario y ficha con reparto, equipo y estado por episodio.
- Tareas concurrentes con progreso en directo y cancelación.
- Temas claro / oscuro / OLED y 11 acentos.
