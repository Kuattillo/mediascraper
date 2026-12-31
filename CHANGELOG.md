# Cambios

## 3.25.0 — 2026-12-25

### Correcciones
- **«Refrescar biblioteca» con «Todas» respeta el filtro de tipo/audiencia**: al tener
  seleccionado, por ejemplo, *Películas* (o *Series*, *Infantil*…), el selector «Todas · N
  ubicaciones» abarca solo esas ubicaciones; antes la tarea se lanzaba sin alcance y recorría
  todas las bibliotecas, incluidas las de series. Ahora se envía la lista explícita de
  ubicaciones visibles (`libraries: [...]`), el diálogo, el toast, la etiqueta de la tarea y el
  tooltip del botón indican exactamente qué conjunto se va a revisar.
- Los botones globales de la cabecera (*Escanear*, *Identificar*, *Planificar*) llevan ahora
  texto de ayuda explícito de que actúan sobre todas las bibliotecas, para distinguirlos de
  «Refrescar biblioteca».
- El mensaje de la tarea de escaneo dice «escaneando todas las bibliotecas» solo cuando
  realmente se recorren todas; si es un subconjunto, enumera las etiquetas.

## 3.24.0 — 2026-12-25

### Correcciones
- **La interfaz vieja se recarga sola tras una actualización**: si la pestaña abierta tiene una
  versión distinta de la que está corriendo en el servidor, la página lo detecta en su sondeo
  habitual (cada 2 s) y se recarga. Si hay un campo con foco o un diálogo abierto, en lugar de
  recargar de golpe muestra un aviso «Hay una versión nueva de la interfaz» con botón
  *Recargar ahora*. El HTML se sirve con `Cache-Control: no-store` y la versión incrustada, y
  `/api/jobs` devuelve la versión del servidor. Esto evita que una pestaña antigua siga lanzando
  acciones con el comportamiento de la versión anterior (p. ej. el viejo «Refrescar biblioteca»
  que ignoraba la ubicación elegida).
- **Mensajes de escaneo fieles a lo que se escanea**: durante un escaneo limitado a una
  ubicación la tarea muestra «escaneando <nombre de la ubicación>» y «recorriendo <etiqueta>»,
  y en un escaneo completo «escaneando todas las bibliotecas».

## 3.23.0 — 2026-12-19

### Novedades
- **«Refrescar biblioteca» respeta la ubicación seleccionada**: si en Biblioteca hay una
  ubicación elegida en el selector, el botón escanea, identifica, scrapea episodios y planifica
  **solo esa ubicación**; con «Todas las ubicaciones» se ejecuta sobre todas, como antes. El
  aviso de confirmación, el aviso flotante y el texto de ayuda del botón indican sobre qué se
  va a actuar.
- El botón «Actualizar esta ubicación» (duplicado de la misma acción) desaparece de la barra.

## 3.22.0 — 2026-12-19

### Novedades
- **Créditos pasa a tener pestaña propia** en la navegación lateral (justo debajo de Ajustes):
  misma tarjeta con versión, «Hecho con», datos de terceros y los cuatro accesos de contacto
  (GitHub, Telegram, correo e incidencias). Ya no está dentro de Ajustes.

### Correcciones
- **Ajustes sin desborde horizontal**: la rejilla de tarjetas de Ajustes desbordaba en ventanas
  de menos de ~1600 px (aparecía scroll horizontal y la columna derecha quedaba cortada). Ahora
  las columnas usan `minmax(0, 1fr)`, los campos se encogen y las filas se envuelven; por debajo
  de 1100 px pasa a una sola columna. Comprobado sin desborde a 1920, 1600, 1366 y 1280 px.

## 3.21.0 — 2026-12-19

### Novedades
- **Créditos y contacto** (última tarjeta de Ajustes): nombre y versión del programa, quién lo ha
  hecho y con qué (Hermes Agent · DeepSeek · Pulse Core · FastAPI/SQLite/FFmpeg), datos de
  terceros (TMDB, TVDB, Fanart.tv, OMDb, OpenSubtitles · Radarr, Sonarr, qBittorrent, Plex,
  Jellyfin, Emby) y botones de contacto: GitHub del proyecto, Telegram (@Kuatto), correo e
  incidencias/sugerencias. La versión se rellena sola; los enlaces abren en pestaña nueva.

## 3.20.0 — 2026-12-19

### Correcciones
- **Ficheros borrados que seguían apareciendo**: al reemplazar ficheros de una serie o película,
  los antiguos (marcados como `missing` por el escaneo) ya no se listan en la ficha del título ni
  en el estado «Todos» de Pendientes; tampoco cuentan como episodios presentes para calcular los
  faltantes. Se añade en Pendientes el estado **«Perdidos (borrados del disco)»** para consultarlos
  aparte. Los ficheros que reaparecen en su sitio vuelven solos al catálogo (`matched`/`new`) al
  comprobar la carpeta.
- **Nombres de episodio sin actualizar tras comprobar o scrapear**:
  - «Comprobar cambios» / botón *Refrescar* de la selección ahora, tras emparejar los nuevos,
    descarga también los datos de episodios de las series tocadas (título, sinopsis, fecha y
    miniatura de cada episodio) y recalcula el plan.
  - «Scrapear seleccionados» baja antes los datos de episodios y luego escribe NFO/artwork, de
    modo que los episodios nuevos se muestran con su nombre.
  - La ficha se recarga cuando termina el trabajo de scrapeo (antes se reabría a los 5 s fijos,
    aunque la tarea siguiera en marcha); el paso de episodios respeta los ficheros seleccionados.

## 3.19.1 — 2026-12-19

### Correcciones
- **Ventanas de episodios y de fichas de actores**: ahora dejan un margen superior de unos 3 cm
  (112 px; 2 cm / 76 px en pantallas bajas o estrechas) y ~1,5 cm por abajo, de modo que la ficha
  empieza más abajo en pantalla y nunca queda cortada por arriba. La altura máxima se calcula
  sobre el hueco disponible y la lista sigue desplazándose dentro de la ventana.

## 3.19.0 — 2026-12-19

### Novedades
- **Fichas de actores y directores sin desbordes**: la ventana de filmografía ya no se sale por
  arriba ni por abajo. La cabecera (foto, nombre, biografía resumida a 4 líneas) queda fija,
  la lista de series y películas se desplaza dentro de la ventana y el botón de cerrar siempre
  está visible en la esquina. Se adapta a ventanas pequeñas.
- **Iconos en todos los botones**: cada botón de función del programa (escaneo, identificación,
  refrescar, guardar, borrar, papelera, etiquetar, subtítulos, Radarr/Sonarr, análisis, ajustes,
  etc.) lleva un icono vectorial acorde con su función. Los botones que se crean dinámicamente
  también se decoran solos, y los controles que ya son icono (navegación lateral, cerrar, tamaño
  de carátula P/M/G) se mantienen como estaban.

## 3.18.1 — 2026-12-19

### Correcciones
- **Subtítulos de OpenSubtitles**: la búsqueda no seguía la redirección canónica del API
  (301), así que se quedaba sin resultados aunque la clave fuese válida; ahora sigue la
  redirección y lee el resultado.
- **Diagnóstico real de OpenSubtitles**: los trabajos de subtítulos y la prueba de la clave
  muestran el motivo exacto que devuelve el servicio (p. ej. *403 You cannot consume this
  service*, límite de intentos 429, credenciales rechazadas) en lugar de un aviso genérico.
- Aviso si la clave pegada parece un **token de sesión (JWT)** en vez de la API Key, con
  recordatorio de dónde está la API Key (opensubtitles.com → perfil → API Consumers) y de
  que usuario/contraseña también son necesarios para descargar.
- La descarga individual (`POST /api/subtitles`) devuelve el motivo cuando no se descarga nada.

## 3.18.0 — 2026-12-19

### Novedades
- **Tamaño de carátulas en español**: los botones pasan de S/M/L a **P/M/G** (Pequeñas, Medianas, Grandes).
- **Continuar viendo y abandonadas** (Análisis): series empezadas sin terminar según Plex/Jellyfin/Emby,
  con lo que llevas visto y lo que falta; las que llevan más de N meses sin tocarse (ajustable) salen
  como abandonadas. Botón *Actualizar visto* para releer los servidores.
- **Filmografía incompleta** (Análisis): películas de tus directores (créditos de TMDB) que no tienes,
  con botón para pedirlas a Radarr.
- **Recomendaciones por similitud** (Análisis): lo que TMDB recomienda a partir de tus títulos con
  nota ≥ 7 que aún no tienes, ordenado por cuántas veces aparece; se piden a Radarr o Sonarr.
- **Descuadre con Radarr/Sonarr** (Descargas): títulos de la biblioteca sin monitorizar y títulos en
  Radarr/Sonarr sin ficheros.
- **Títulos sueltos** (Análisis): películas fuera de su carpeta (raíz de la biblioteca o carpeta
  compartida) con propuesta de destino y *Mover seleccionados* (mueve dentro de la biblioteca, no borra).
- **Etiquetas personales**: marca títulos (en la ficha o en lote desde la barra de selección),
  filtro por etiqueta en la biblioteca y se ven en la tarjeta.
- **Planificador por horas**: copia de seguridad, foto de espacio e informe con hora fija
  (Ajustes → Barrido automático).
- **API para integraciones**: token `X-API-Key` (o `?token=`) con `/api/ext/status`,
  `/api/ext/scan`, `/api/ext/request`, `/api/ext/retry`, y **webhook** `/api/webhook/arr` para
  Radarr/Sonarr (avisa al importar y lanza un escaneo suave). Token renovable desde Ajustes.
- **Abrir en Plex / Jellyfin** desde la ficha (enlace a la búsqueda del título en cada servidor).
- **Bitrate bajo** (Idiomas): ficheros con poco bitrate para su resolución usando tamaño y duración
  (probe_cache; avisa si aún no hay duraciones y ofrece analizar idiomas).
- **Subtítulos en inglés** además de los de español (botón *Subs EN que faltan*); los subtítulos
  «forzados» ya no cuentan como subtítulo completo de un idioma.
- **Avisos en el navegador**: notificaciones del sistema al terminar/fallar tareas y en los avisos
  de Apprise (requiere HTTPS o localhost y el permiso del navegador; preferencia en Ajustes).
- **Aniversarios** (Análisis): títulos que cumplen años redondos (5, 10, 15, 20, 25, 30, 40, 50).
- **Series al día** (Descargas): series de Sonarr con todos los episodios descargados y aún
  monitorizadas, con opción de quitarles la monitorización (no borra nada).

### Correcciones
- `restaurar_backup` y el planificador usan `int(float())` para ajustes que pueden venir con decimales.
- Las rutas `/api/...` de TMDB van en la misma sesión que el resto (sin peticiones duplicadas).

## 3.17.0 — 2026-12-18

### Novedades
- **Guarda de espacio**: si un disco baja del umbral configurado, pausa todas las descargas en
  qBittorrent y avisa por Apprise; las reanuda cuando el espacio se recupera. La dirección de
  qBittorrent se toma de Ajustes o, si no está, del cliente de descarga de Radarr/Sonarr.
  Ajustes → *Disco y descargas* (umbral de pausa y de reanudación, aviso de disco ocupado,
  minutos para considerar una descarga atorada, botón «Comprobar ahora»).
- **Importaciones bloqueadas**: en Descargas, lista de las bloqueadas con el título que les
  corresponde (por nombre, por claves de MediaScraper o buscando en TMDB) y sus episodios;
  **Revisar bloqueados** y **Arreglar seleccionados** mandan a Sonarr/Radarr un `ManualImport`
  con el título y episodios correctos.
- **Sagas incompletas** (Análisis): consulta las colecciones de TMDB de las películas de la
  biblioteca y lista las que tienen entregas sin tener, con botón para pedirlas a Radarr.
- **Calidad** (Análisis): resolución por título según el nombre; cuenta los títulos en 1080p,
  720p, 480p, 2160p y los que no lo indican; los de 480p/720p salen en la lista y las películas
  se pueden pedir como mejora a Radarr.
- **Disco frente a Plex/Jellyfin** (Análisis): compara los ficheros de disco con los indexados
  por cada servidor y lista los que el servidor no ha visto.
- **Nota de TMDB** junto a cada carátula y filtro de biblioteca por nota (≥7, ≥6, ≥5, <5).
- **Vistas guardadas** en la biblioteca: guarda filtros y nota con un nombre y se aplican con un
  clic.
- **Descargas atoradas** (Descargas): detecta descargas sin progreso en N minutos y avisa por
  Apprise una sola vez.
- **Purgado de la papelera** a los N días (desactivado por defecto) y **restaurar una copia de
  seguridad** desde la interfaz, con copia del estado actual antes de pisar.
- Salidas de audio: el análisis de salud marca **sin audio** además de «sin vídeo».
- `.plexmatch` se escribe junto al NFO de cada título (si no existe), para que Plex case la
  carpeta con el título correcto sin renombrar nada.
- El botón Guardar de *Claves de API* hacía nada (el id estaba duplicado); ahora guarda igual que el otro.

## 3.16.1 — 2026-12-18

### Correcciones
- **Títulos partidos en dos fichas** (p. ej. *Scrubs (2026)*): la agrupación de la biblioteca usaba
  el título del proveedor; cuando TMDB pasó de «Scrubs» a «Scrubs (2026)», los episodios nuevos
  salían en otra tarjeta. Ahora manda la clave canónica (`media_key`).
- **Claves antiguas no canónicas** (`tvdb:tmdb-…`, `tmdb:tmdb-…`): 22 filas renombradas a su
  forma canónica (`series:tmdb-…`), con copia de la base de datos antes de tocarla. Afectaba
  a *Scrubs (2026)* (14 fichas), una serie TMDB y una película.
- **`theme.mp3` fuera del catálogo**: 481 filas de tema musical que quedaban como «títulos»
  (algunas con clave `mb:`) pasan a ignoradas con `media_key` vacío.
- La búsqueda global (Ctrl+K) filtra ahora por estado, como la biblioteca: no lista fichas
  ignoradas, perdidas ni temas musicales.

## 3.16.0 — 2026-12-18

### Novedades
- **Evolución del espacio**: foto diaria de bytes indexados y espacio libre por biblioteca;
  gráfica de 90 días en Análisis → Espacio con **crecimiento al día** y **días que quedan** al
  ritmo actual.
- **Residuos**: rastreo de las bibliotecas (muestras, descargas a medias, ficheros vacíos,
  `.nfo` huérfanos y carpetas vacías) con vista previa y **Mover a papelera** (`.trash`, nunca
  borrado definitivo). En la prueba: 137 restos, 0,41 GB, 96 s.
- **Subtítulos en español que faltan**: botón que recorre OpenSubtitles para los vídeos sin
  subtítulo ES junto al fichero (200 por pasada, en segundo plano).
- **Pedir faltantes a Sonarr en bloque**: desde Análisis, consulta las 319 series incompletas,
  muestra la lista y lanza `MissingEpisodeSearch` solo en las que Sonarr tiene y les faltan
  episodios; las que no están en Sonarr se informan.
- **Búsqueda global (Ctrl+K)**: títulos, personas y ficheros en un cuadro único con salto
  directo a la ficha.
- **Informe periódico por Apprise** (cada día, semana o mes): novedades de 7 días, series con
  episodios pendientes, importaciones bloqueadas y espacio libre más bajo.
- **Ventana horaria** del barrido automático y **copias de seguridad** diarias (8 últimas).

## 3.15.0 — 2026-12-18

### Novedades
- **Análisis** (pestaña nueva):
  - **Espacio**: ocupación por biblioteca (con lo libre de cada montaje) y los 25 títulos más
    pesados. En la prueba salieron 52 TB indexados.
  - **Limpieza guiada**: cruza lo visto en Plex, Jellyfin y Emby (todos los usuarios de cada
    Jellyfin/Emby) y propone candidatos —*nunca vista* o *abandonada hace más de 12 meses*— con
    su peso. Un botón los manda a la papelera `.trash` tras confirmar. El cálculo de lo visto se
    hace en segundo plano y se guarda en `watch_state.json` (6 h de validez).
  - **Duplicados físicos**: ficheros del mismo tamaño (>200 MB) con las rutas y lo que se
    recuperaría.
  - **Idiomas**: job que analiza con ffprobe las pistas de audio/subtítulos (400 ficheros por
    pasada) y lista los títulos sin audio o sin subtítulos en español.
- **Descargas**: enlace directo a la ficha del título en Sonarr/Radarr y botón **Reintentar
  importación** (`ProcessMonitoredDownloads`) en las instancias con bloqueos.
- **Ventana horaria** para el barrido automático (p. ej. 02:00–07:00).
- **Copias de seguridad**: copia diaria de la base de datos (8 últimas), botón para crear una
  ahora, descarga de cada copia y **exportar/importar configuración** en JSON.

## 3.14.0 — 2026-12-18

### Novedades
- **Próximamente**: nueva pestaña con el calendario de Sonarr y Radarr (14 días): qué se emite
  cada día, con carátula y estado *Descargado / Pendiente / No monitorizado*.
- **Descargas**: nueva pestaña con la cola real agrupada por descarga (no una fila por episodio),
  los **bloqueos de importación con su motivo** y el **espacio libre** de cada carpeta raíz
  (aviso en ámbar por debajo del 20 % y en rojo por debajo del 10 %).
- **Faltantes → Sonarr**: en la ficha de una serie (y en la barra de selección) lanza
  `MissingEpisodeSearch` solo si hay temporadas incompletas. Busca la serie por TVDB o, si no
  hay, por TMDB; si no está en Sonarr lo dice y sugiere pedirla.
- **Avisos**: la URL de Apprise se prueba desde Ajustes con **Probar aviso**; los fallos de una
  tarea se avisan siempre (antes solo si duraban más de dos minutos) y el aviso incluye el error.
- **Instalable (PWA)**: manifiesto, iconos 192/512 y service worker con caché de reserva
  (requiere HTTPS o localhost para instalarse).
- **Atajos de teclado**: `/` enfoca la búsqueda, `1`–`9` cambian de sección, `Esc` cierra ficha,
  visor de cartel o diálogo.
- Las tarjetas de biblioteca incluyen ahora sus identificadores (`ids`) para las acciones con
  Radarr/Sonarr.

## 3.13.0 — 2026-11-29

### Interfaz
- **Barras laterales redimensionables**: la de secciones (200–430 px) y la de actividad
  (240–560 px) se ajustan arrastrando su borde; doble clic devuelve el ancho por defecto y el
  tamaño se recuerda por navegador.
- **Tamaño de carátulas**: selector S / M / L en la cabecera de Biblioteca, que cambia la rejilla
  de 9 a 7 o 5 columnas según la pantalla. Se recuerda entre sesiones.
- La hoja de estilos se sirve con identificador de versión para que el navegador no use copias
  antiguas en caché.

## 3.12.1 — 2026-11-29

### Rendimiento
- **La rejilla tardaba segundos en pintarse**: por cada título se abría una conexión a SQLite para
  comprobar si su carpeta era compartida (arte por fichero) y otra para leer un ajuste. Con 313
  títulos eran ~600 conexiones; con la biblioteca entera, 20 segundos.
  Ahora el mapa de carpetas compartidas se calcula con **una sola consulta** y el ajuste de música
  se lee una vez por carga.

  Medido en producción: una biblioteca de 313 títulos pasa de **4,0 s a 0,24 s**; todas las series
  adultas, de **20,7 s a 0,7 s**.

## 3.12.0 — 2026-11-29

### Radiografía de la 3.12
- **Resultados de Radarr/Sonarr en rejilla**: la ventana pasa a 900 px y las coincidencias se
  reparten en **dos o tres columnas** según el ancho; la lista tiene su propio scroll y los
  botones de abajo (Pedir, Cancelar) quedan siempre visibles.
- **Tamaño del texto** en Ajustes → Estudio de aspecto: 80 %–130 %, aplicado proporcionalmente a
  toda la interfaz (se suma al selector de tipografía que ya había).
- **Cartel a tamaño real**: al pulsar la carátula en la ficha de una serie o película se abre a
  pantalla completa, con botón de cierre y sin salir de la sección.

## 3.11.3 — 2026-11-29

### Radarr y Sonarr
- **Anular una petición**: tras enviarla se ofrece «Anular petición», que retira las descargas de
  la cola (parándolas en el cliente) y borra el título del programa. Queda registrado en Historial.
- El botón de cierre del diálogo pasa a llamarse **Cancelar**: cierra sin encargar nada.
- Corregido: si se desmarcaba «Monitorizar y descargar», la comprobación posterior volvía a
  marcarlo. Ahora se respeta la elección.

## 3.11.2 — 2026-11-29

### Radarr y Sonarr
- El diálogo de petición va **por pasos**: primero instancia, carpeta destino, perfil y la casilla
  **«Monitorizar y descargar»**; la búsqueda está deshabilitada hasta que hay destino elegido y los
  resultados solo aparecen después de pulsarla.
- La ventana es más ancha y la lista de resultados tiene su propio scroll, así que **ya no tapa**
  los selectores.
- Si se desmarca «Monitorizar», el título se añade sin buscarlo ni descargarlo.

## 3.11.1 — 2026-11-29

### Correcciones
- **Las series se creaban sin monitorizar**: el alta enviaba `addOptions.monitor = "none"`, que
  Sonarr interpreta como «no monitorizar nada» e ignora las temporadas marcadas. Ahora se omite y
  la serie nace monitorizada con las temporadas elegidas (verificado contra Sonarr 5: serie
  `monitored: true`, temporada 1 `monitored: true`).
- Tras el alta se **comprueba y corrige** el estado con un `PUT` si hiciera falta.
- Se elimina el lanzamiento duplicado de búsqueda: la hace Radarr/Sonarr con `addOptions`, no el
  programa por su cuenta (podía encolar dos veces el mismo paquete).

## 3.11.0 — 2026-11-29

### Buscador de la biblioteca
- **Resultados que aparecían y desaparecían**: cada pulsación lanzaba una consulta sin orden; la
  respuesta de una búsqueda anterior podía llegar tarde y pisar la rejilla. Ahora cada consulta
  lleva un número de secuencia y las respuestas viejas se descartan.
- Antirrebote de 250 ms que no repite la consulta si el texto no ha cambiado, indicador
  «buscando…» mientras se resuelve y protección si la API falla (antes rompía el pintado).
- El desplegable de ubicaciones ya no reinicia la selección si aún no hay datos de bibliotecas.

### Radarr y Sonarr
- Los encargos se dan de alta **monitorizados** (película completa; en series, las temporadas
  marcadas).
- El diálogo de petición incluye **selector de carpeta y de perfil de calidad** con las opciones
  reales de cada instancia, y se envían en el encargo.

## 3.10.3 — 2026-11-29

### Correcciones
- **«Actualizar esta ubicación» ya no reescribe metadatos**: se le quita el paso `metadata`, que
  volvía a generar NFO y arte de hasta 2.000 fichas ya procesadas. Ahora solo escanea, empareja lo
  nuevo, scrapea sus episodios y replanifica.
- **El artwork nunca sobrescribe lo existente**, tampoco en «Artwork completo»: añade lo que falte
  (cartel, fondo, logo, banner, extrafanart) y respeta las imágenes que ya hubiera.

## 3.10.2 — 2026-11-29

### Correcciones
- **El refresco de Jellyfin 12 fallaba con 401**: esa versión ya no acepta la cabecera
  `X-Emby-Token` y exige `Authorization: MediaBrowser Token="…"`. El refresco prueba ahora las
  dos formas, la moderna primero. Emby se beneficia del mismo arreglo.

## 3.10.1 — 2026-11-29

### Correcciones
- El refresco manual de servidores no dejaba rastro en Historial: faltaba confirmar la transacción
  que inserta el registro.

## 3.10.0 — 2026-11-29

### Servidores multimedia
- **Emby** entra como tipo de servidor (comparte API con Jellyfin: `/System/Info` y
  `/Library/Refresh`).
- **Refresco automático tras el barrido**: cuando la pasada detecta títulos nuevos y los empareja,
  se envía la orden de refresco a Plex, Jellyfin y Emby, y queda registrado en Historial con el
  resultado de cada instancia. Se puede desactivar en Ajustes.
- Botón **Refrescar bibliotecas** para lanzarlo a mano.

## 3.9.3 — 2026-11-29

### Artwork
- **Arte individual para ficheros sueltos**: cuando una carpeta contiene varios títulos (por
  ejemplo `/mnt/video/Cortos`), el arte se guarda junto a cada fichero como
  `Nombre -poster.jpg`, `-fanart.jpg`, `-logo.png` y `-banner.jpg`, en lugar de un único
  `poster.jpg` compartido. Es la convención que ya usa Plex con ficheros sueltos.
- La rejilla detecta ese arte por fichero y deja de marcar «SIN CARTEL» cuando lo tiene.

## 3.9.2 — 2026-11-29

### Correcciones
- La rejilla daba por bueno el índice del último escaneo aunque dijera «sin cartel», sin volver a
  mirar el disco: una serie con el póster recién descargado seguía marcada como **SIN CARTEL**
  hasta el siguiente barrido. Ahora, si el índice no tiene cartel, se comprueba el disco.

## 3.9.1 — 2026-11-29

### Correcciones
- **«SIN CARTEL» seguía apareciendo tras descargar el artwork**: la rejilla usaba una caché de dos
  minutos por carpeta que nadie invalidaba. Ahora se limpia al terminar cualquier tarea que escriba
  imágenes, y la rejilla se recarga al acabar el trabajo.
- El **barrido programado descarga el artwork que falte** de las series y películas nuevas: el paso
  `artwork` entra en la tarea periódica, entre el scrapeo de episodios y la planificación.

## 3.9.0 — 2026-11-29

### Infuse y proxy inverso
- **Infuse** entra en Servidores multimedia (token opcional). Al refrescar, el programa refresca
  Plex y Jellyfin, que es de donde Infuse lee; su API no permite otra cosa y la interfaz lo dice.
- Las URL admiten **https** y **subcarpeta de proxy inverso**; se limpian solas las colas
  `/web/index.html`.

### Correcciones
- «Scrapear» ya no cambia el modo global a real: no puede provocar renombrados no pedidos.
- Eliminada la vista antigua de duplicados por calidad; la nueva incluye un botón **Ficheros**
  con resolución y tamaño de cada copia.
- **Papelera** en Revisar: lista lo borrado y permite restaurarlo o vaciarlo.
- «Revisar integridad» sale de la cabecera de Biblioteca (ya estaba en Revisar).
- El indicador «Renombrados» pasa a llamarse **Movidos**.
- Código muerto eliminado (`library_stats`, `_to_mp`) y `/api/enrich` conectado al botón
  **Estado y episodios** de la ficha de serie.
- Manual: apartados de Infuse/proxy, duplicados, papelera y fichas de personas.

## 3.8.1 — 2026-11-29

### Correcciones
- La lista de «aceptados como distintos» salía vacía: al ignorar un título deja de tener estado
  duplicado, así que ya no aparecía en la consulta. Ahora se lee de la tabla de ignorados y se
  puede revertir cada uno.

## 3.8.0 — 2026-11-29

### Duplicados
- Nueva vista **«Títulos duplicados (todos)»** en Pendientes: lista series y películas con copia en
  la misma ubicación, con tipo, número de ficheros, tamaño y carpetas implicadas.
- Acciones por título: **Reidentificar**, **Borrar** (si está habilitado en Ajustes) e **Ignorar**.
- **Ignorar es permanente**: el título deja de marcarse en los barridos siguientes porque la
  planificación consulta la lista de aceptados. Se puede revertir desde «aceptados como distintos».

## 3.7.0 — 2026-11-29

### Biblioteca
- **Leyenda en dos grupos**: «Episodios: Completa · Faltan episodios · Sin datos» y
  «Serie: En emisión · Finalizada», con las iniciales en mayúscula.
- **Dos indicadores por serie**: un punto para el estado de los episodios y otro para el de emisión,
  porque ambos son independientes (una serie puede estar completa y finalizada, o en emisión y
  aún con capítulos por llegar).

### Correcciones
- **Contador de duplicados**: marcaba ficheros, no títulos, y sumaba las pistas de música aunque
  estuviera desactivada (11.537 en su mayoría eran canciones). Ahora cuenta **títulos** y excluye
  la música desactivada; el detalle de ficheros queda en el globo del indicador.

## 3.6.4 — 2026-11-29

### Biblioteca
- El selector de audiencia pasa a **Todo · Adultos · Infantil**, con «Todo» por defecto para ver
  el catálogo completo de una vez.
- Con la música desactivada en Ajustes, sus ubicaciones ya no aparecen en el desplegable.

## 3.6.3 — 2026-11-29

### Correcciones
- El recuento sin filtro de tipo seguía incluyendo la música desactivada: la consulta solo acotaba
  cuando había tipo o audiencia. Ahora se acota siempre.

## 3.6.2 — 2026-11-29

### Correcciones
- El recuento de artwork sin filtro de tipo incluía la música aunque esté desactivada en Ajustes
  (126 de los 127 eran carátulas de álbumes ocultos). Ahora respeta esa casilla.

## 3.6.1 — 2026-11-29

### Correcciones
- **El contador de «Artwork faltante» estaba congelado**: se calculaba una vez al abrir el
  programa, sobre todo el catálogo y sin relación con lo que estabas viendo. Ahora sigue a los
  filtros (tipo, audiencia y ubicación), se recalcula al cambiar de vista y al terminar cualquier
  tarea.
- El botón descarga solo lo que corresponde a la vista actual (antes ignoraba los filtros y
  actuaba sobre todo el catálogo).
- El recuento se cachea 120 segundos para no recorrer el disco en cada cambio de filtro; se fuerza
  el recálculo al acabar una tarea.

## 3.6.0 — 2026-11-29

### Selección en la biblioteca
Al marcar títulos aparece una barra con acciones, sin depender del renombrado:

| Acción | Qué hace |
|---|---|
| **Refrescar** | Revisa las carpetas de lo seleccionado por si hay ficheros nuevos o cambiados, y los empareja |
| **Reidentificar** | Descarta la identificación y busca de nuevo |
| **Scrapear** | Escribe NFO, carátulas y tema en la carpeta actual |
| **Artwork completo** | Cartel, fondo, logo, banner y **extrafanart**, sobrescribiendo lo que haya |
| **Borrar** | Solo si la casilla nueva de Ajustes está activa |

### Borrado (nuevo, desactivado por defecto)
- Casilla **«Permitir borrar contenido»** en Ajustes. Mientras esté apagada, el botón ni aparece.
- Antes de borrar muestra qué se llevaría: títulos, número de ficheros y tamaño.
- Dos modos: **enviar a la papelera** (a `<biblioteca>/.trash/<fecha>/`, fuera del catálogo) o
  **borrado definitivo**. Siempre se elimina el contenido y todo lo asociado de su carpeta
  (NFO, subtítulos, imágenes). Nunca se borra la raíz de una biblioteca.

## 3.5.1 — 2026-11-29

### Correcciones
- Los estilos de la cabecera nueva (segmentos, activo iluminado, buscador) viajaban en `v3.css`,
  que el navegador servía desde caché: la cabecera salía con los botones sueltos y sin color.
  Ahora van en el propio HTML y las hojas de estilo se sirven con `no-cache`, así que el cambio
  entra siempre.
- Buscador acotado a 300 px y selector de ubicación a 280–360 px: antes se estiraban por toda
  la fila.

## 3.5.0 — 2026-11-29

### Biblioteca
- **Cabecera reorganizada**: primero el tipo (`Todo · Películas · Series`), después la audiencia
  (`Adulto · Infantil`) y luego el desplegable de ubicaciones, que **solo lista las que encajan**
  con ambas y muestra cuántos títulos tiene cada una.
- **Refrescar biblioteca**: escanea, identifica y scrapea lo nuevo en *todas* las bibliotecas,
  sin atender a los filtros.
- **Actualizar esta ubicación**: lo mismo, pero solo en la elegida. Se desactiva mientras el
  desplegable esté en «Todas».
- Se mantienen «Artwork faltante», «Re-scrapear episodios» y «Revisar integridad». «Ejecutar plan»
  aparece solo si el renombrado está activo.
- Todos los botones con globo de información al segundo.

### Correcciones
- **Renombrado desactivado**: además de la pestaña Plan, se ocultan el botón del plan, la barra de
  selección y las plantillas de Ajustes. Vuelven al marcar la casilla.
- Las casillas **«Bibliotecas de música»** y **«Renombrado»** describían lo contrario de lo que
  hacen (hablaban de «desactivar» cuando marcarlas activa). Textos corregidos.

## 3.4.0 — 2026-11-29

### Novedades
- **Conexión con Radarr y Sonarr**: varias instancias por programa, con nombre, URL y API Key.
  Al guardar se leen sus perfiles de calidad y carpetas raíz para elegir uno de cada.
- **Encargar títulos que no están en la biblioteca**: botones en la búsqueda sin resultados y en la
  filmografía de cada actor. Da de alta el título con la etiqueta `es` y lanza la búsqueda 1080p.
  En series se eligen las temporadas (todas por defecto).
- Cada petición queda registrada en el Historial.
- Manual: apartado nuevo con dónde se obtiene la API Key de cada programa.

## 3.3.1 — 2026-11-29

### Correcciones
- **Los colores de estado desaparecían en todas las atmósferas salvo Aurora.** Al portar el sistema
  de temas de Pulse Core, el bloque base de tokens (verde/ámbar/azul/rosa/gris de los puntos de
  estado) quedó asociado solo a `aurora`; en seda, obsidiana, negro, grafito, medianoche, esmeralda
  y violeta esas variables quedaban sin definir y los puntos salían transparentes. La base vuelve a
  ser universal y el resto de atmósferas solo matiza.
- Causa original de fondo: desde la 1.9.2 el estado «faltan episodios» referenciaba la variable
  `--warn`, que nunca estuvo definida.

## 3.3.0 — 2026-11-29

### Novedades
- **Fichas de personas**: al pulsar un actor o actriz del reparto se abre su ficha con biografía,
  nacimiento y **filmografía completa**, separada en series y películas, marcando las que ya están
  en tu biblioteca.

### Correcciones
- **Leyenda de estado restaurada**: la variable de color del estado «faltan episodios» se perdió
  en el portado de las atmósferas; el punto salía transparente. Ahora verde/ámbar/azul/rosa/gris.
- La **versión ya no se repite** en la cabecera (junto a Escanear/Identificar/Planificar): queda
  solo en la barra lateral, y ahí avisa también cuando hay actualización disponible.
- El botón de cierre de la ficha usa ahora una **flecha de volver** correctamente centrada.

## 3.2.3 — 2026-11-29

### Correcciones
- El recuento de la rejilla («6 ep de 15») también excluye ahora la temporada de especiales; 3.2.2
  solo lo arreglaba dentro de la ficha.

## 3.2.2 — 2026-11-29

### Correcciones
- Los **especiales** (temporada 0) ya no cuentan como episodios que faltan: la serie de 1995 de
  *Orgullo y prejuicio* mostraba «6 ep de 15» porque TMDB le asigna 9 especiales.

## 3.2.1 — 2026-11-29

### Correcciones
- **La consulta por identificador descartaba el identificador**: `tmdb_find` localizaba el id
  correcto y después volvía a buscar por título, quedándose con la versión más popular del mismo
  nombre. Un NFO con el id de la serie de 2026 acababa resuelto como la de 1995. Ahora se pide la
  ficha directa de TMDB por id, sin búsqueda intermedia.
- Afecta a todo el que dependa de ids heredados (`.plexmatch`, `tvshow.nfo`, IMDb, TVDB): es la
  causa de fondo de las adaptaciones que se fundían en una sola.

## 3.2.0 — 2026-11-29

### Correcciones
- **Dos adaptaciones distintas del mismo título se fundían en una.** Si un id heredado de otro
  scraper no cuadraba con el año de la carpeta, se daba por bueno; ahora se descarta y se busca de
  nuevo, y si el candidato sigue siendo de otro año el fichero va a revisión en lugar de darse por
  identificado. Caso real: *Orgullo y prejuicio* (1995, BBC) y *Orgullo y prejuicio* (2026, Netflix)
  aparecían como una sola serie.
- El escáner **ignora la papelera y las carpetas de sistema** del NAS (`#recycle`, `@eaDir`,
  `.@__thumb`, `$RECYCLE.BIN`, `lost+found`, `.snapshot`). Antes indexaba los ficheros borrados y
  creaba fichas fantasma.
- Los registros ya existentes en esas carpetas pasan a ignorados, y las claves de identidad se
  recalculan otra vez para unificar las que quedaron en el formato antiguo.

## 3.1.3 — 2026-11-29

### Correcciones
- **La luz de fondo no se veía nunca**: la capa ambiente estaba pintada detrás del color de fondo
  del `body`, así que quedaba tapada por completo. Con el fondo del cuerpo transparente, el halo
  del puntero y los degradados se ven de verdad, también a través de las fichas.
- La transparencia de las fichas se nota ahora al mover el control: antes cambiaba el valor pero
  el fondo era plano, de modo que no había nada que dejar ver.
- Añadidos tres orbes de nebulosa con deriva lenta (26 s), como el fondo de Pulse Core, y respeto
  por `prefers-reduced-motion`.

## 3.1.2 — 2026-11-29

### Tematización
- Foco de luz más definido bajo el puntero (halo corto y brillante sobre el degradado amplio), para
  que se note también sobre las tarjetas y las carátulas.

## 3.1.1 — 2026-11-29

### Tematización
- Las fichas, tarjetas y listas del programa pasan a ser **translúcidas** (cristal esmerilado), de
  modo que el halo que sigue al puntero se ve detrás del contenido y no solo en las zonas vacías.
- **Control de transparencia** en el estudio de aspecto (20 %–100 %), guardado por navegador.
- Retirado el selector de atmósfera de la barra lateral: queda solo en Ajustes.
- La tipografía Plus Jakarta Sans ya no lleva la referencia a Pulse Core en su etiqueta.

## 3.1.0 — 2026-11-29

### Tematización completa
- **Estudio de aspecto**: la tematización sale de «Funciones del programa» a una ficha propia con
  cuatro bloques: atmósferas, tipografía, efectos y vista previa en vivo.
- **Selector de tipografía**: Plus Jakarta Sans (Pulse Core), Space Grotesk, Inter, IBM Plex Sans,
  JetBrains Mono o la del sistema. Se cargan de Google Fonts con reserva local.
- **Luz que sigue al puntero**: el halo de fondo se desplaza con el ratón, como en Pulse Core.
  Se puede desactivar, igual que el fondo ambiente, para equipos modestos.

### Correcciones
- El nombre del programa ya no aparece duplicado: solo el título con degradado y, justo debajo,
  «versión X.Y.Z». Se arregló también la píldora de versión de la cabecera, que había quedado
  sin actualizar por un conflicto de nombres en el JavaScript.

## 3.0.3 — 2026-11-29

### Correcciones
- Las series que se scrapean y **no** traen sinopsis (TMDB todavía no la tiene) se reintentan
  cada 3 días en lugar de darse por completadas, así que el dato aparece solo cuando el
  proveedor lo publica. Se guarda la fecha del último intento en el propio registro.

## 3.0.2 — 2026-11-29

### Correcciones
- El relleno de episodios respeta el alcance: «Procesar ubicación» solo completa las series de
  esa biblioteca, no las de todo el catálogo. Se completan 40 series por pasada programada.

## 3.0.1 — 2026-11-29

### Correcciones
- **El scrapeo de episodios entra en el barrido automático**: antes el pipeline hacía
  escanear → emparejar → planificar y se detenía ahí; los capítulos de una serie recién
  identificada se quedaban sin sinopsis ni fecha hasta que alguien pulsaba «Re-scrapear».
  El pipeline incorpora ahora el paso `episodes`, que descarga los datos de las series tocadas
  en esa pasada y, además, va completando cada media hora 25 series a las que aún les falten.
- «Identificar» en la cabecera y «Procesar ubicación» incluyen ese paso.
- Caso reproducido con *El buen jefe* (DS916): identificada pero sin datos de capítulos.

## 3.0.0 — 2026-11-29

### Interfaz nueva
- **Barra lateral** con las siete secciones (Biblioteca, Pendientes, Revisar, Plan, Historial,
  Estadísticas, Ajustes), icono y color propios por sección y modo compacto por debajo de 1180 px.
- **Sistema de atmósferas** portado de Pulse Core: diez paletas completas (aurora, cine ámbar, seda,
  obsidiana, negro puro, grafito, medianoche, esmeralda, violeta y día claro) con fondos ambiente,
  superficies de cristal y tipografías Space Grotesk / Plus Jakarta Sans.
- **Logotipo nuevo**: anillo de apertura con degradado turquesa-violeta-magenta, destellos y aura.
- El título **MediaScraper** usa un degradado de blanco a verde turquesa.
- El selector de aspecto vive en Ajustes y en los puntos de color del pie de la barra lateral.

## 2.7.1 — 2026-11-29

### Correcciones
- **Episodios que faltaban en la ficha**: la clave de identidad incluía todos los
  identificadores, así que un mismo título identificado por dos caminos (con y sin id de TVDB)
  se partía en dos grupos. El capítulo aparecía en la biblioteca pero no dentro de su serie.
  La clave pasa a ser canónica (`series:tmdb-253391`) y se migraron 39.080 filas.
- Caso reproducido con *Sheriff Country*: el S01E08 quedaba fuera de la ficha; ahora aparecen
  los 8 en una sola serie.

## 2.7.0 — 2026-11-29

### Novedades
- **«Comprobar cambios» pasa a ser una tarea**: antes se ejecutaba dentro de la petición y no se
  veía nada. Ahora reescanea la carpeta del título, empareja lo nuevo y recalcula el plan como
  trabajo en segundo plano, con progreso en la barra lateral y la ficha recargada al terminar.
- Las tareas muestran su alcance en el panel lateral.

### Correcciones
- El contador de episodios «scrapeados» ya cuenta los que tienen sinopsis y fecha, aunque no se
  haya renombrado nada: tras el reescrapeo salía 0/12 con los datos ya descargados.

## 2.6.3 — 2026-11-29

### Correcciones
- El NFO del episodio no se escribía cuando el proveedor no traía título: la función usaba una
  variable fuera de su ámbito. Detectado por la prueba end-to-end, que vuelve a pasar entera.

## 2.6.2 — 2026-11-29

### Correcciones
- **La lista de episodios mostraba el nombre del fichero** en series cuyo payload sí tenía el
  título correcto: el reescrapeo copiaba la marca `episode_hint` del primer capítulo a todos, y
  la comprobación descartaba títulos válidos. Ahora se confía en el título cuando el payload trae
  sinopsis o fecha de emisión de ese episodio.
- El reescrapeo ya no pisa las claves propias de cada episodio (título, sinopsis, fecha, imagen)
  ni su número de pista.
- Si lo único que queda es basura de ripeo («WEB-DL 1080p AVC…»), no se muestra como título.
- Corregidas 16.521 marcas de episodio en la base de datos.

## 2.6.1 — 2026-11-29

### Correcciones
- **Título repetido en la lista de episodios**: si el payload guardado traía el título de otro
  capítulo (herencia de datos antiguos), la lista mostraba el mismo nombre en todos. Ahora se
  compara la pista del payload con el número real y, si no cuadra, el título se deduce del nombre
  del fichero. Afecta también al NFO que se escribe.
- Reparados en origen 19.447 títulos de episodio y vaciados 11.138 que no tenían nombre propio
  (mostraban uno ajeno). Se rellenan con «Re-scrapear episodios».

## 2.6.0 — 2026-11-29

### Novedades
- **Re-scrapear episodios**: nuevo botón en la Biblioteca que refresca título, sinopsis, fecha de
  emisión y miniatura de cada episodio sin volver a identificar la serie. Se puede limitar a una
  ubicación o lanzarlo sobre toda la biblioteca.
- Al reidentificar se busca por el **nombre de la carpeta** y sin el año guardado: corrige casos
  como «Special Ops» (2020) en lugar de «Operaciones Especiales: Lioness» (2023).
- La ficha de episodio ya muestra sinopsis y fecha de emisión (antes leía claves que nadie escribía).
- Respaldo de episodios por TVDB cuando la serie no tiene id de TMDB.

## 2.5.0 — 2026-11-29

### Correcciones
- **Ficheros marcados como perdidos en masa**: el barrido de bajas se aplicaba a todas las
  bibliotecas aunque solo se hubieran recorrido algunas. Desactivar la música marcó sus
  10.128 ficheros como ausentes y desaparecieron del catálogo. Ahora el barrido se limita a las
  bibliotecas recorridas y se omite si la ruta no está accesible.
- **Un fichero que reaparece sigue invisible**: solo se actualizaba la fecha de avistamiento.
  Ahora recupera su estado anterior (emparejado o pendiente).
- **Duplicados permanentes**: los marcados como duplicado no volvían a evaluarse nunca. Ahora
  entran en cada planificación y se descartan si ya no hay copia.
- **Renombrados falsos**: los ficheros que solo recibían metadatos se contaban como renombrados.
- «Revisar integridad» analizaba también la música: ahora solo vídeo y con alcance por biblioteca.
- El botón × de «Carpetas de red» borraba sin preguntar según cómo se hubiera pintado la lista
  (había dos pintores distintos). Unificado.
- Las bibliotecas marcadas «No renombrar» degradaban los ficheros ya correctos a `matched`.

### Novedades
- Botón **Recuperar ausentes** en Revisar: devuelve al catálogo lo perdido que aún existe.
- «Renombrar ubicación» pasa a llamarse **Ejecutar plan de esta ubicación** y se separa del resto.

### Limpieza
- Retirados el panel «Informe de espacio» (duplicaba Estadísticas) y siete funciones sin uso.

## 2.4.0 — 2026-11-29

- **Quitar una biblioteca pide confirmación** y avisa de que su contenido dejará de mostrarse;
  aclara que los ficheros no se borran. Lo mismo al quitar una **carpeta de red**, indicando
  que se desmontará al reiniciar.
- Al volver a añadir una ruta que se había retirado, su contenido **reaparece** en el catálogo
  en lugar de quedarse ignorado.

## 2.3.3 — 2026-11-29

- El selector **Reproductor externo** no existía en la página: en 2.3.0 solo se añadió su
  JavaScript, no el desplegable. Ahora está en «Funciones del programa» con VLC, mpv, PotPlayer,
  IINA, Infuse y esquema personalizado. La carga de Ajustes es defensiva: si un campo falta,
  ya no rompe el resto de la pantalla.

## 2.3.2 — 2026-11-29

- Las funciones de guardado de filtros no llegaron al fichero en 2.3.1 (`restaurarFiltros is
  not defined`), así que la biblioteca se quedaba sin ubicaciones. Corregido y verificado.

## 2.3.1 — 2026-11-29

- La biblioteca **recuerda los filtros**: tipo, ubicación, audiencia, búsqueda y «solo sin
  carátula» se guardan en el navegador y se restauran al volver o al recargar.

## 2.3.0 — 2026-11-29

### Reproducción
- **Corregida la reproducción doble**: se abría la pestaña nueva y además se navegaba en la
  actual, porque `window.open` con la opción `noopener` devuelve `null`. Ahora solo se abre una.
- Botón **«Reproducción externa»** (antes «VLC») y ajuste para elegir el reproductor: VLC, mpv,
  PotPlayer, IINA, Infuse o un esquema propio. El navegador no puede lanzar una ruta del disco;
  necesita que el reproductor registre su esquema.

### Interfaz
- **Cada pestaña tiene su color** y la activa se resalta con su color, fondo y un punto luminoso.

## 2.2.2 — 2026-11-29

- La cabecera de la ficha de episodio ocupaba solo media anchura:  combinado con
   reducía el ancho. Ahora la altura es fija y la imagen ocupa todo el ancho.

## 2.2.1 — 2026-11-29

- **Rediseño de la ficha de episodio**: cabecera con el frame a todo el ancho y el título
  superpuesto, y debajo dos columnas — sinopsis con miniaturas y botones a la izquierda, datos
  técnicos y ubicación a la derecha. Se elimina el marco duplicado y el amontonamiento.

## 2.2.0 — 2026-11-29

### Ficha de episodio
- Dentro de una serie, **cada episodio se puede pulsar** y abre su propia ficha con: estado y
  si tiene NFO y artwork, sinopsis, calificación, fecha de emisión, fecha en que se añadió a la
  biblioteca, tamaño, duración, códecs de vídeo y audio con idiomas, subtítulos y ubicación.
- Muestra **el frame descargado** como artwork del episodio, con las imágenes adicionales si
  existen, y botones para descargar subtítulos o reproducirlo.
- Los datos técnicos se leen con `ffprobe` en el momento, no se guardan.

## 2.1.4 — 2026-11-29

- La versión de una imagen construida desde `main` se mostraba como «main» y hacía creer que
  había una actualización. Ahora, sin etiqueta, la imagen toma la versión del fichero
  `VERSION`, así que siempre se ve un número.

## 2.1.3 — 2026-11-29

- Los interruptores de **Globos de información**, **Bibliotecas de música** y **Renombrado**
  estaban metidos en la fila de casillas de «Claves de API», donde era imposible verlos. Ahora
  tienen su propia tarjeta, **Funciones del programa**, la primera de Ajustes, con una
  descripción en cada uno: también Tema musical, Tráilers y Escaneo automático.

## 2.1.2 — 2026-11-29

- **Corregido el selector de ubicaciones**, que se quedaba solo con «Todas las ubicaciones»:
  faltaba el código de los globos de información y el error detenía la carga del estado. Ahora
  un fallo de ese tipo no puede dejar la interfaz a medias.
- El aviso de versión nueva **solo aparece si es realmente más reciente** (comparación
  numérica), no cuando la última publicada es anterior.

## 2.1.1 — 2026-11-29

- **Re-identificar vuelve a funcionar**: el endpoint lanzaba un error 500 (`NameError: row`)
  desde 1.9.0, así que elegir un candidato no hacía nada. Ahora aplica la identificación,
  propaga a los ficheros de la carpeta y **planifica solo esos**, no las 50.000 filas.
- La ficha muestra una barra «Reidentificando como «…» y planificando…» mientras trabaja, y al
  terminar indica cuántos ficheros se han actualizado.

## 2.1.0 — 2026-11-29

- **Versión a la vista**: junto al logo aparece la versión instalada. Se compara con la última
  publicada en GitHub y, si hay una más reciente, la píldora se pone en ámbar con
  «v2.1.0 → 2.2.0».
- La versión se inyecta en la imagen al construir (`--build-arg VERSION`), así que siempre
  coincide con la etiqueta publicada.

## 2.0.0 — 2026-11-29

### Ajustes nuevos
- **Globos de información**: al dejar el puntero dos segundos sobre un botón aparece una
  explicación; se puede desactivar.
- **Bibliotecas de música**: interruptor para desactivar toda la música (filtros, tipos de
  biblioteca, escaneo y emparejamiento).
- **Renombrado**: interruptor que oculta la pestaña Plan, el botón de la cabecera y todas las
  acciones de renombrado; la API también las rechaza.

### Estadísticas
- Pestaña nueva entre Historial y Ajustes, con filtros por tipo, ubicación y audiencia.
- Gráficas de barras (estado, resolución, década, géneros) y de tarta (tipo, biblioteca), más
  una tabla de totales por biblioteca: ficheros, títulos y GB.

## 1.9.2 — 2026-11-29

- El punto de estado no se dibujaba: el cálculo del color se quedó fuera de la plantilla de la
  tarjeta. Ahora aparece junto al recuento de episodios, con su explicación al pasar el ratón.

## 1.9.1 — 2026-11-29

- En la rejilla, cada serie muestra ahora **episodios en carpeta sobre episodios que tiene el
  proveedor** (por ejemplo «4 ep de 7») y un **punto de color** con su estado:
  verde = completa, ámbar = faltan episodios, azul = en emisión, rojo = faltan y está
  finalizada, gris = sin datos. Hay una leyenda encima de la rejilla.
- Nuevo paso de mantenimiento (`POST /api/enrich`) que rellena el estado y el recuento de
  episodios de las series ya identificadas.

## 1.9.0 — 2026-11-29

### Corrección importante
- **La identificación manual partía las series en dos fichas.** Al elegir un candidato se
  guardaba una clave propia (`manual:<título>`); el resto de episodios conservaba la de TMDB y
  la ficha se dividía, dando la impresión de que faltaban ficheros. Ahora la clave manual se
  construye con los identificadores reales y **el resto de ficheros de la carpeta adoptan la
  misma identificación**.
- El título elegido ya no duplica el año («The Paper (2025) (2025)»).

### Comportamiento
- **«Procesar ubicación»** escanea, identifica, planifica y **escribe los metadatos** de los
  ficheros nuevos de esa ubicación, sin tocar las demás.

## 1.8.5 — 2026-11-29

- Los ficheros de música **sin etiquetas** ya no consultan MusicBrainz: se quedan con los datos
  que da la ruta. Sin esto, 8.000 pistas sin ID3 generaban 8.000 peticiones y el análisis
  tardaba horas.

## 1.8.4 — 2026-11-29

- Corregida la agrupación de música: la clave se calculaba con el título de la pista antes de
  normalizarla al álbum, así que cada canción seguía siendo una tarjeta. Ahora todas las pistas
  del mismo álbum comparten tarjeta.

## 1.8.3 — 2026-11-29

- Los discos de varios artistas (recopilatorios) se agrupan como un solo álbum: la tarjeta
  muestra el nombre del álbum, no una por cada artista participante.

## 1.8.2 — 2026-11-29

- En la rejilla, una tarjeta de música representa el **álbum** («Artista – Álbum»), no cada
  pista suelta.

## 1.8.1 — 2026-11-29

- **La música se agrupa por sus etiquetas** (título, artista, álbum, año y pista) y no por la
  ruta. Una carpeta plana con 300 pistas de David Bowie producía 300 «álbumes» de una canción;
  ahora es el álbum que dicen las etiquetas. Si el fichero no tiene etiquetas, se sigue usando
  la ruta como antes.

## 1.8.0 — 2026-11-29

### Carpetas de red
- **Comprobación antes de guardar**: botón «Comprobar» que verifica la conexión y muestra el
  error real traducido (usuario o contraseña incorrectos, recurso inexistente, equipo que no
  responde…). Si falla, ofrece **Corregir** los datos o **Quitar** el recurso.
- **Examinar la red**: lista los equipos vistos en la red local, permite pedir usuario y
  contraseña y muestra sus recursos compartidos para añadirlos con un clic.
- Se admiten rutas anidadas tipo `users/Carlos/Downloads`.

### Bibliotecas
- La **música no tiene distinción infantil/adulto**: al guardar, toda ubicación de tipo música
  queda como adulta y el selector aparece deshabilitado.

## 1.7.2 — 2026-11-29

- Las bibliotecas ya no aceptan rutas UNC del tipo //servidor/recurso: dentro del contenedor
  no existen. El mensaje explica que hay que declarar el recurso en «Carpetas de red» y usar
  /mnt/nombre.

## 1.7.1 — 2026-11-29

- Al **quitar** una carpeta de red también se reinicia el contenedor, para que se desmonte.

## 1.7.0 — 2026-11-29

### Carpetas de red (SMB)
- **Corregido el fallo que impedía montar**: `IFS='\t'` en `sh` no es un tabulador, así que
  las líneas de `mounts.json` se partían mal. Ahora se calcula con `printf '\t'`.
- Montaje **por fichero de credenciales**, de modo que comas, espacios o comillas en la
  contraseña ya no rompen las opciones del montaje.
- Se prueban los dialectos SMB **3.0, 2.1 y 1.0** y NFS **4.1, 4.0 y 3**.
- El compose necesita además `DAC_READ_SEARCH` y `apparmor:unconfined`, sin lo cual
  `mount.cifs` aborta con «Unable to apply new capability set».
- **«Guardar y montar»**: tras guardar, el contenedor se reinicia solo para aplicar los
  montajes (a través del proxy de Docker) y la página se recarga.
- **Credenciales** en una ventana propia por recurso, guardadas y enmascaradas.
- **Registro de montaje** visible desde Ajustes (`/data/mounts.log`) con el motivo exacto de
  cada fallo.

## 1.6.5 — 2026-11-29

- **El año de la carpeta también cuenta**: cuando el nombre del fichero no lleva año, se toma
  el de la carpeta —`Dumbo (2019)/Dumbo MicroHD.mkv`— y ese año invalida un NFO local que
  apunte a otra película con el mismo título. Antes se aceptaba el id local y las dos *Dumbo*
  quedaban como una sola.

## 1.6.4 — 2026-11-29

- Se elimina la salvaguarda de 1.6.3: marcar **todas** las bibliotecas como «No renombrar» es
  una decisión legítima, no un error. La opción de renombrar sigue disponible título a título
  desde cada ficha.

## 1.6.3 — 2026-11-29

- **Salvaguarda en Ajustes**: no se puede guardar una lista de bibliotecas en la que todas
  queden como «No renombrar» (el plan quedaría siempre vacío). Si de verdad se quiere, hay
  que forzarlo.

## 1.6.2 — 2026-11-29

- «Quitar plan» sale de la barra superior y pasa a la pestaña Plan, junto a «Ejecutar plan».
  Se ha pulsado por accidente tres veces y desplanificaba decenas de miles de ficheros.

## 1.6.1 — 2026-11-29

- **Paginación en los listados**: duplicados, Pendientes y Plan muestran «página X de Y».
  -  - Selector de tamaño (25/50/100/200), botones Anterior y Siguiente, y el total real.
- **Duplicados aceptados**: cada grupo tiene un botón «No es duplicado» que lo excluye del
  informe sin tocar los ficheros. Se pueden ver y devolver desde «Ver aceptados como distintos».

## 1.6.0 — 2026-11-29

### Renombrado
- Las bibliotecas marcadas como **«No renombrar»** ya no generan plan: sus ficheros quedan
  identificados, sin ruta destino, y no entran en la cola de renombrado.
- La ficha de cada título incorpora **«Renombrar según plantilla»**, que calcula el destino y
  renombra ese título aunque su biblioteca sea de solo metadatos.
- **«Comprobar cambios»** en la ficha revisa solo esa carpeta (episodios nuevos, fichero
  cambiado o desaparecido) y actualiza el título sin escanear la biblioteca entera.

### Identificación
- Se amplía la detección de **títulos homónimos**: si no hay año en el nombre y existe otra
  película con ese título, el fichero va a revisión en vez de asumir una versión concreta.
  Dos películas con el mismo nombre y distinto año son elementos distintos: nunca se tratan
  como duplicado.

### Interfaz
- Al refrescar o re-identificar, la ficha muestra un **aviso de actividad en la propia ficha**
  en lugar de cerrarse y quedarse en negro.
- La pestaña Plan explica por qué está vacía cuando todas las bibliotecas son «No renombrar».

## 1.5.1 — 2026-11-29

- **Re-identificar respeta la categoría**: una serie busca solo series y una película solo
  películas. El tipo se toma del título identificado y, si no lo hay, del tipo de la
  biblioteca; antes cualquier fichero de vídeo se buscaba como película.
- La búsqueda de series consulta ahora **TVDB, TMDB y TVmaze** (antes solo TMDB), y devuelve
  los resultados sin duplicados.

## 1.5.0 — 2026-11-29

### Carpetas de red
- Se pueden declarar **carpetas compartidas de otros equipos** (SMB/CIFS o NFS) desde Ajustes
  sin montarlas en el servidor. El contenedor las monta al arrancar en `/mnt/<nombre>`,
  informa por el log de los fallos y continúa, y después baja privilegios a `PUID:PGID`.
- El compose necesita `cap_add: [SYS_ADMIN]`; las credenciales se guardan en
  `/data/mounts.json` con permisos 600.

## 1.4.8 — 2026-11-29

- **Selección múltiple en los listados** de Pendientes y Plan: casilla por fila, casilla
  «Todos los mostrados», botón *Ninguno* y acciones en bloque (Scrapear metadatos, Renombrar,
  Excluir).
- **Botón «Ejecutar plan»** visible en la pestaña Plan, con ventana de confirmación que indica
  cuántos ficheros se van a mover.

## 1.4.7 — 2026-11-29

- **La aplicación ya no usa los diálogos del navegador.** Si en algún momento se marca
  «no volver a mostrar más diálogos», el navegador devuelve «no» a `confirm()` sin preguntar y
  operaciones como *Quitar plan* parecían no hacer nada. Ahora las confirmaciones son una
  ventana propia y los resultados se muestran con un aviso flotante.

## 1.4.6 — 2026-11-29

- Documentación al día: manual con las secciones de revisión asistida, huecos, integridad,
  subtítulos y mantenimiento; README con las funciones, la clave de OpenSubtitles y los
  endpoints nuevos. Solo cambian los documentos, no el código.

## 1.4.5 — 2026-11-29

- **La rejilla ya no consulta el disco**: el escaneo anota qué carpeta tiene carátula y fondo
  en una tabla (), y la biblioteca lee de ahí. Con los discos del NAS dormidos, la
  primera carga pasaba de 90 s a ~1,3 s.

## 1.4.4 — 2026-11-29

- La rejilla memoriza durante 2 minutos el resultado de comprobar carátulas en disco: con
  40.000 ficheros sobre NFS la respuesta baja de 8-25 s a ~1,2 s en carga repetida. Asignar
  una carátula invalida esa carpeta al momento.

## 1.4.3 — 2026-11-29

- La etiqueta superpuesta en cada carátula dice ahora **PELÍCULA** en lugar de *PELI*, con el
  año al lado. Se ajustó el cuerpo de la insignia para que quepa en tarjetas estrechas.

## 1.4.2 — 2026-11-29

- Botón **Inferir** en la revisión asistida: deduce temporada y episodio desde la numeración
  absoluta y los recuentos de episodios del proveedor. Probado con *La Pantera Rosa*:
  124 de 124 ficheros resueltos.

## 1.4.1 — 2026-11-29

- La pestaña **Revisar** no se mostraba al pulsarla (quedaba oculta por la lista de secciones
  del conmutador de pestañas).

## 1.4.0 — 2026-11-29

### Revisión asistida
- Pestaña **Revisar**: agrupa lo pendiente por serie o película en vez de por fichero.
  Desde ahí se asigna temporada a un lote, se renumera 1..N o se excluye el título entero.
- **Series incompletas**: episodios que el proveedor tiene y faltan en disco, con porcentaje.
- **Integridad**: revisión con `ffprobe` de todos los ficheros (vacíos, sin vídeo, duración
  absurda), con informe persistente.

### Biblioteca
- **Espacio y calidad** por ubicación: GB, reparto por resolución, títulos sin carátula y sin
  subtítulos externos.
- **Búsqueda por reparto y género**, no solo por título.
- **Deshacer por sesión**: las operaciones se agrupan en bloques de 10 minutos y se revierten
  de una vez.

### Subtítulos
- **OpenSubtitles**: clave de API, usuario y contraseña opcionales. Descarga el `.srt` en
  español junto al vídeo desde la ficha.

### Operación
- **Patrones de exclusión** editables (regex, uno por línea) aplicados al escanear.
- **Aviso por Apprise** al terminar tareas largas.

## 1.3.5 — 2026-11-29

- Los episodios cuyo **título** contiene «extra/extras» («La muerte trabaja horas extras»,
  «Horas extra») ya no se descartan: en un fichero con número de episodio solo se considera
  extra un sufijo pegado con guion (`-trailer`, `_sample`).

## 1.3.4 — 2026-11-29

- **Carpetas de extras y cortos fuera del catálogo**: el contenido de una carpeta llamada
  `Extras`, `Cortos`, `Featurettes` o `Bonus` no se identifica como película ni entra en el
  informe de duplicados. Tampoco los ficheros que llevan `(Extras)` o `Cortos` en el título.
- Se excluye `corto` en singular para no descartar títulos legítimos.

## 1.3.3 — 2026-11-29

- **Los tráilers ya no cuentan como películas.** Un fichero cuyo nombre termina en
  `-trailer`, `-teaser`, `-sample` o `-featurette` se ignora al escanear: no se identifica,
  no entra en el plan y no aparece como duplicado. Se aplica solo al final del nombre, para
  no descartar títulos legítimos como *Historias Corrientes - S04E28 - Trailer Trashed*.
- Los tráilers descargados por el propio programa (`Nombre-trailer.mp4`) quedan fuera por
  la misma regla.

## 1.3.2 — 2026-11-29

- Corregido un error al leer el país de origen de una serie ( es una lista de
  cadenas, no de objetos): cuatro fichas caían en estado de error.

## 1.3.1 — 2026-11-29

- **El año del fichero manda sobre el NFO de la carpeta.** Si un fichero suelto está dentro
  de una carpeta cuyo `movie.nfo` apunta a otra película, la identificación local ya no se
  acepta: se compara el año del nombre con el del título local y, si difieren, se vuelve a
  buscar. Era el origen de que *Pinocho (2019)* y *(2022)* aparecieran como la de 1940.

## 1.3.0 — 2026-11-29

### Identificación
- **Películas ambiguas a revisión**: si el nombre no trae año y existen varias películas con
  ese título, ya no se elige la más popular. El título queda en *revisión* indicando los años
  disponibles (por ejemplo *Pinocho*: 1940, 1986, 2002, 2019, 2022, 2026).

### Servidores multimedia
- **Varias instancias de Plex y Jellyfin** a la vez, cada una con su nombre, URL y token.
- Cada servidor se **prueba antes de guardarlo** y se informa del resultado.
- La prueba **no sigue redirecciones**: si el servidor responde con un 301/302 hacia otra
  dirección o puerto, se muestra ese destino en lugar de fallar con un 401 confuso.
- El aviso de refresco se envía a todas las instancias configuradas.

## 1.2.0 — 2026-11-29

### Metadatos
- **Colecciones**: se lee `belongs_to_collection` de TMDB y se escribe `<set>` en el NFO.
- **NFO completo**: tagline, certificación por edad, país, estudio, edición y tráiler.
- **Ediciones**: detecta *Director's Cut*, *Extended*, *Uncut*, *Remastered* en el nombre y lo refleja en el NFO.
- **Extrafanart y landscape**: `landscape.jpg` y `extrafanart/fanartN.jpg` para la ficha de Jellyfin.
- **Numeración absoluta**: convierte `12` a `T2E02` usando los recuentos de episodios de TMDB.

### Biblioteca
- **Duplicados con calidad**: informe por título con resolución, fuente, códec y tamaño, más una recomendación de cuál conservar (no se toca nada).
- **Informe exportable**: inventario completo en CSV o HTML.
- **Tráilers** (opcional): descarga el tráiler de YouTube como `Nombre-trailer.mp4`.

### Integración
- **Aviso a Plex y Jellyfin** al terminar de scrapear, para que refresquen la biblioteca.
- **Validación de claves**: al guardar cada API key se prueba contra su servicio y solo se guarda si responde.

### Interfaz
- Nombres más claros: Identificar, Planificar, Procesar ubicación, Pendientes, Historial, Quitar plan, Excluir título.
- Ajustes con Plex (URL y token), tráilers y cookies de YouTube.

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

