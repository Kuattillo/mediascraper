# Manual de uso

Guía práctica de Mediascraper, de cero a biblioteca ordenada. Para la instalación rápida
consulta el [README](README.md); aquí está el detalle de cada pantalla y cada decisión.

---

## 1. Antes de empezar

Necesitas:

- Docker y Docker Compose en el servidor.
- Acceso de lectura (y escritura, si vas a renombrar) a las carpetas de tu biblioteca.
- Una clave de **TMDB** (obligatoria para películas) y, recomendables, **TVDB**, **Fanart.tv**
  y **OMDb**. Los enlaces para conseguirlas están en el README.

> Mediascraper no necesita que Plex o Jellyfin estén parados. Trabaja sobre los ficheros y
> escribe metadatos que ambos leen; el único efecto visible es que sus bibliotecas
> refrescarán esa información.

## 2. Primer arranque

```bash
cp .env.example .env
# edita PUID/PGID (id -u / id -g en el servidor) y TZ
docker compose up -d --build
```

Abre `http://IP:8890`. Verás la cabecera con el logo y tres zonas: contadores, pestañas y
la rejilla.

Si en la cabecera aparece **«Falta la clave de TMDB»**, ve a *Ajustes → Claves de API* y
pégala. Las claves se guardan en la base de datos (`/data`), así que sobreviven a
reinicios y no hace falta tocar el compose.

## 3. Carpetas de red de otros equipos

Además de las rutas montadas en el servidor, puedes declarar **recursos compartidos de otros
equipos** de la red local en *Ajustes → Carpetas de red*:

| Campo | Ejemplo |
|---|---|
| Tipo | `SMB` (Windows, Synology, QNAP) o `NFS` |
| Nombre | `peliculas-pc` → queda montado en `/mnt/peliculas-pc` |
| Servidor | `192.0.2.50` |
| Ruta | SMB: `Peliculas` · NFS: `/volume1/video` |
| Usuario y contraseña | solo SMB |

Al guardar, los datos quedan en `/data/mounts.json` (permisos 600). **Reinicia el stack** y el
contenedor montará cada recurso antes de arrancar; si alguno falla lo anota en el log y sigue.
Después, `/mnt/<nombre>` se añade como biblioteca normal.

Requiere `cap_add: [SYS_ADMIN]` en el compose, porque montar es una operación privilegiada.
El proceso de la aplicación sigue ejecutándose como `PUID:PGID`.

> Con NFS, el servidor debe permitir este equipo en la exportación. Si responde
> «access denied by server», el problema está en los permisos del NAS, no en el contenedor.

## 4. Declarar bibliotecas

*Ajustes → Bibliotecas*. Cada fila es una ubicación con cuatro datos:

| Campo | Qué significa |
|---|---|
| **Ruta** | Ruta **dentro del contenedor** (debe coincidir con un volumen del compose) |
| **Tipo** | `movie` (películas), `series` (series, anime y dibujos), `music` (música) |
| **Audiencia** | `infantil` o `adultos` — obligatorio, se usa para filtrar |
| **No renombrar** | Solo escribe metadatos en esa ubicación; los vídeos no se mueven ni renombran |

«No renombrar» está pensado para carpetas cuyo orden ya es una decisión tuya. No impide
scrapear ni descargar carátulas: solo bloquea el renombrado, y si lo intentas desde el
botón de esa ubicación te pedirá una confirmación extra.

## 5. El flujo de trabajo

### 4.1 Escanear

Botón **Escanear**. Recorre todas las raíces y apunta tamaño y fecha de cada fichero.
Detecta altas, cambios y bajas (marca `missing`, nunca borra registros).

Un escaneo completo de 40.000 ficheros sobre NFS tarda un par de minutos. Se puede
cancelar desde el panel de tareas.

### 4.2 Analizar

Botón **Analizar**. Identifica cada fichero pendiente con esta cadena:

```
metadatos locales  →  IMDb (OMDb)  →  TVDB  →  TMDB  →  TVmaze
```

- **Metadatos locales**: si la carpeta tiene `.plexmatch`, `tvshow.nfo` o `movie.nfo` con
  identificadores, se usan tal cual y el título queda con confianza 1.0. La etiqueta de la
  ficha dirá «metadatos locales».
- **IMDb**: busca por título, obtiene el `imdbID` y enriquece con TMDB. Es la vía para
  miniseries y títulos que TMDB cataloga con otro nombre.
- **TVDB**: búsqueda en español, útil cuando el título traducido no aparece en TMDB.

Cada fichero acaba en uno de estos estados:

| Estado | Significado |
|---|---|
| `matched` | Identificado con confianza suficiente |
| `review` | Identificado, pero con dudas — revísalo |
| `unmatched` | Sin coincidencia; búscalo a mano o ignóralo |
| `duplicate` | Ya hay otra copia de ese título en la misma biblioteca |
| `ignored` | Excluido a propósito |

### 4.3 Calcular plan

Botón **Calcular plan**. Genera la ruta destino de cada fichero identificado, respetando la
plantilla y la estructura Plex/Jellyfin. **No toca nada en disco**: es una propuesta.

Estados resultantes: `planned` (hay destino), `ok` (ya está en su sitio), `conflict` (el
destino está ocupado), `duplicate`.

### 4.4 Revisar

Pestaña **Biblioteca**: rejilla de carátulas, buscador y abecedario lateral (salta a la
letra, no filtra). El filtro «Sin carátula» sirve para localizar lo que falta.

Al pulsar una tarjeta se abre la **ficha**:

- Cabecera con fondo, cartel, año, estado, nota y géneros.
- Contadores: scrapeados, identificados, pendientes, faltantes e ignorados.
- Argumento, reparto con foto y personaje, equipo (dirección, guion, producción, música),
  cadena y estudio.
- Temporadas desplegables con cada episodio y su estado.
- Botones: **Reproducir** (abre el fichero), **VLC**, **Refrescar datos**,
  **Re-identificar**, **Scrapear seleccionados**, **Cartel**, **Fondo**, **Descargar
  artwork**, **Tema**, **Ignorar título**.

### 4.5 Renombrar

Solo cuando tú lo decides. Cuatro alcances:

| Botón | Alcance |
|---|---|
| **Renombrar…** (cabecera) | Todo el plan, salvo ubicaciones «No renombrar» |
| **Ejecutar plan de esta ubicación** | Solo la ubicación elegida en el desplegable |
| **Renombrar selección** | Las tarjetas marcadas con la casilla |
| Botón en la ficha | Ese título |

Si la tarea supera 2.000 ficheros, se ofrece **Ejecutar ahora / Encolar / Cancelar**.

---

## 6. Tareas

El barrido programado (**Ajustes → Escaneo automático**) ejecuta cuatro pasos:

1. **Escanear** las bibliotecas en busca de altas, cambios y bajas.
2. **Emparejar** los ficheros nuevos con su serie o película.
3. **Scrapear episodios**: descarga sinopsis, título y fecha de cada capítulo de las series
   detectadas en esa pasada. Además completa 25 series por pasada a las que aún les falten datos,
   así que una serie nueva queda lista sin intervención manual.
4. **Planificar** las rutas destino.

Los botones de la cabecera usan los mismos pasos: «Identificar» empareja y scrapea episodios.


Cada acción abre un panel a la derecha (no tapa el contenido) con:

- Barra de progreso y contador `hechos / total`.
- El fichero que está procesando en ese momento.
- Tiempo transcurrido y **Cancelar**.

Se ejecutan hasta **3 en paralelo**. Las que llegan cuando ya hay tres esperan en cola.

> El planificador automático (cada 30 min, configurable) solo escanea, identifica y
> planifica. **Nunca renombra.**

---

## 7. Plantillas de renombrado

*Ajustes → Plantillas*. Definen el **nombre del fichero**; la carpeta del título siempre es
`Título (Año)` porque Plex y Jellyfin la necesitan así.

Tokens disponibles:

| Token | Ejemplo |
|---|---|
| `{title}` `{original_title}` | `Envidiosa` |
| `{year}` | `2024` |
| `{season:02}` `{episode:02}` | `03` |
| `{episode_title}` | `Plantar bandera` |
| `{resolution}` | `1080p` |
| `{source}` | `WEB-DL`, `BDRip`, `BluRay` |
| `{vcodec}` `{acodec}` | `x265`, `EAC3` |
| `{audio}` | `5.1` |
| `{lang}` | `Castellano`, `Latino`, `VOSE` |
| `{group}` | grupo del ripeo |
| `{quality}` | `WEB-DL-1080p-x265-EAC3` |
| `{ext}` `{tmdb}` `{imdb}` `{tvdb}` | — |

Ejemplo completo:

```
{title} ({year}) {lang}-{source}-{resolution}-{vcodec}-{acodec}
→ El complot de Mega-Megamind (2011) 1080p-x264-AC3.mkv
```

Los tokens vacíos no dejan guiones sueltos. En series, si tu plantilla no incluye
`SxxExx`, el programa lo antepone para no romper el reconocimiento de episodios.

---

## 8. Artwork y temas

- **Descargar artwork**: rellena carteles, fondos y logos que falten, sin sobrescribir.
  Se puede lanzar por título o global (con o sin filtro de ubicación).
- **Selector manual**: en la ficha, *Cartel* / *Fondo* / *Logo* muestran propuestas de
  TMDB, Fanart.tv y TVDB, en español primero. Al pulsar una se abre a tamaño completo con
  su resolución antes de aplicarla. La imagen anterior se conserva como `poster.jpg.bak-<fecha>`.
- **Tema musical**: series desde Plex (`theme.mp3`); películas con el extracto de iTunes
  convertido a MP3. Se guarda como `theme.mp3` en la carpeta del título.

---

## 9. Re-scrapear episodios

Actualiza los metadatos **de los episodios** de series que ya están identificadas, sin volver a
emparejarlas. Sirve cuando las fichas salen sin sinopsis, sin fecha de emisión o con títulos en
inglés.

Botón **«Re-scrapear episodios»** en la barra de la Biblioteca. Abre un diálogo con dos decisiones:

| Opción | Qué hace |
|---|---|
| **Todas las series de la biblioteca** | Recorre todas las series de todas las ubicaciones |
| **Solo la ubicación seleccionada** | Solo la que esté elegida en el desplegable |

| Identificación | Cuándo usarla |
|---|---|
| **Reidentificar las que no tienen id o parecen mal identificadas** (recomendado) | Busca solo cuando falta el identificador o cuando el título guardado no se parece al nombre de la carpeta. Al reidentificar busca por el **nombre de la carpeta**, que suele ser más fiel |
| **Reidentificar solo las que no tienen identificador** | Conserva todo lo demás tal cual |
| **Conservar la identificación actual** | No toca las series; solo refresca los episodios |
| **Reidentificar todas por la mejor coincidencia** | Revisa todas las series y se queda con la primera coincidencia. Útil tras un renombrado masivo equivocado; conviene revisar el resultado |

Qué escribe, por episodio: **título, sinopsis, fecha de emisión**, la valoración de la serie y la
imagen del episodio como `<fichero>-thumb.jpg` junto al vídeo, que es lo que leen Plex y Jellyfin.

No renombra, no mueve y no borra nada. Se ejecuta en segundo plano: el progreso sale en la barra
lateral y se puede cancelar.

## 10. Reproducir para identificar

El botón ▶ de la cabecera y el de cada episodio sirven el fichero por HTTP con soporte de
*Range*. Si el navegador soporta el códec, se reproduce ahí; si no (MKV/HEVC), lo descarga
y lo abre con tu reproductor. El botón **VLC** usa el esquema `vlc://` (requiere VLC
instalado en tu equipo).

---

## 10 bis. Aspecto

**Ajustes → Estudio de aspecto**. Cuatro bloques:

| Bloque | Qué controla |
|---|---|
| Atmósferas | Diez paletas completas (aurora, cine ámbar, seda, obsidiana, negro puro, grafito, medianoche, esmeralda, violeta, día claro) |
| Tipografía | Plus Jakarta Sans, Space Grotesk, Inter, IBM Plex Sans, JetBrains Mono o la del sistema |
| Efectos | Luz que sigue al puntero y fondo ambiente degradado |
| Tipografía | Familia y **tamaño del texto** (80 %–130 %), aplicado proporcionalmente a toda la interfaz |
| Vista previa | Muestra el título con degradado y las píldoras con la paleta activa |

Todo se guarda en el navegador. Los mismos atajos están en los puntos de color al pie de la barra
lateral.

## 11. Operaciones y deshacer

Pestaña **Actividad**: cada movimiento con fecha, origen, destino y botón **Deshacer**.
También queda en `/data/journal.jsonl`.

Nada se borra: si un destino está ocupado, el fichero se queda donde estaba y se marca
`conflict`; si detecta un título repetido, `duplicate`. Los dos son inertes hasta que tú
decidas.

---

## 12. Problemas frecuentes

**No encuentra una serie que sí existe.**
Comprueba el nombre de la carpeta: si el título está traducido y TMDB/TVDB no lo tienen así,
añade el id de IMDb (`tt…`) en el nombre de la carpeta o del fichero. También puedes usar
*Re-identificar* y buscar a mano.

**Todo sale «sin carátula».**
Falta la clave de TMDB, o el arte no existe en origen. Mira *Artwork faltante* en la
biblioteca: el número indica cuántos títulos tienen arte incompleto.

**El abecedario salta a otra letra.**
El abecedario no filtra: desplaza la lista completa. Si tienes un filtro de texto activo, la
letra se reinicia para no mezclar criterios.

**Una ubicación no se renombra.**
Está marcada como «No renombrar». Es intencionado; cámbialo en Ajustes si quieres.

**La interfaz no responde mientras una tarea corre.**
No debería: las lecturas usan conexiones con espera corta. Si pasa, revisa los logs del
contenedor.

**Quiero empezar de cero.**
Para y borra `/data/mediascraper.db`. Se pierde el plan y las identificaciones, no los
ficheros.

---

## 13. NFO completo, colecciones y extras

Cada película recibe un `movie.nfo` con **título original, argumento, tagline, certificación
por edad, país, estudio, género, colección y edición**, además de los ids de TMDB/IMDb.
Las colecciones de TMDB se escriben como `<set>`, lo que hace que Jellyfin y Plex agrupen la
saga automáticamente.

Junto al título se guardan `poster.jpg`, `fanart.jpg`, `landscape.jpg` (16:9),
`clearlogo.png`, `banner.jpg` y hasta tres imágenes en `extrafanart/`.

Las ediciones se detectan en el nombre del fichero (*Director's Cut*, *Extended*, *Uncut*,
*Remastered*) y quedan reflejadas en el NFO.

## 13. Duplicados e informes

**Pendientes → Duplicados con calidad** compara los ficheros repetidos de cada título:
resolución, fuente, códec y tamaño, con una recomendación de cuál conservar y el ahorro
potencial. Es solo un informe: **no mueve ni borra nada**.

**Ajustes → Exportar inventario** genera un CSV (separador `;`, para Excel en español) o un
HTML con toda la biblioteca: título, año, temporada, episodio, estado, destino y ruta.

## 13 ter. Fichas de personas

En la ficha de una serie o película, el reparto es clicable: abre la ficha de cada actor con su
biografía, lugar y fecha de nacimiento y la filmografía completa, separada en series y películas.
Los títulos que ya están en tu biblioteca aparecen marcados, y los que no llevan un botón
**Pedir** para encargarlos a Radarr o Sonarr.

## 13 bis. Duplicados y papelera

**Pendientes → Títulos duplicados (todos)** lista las series y películas que tienen copia en la
misma ubicación, con tipo, número de ficheros, tamaño y las carpetas implicadas. Cada fila ofrece:

| Acción | Qué hace |
|---|---|
| **Ficheros** | Muestra cada fichero con su resolución y tamaño |
| **Reidentificar** | Descarta la identificación y vuelve a emparejar |
| **Borrar** | Solo si está habilitado en Ajustes; papelera o definitivo |
| **Ignorar** | Acepta el título como distinto: **no vuelve a marcarse** en los barridos |

Los aceptados quedan en un desplegable al pie, con opción de revertir.

**Revisar → Papelera** muestra los títulos enviados a `<biblioteca>/.trash/<fecha>/`, con
**Restaurar** (los devuelve a su ruta original) y **Borrar** definitivo.

## 14. Servidores multimedia

Mediascraper avisa a **todas las instancias** de Plex, Jellyfin y Emby que tengas dadas de alta
para que refresquen sus bibliotecas sin esperar a su escaneo programado. Lo hace en tres momentos:

1. Al terminar un renombrado o una escritura de metadatos.
2. **Al acabar cada barrido en el que se hayan detectado títulos nuevos** (se puede desactivar en
   Ajustes → «Refrescar servidores al detectar contenido»).
3. Cuando pulses **Refrescar bibliotecas** en la tarjeta de servidores.

Emby usa la misma API que Jellyfin, así que basta con elegir el tipo correcto y su clave.

En **Ajustes → Servidores multimedia** puedes añadir tantas como quieras: tipo, nombre, URL
con su puerto y token. El botón **Probar** comprueba que responde antes de guardar, y al
guardar se verifica cada una; solo se quedan las que contestan.

Si una dirección redirige a otra (por ejemplo de `http` a `https`, o a otro puerto), la
prueba lo dice con la dirección exacta a la que apunta, en vez de devolver un 401 sin
explicación.

### HTTPS y proxy inverso

La URL admite **`https`** y **subcarpeta**, para servidores publicados detrás de un proxy:

| Caso | URL que debes poner |
|---|---|
| LAN directa | `http://192.168.1.10:8096` |
| Jellyfin tras NPM / Traefik | `https://jellyfin.midominio.com` |
| Jellyfin en subruta | `https://midominio.com/jellyfin` |
| Plex con certificado | `https://plex.midominio.com` |

Si pegas la dirección del navegador (`https://host/jellyfin/web/index.html`), el programa le
quita `/web` y `/index.html` automáticamente.

### Infuse

Infuse **no tiene API pública**: no se le puede pedir por HTTP que refresque su biblioteca.
Por eso, al refrescar una instancia de Infuse lo que hace el programa es refrescar las de
**Plex y Jellyfin** que tengas dadas de alta —de donde Infuse lee— y él sincroniza al abrir la
app o al deslizar hacia abajo en la pantalla de biblioteca.

En la ficha se puede usar **«Reproducción externa»** con el esquema `infuse://` para abrir el
título directamente en Infuse (Ajustes → Reproductor externo).

## 15. Descargas con Radarr y Sonarr

Sirve para **encargar** una película o una serie que no tengas en la biblioteca: el programa la da
de alta en tu Radarr/Sonarr con la etiqueta `es` y lanza la búsqueda.

### Dónde está la API Key

| Programa | Ruta |
|---|---|
| **Radarr** | *Settings → General → Security → API Key* (al final de la página) |
| **Sonarr** | *Settings → General → Security → API Key* |

También aparece en el fichero `config.xml` de cada contenedor, dentro de la etiqueta `<ApiKey>`.

### Dar de alta una instancia

**Ajustes → Descargas · Radarr y Sonarr → Añadir instancia**. Por cada una:

| Campo | Ejemplo |
|---|---|
| Tipo | Radarr o Sonarr |
| Nombre | `Adultos`, `Infantil`… (el que quieras, solo para identificarla) |
| URL | `http://192.168.1.10:7878` (sin barra final) |
| API Key | la de 32 caracteres |

Pulsa **Probar** para comprobar que responde y **Guardar instancias**. Al guardar, el programa lee
los perfiles de calidad y las carpetas raíz de esa instancia: elige un **perfil 1080p** y una
**carpeta**. Se pueden tener varias instancias del mismo tipo (por ejemplo dos Radarr, uno para
adultos y otro para infantil).

### El español

Radarr y Sonarr **no tienen un campo de idioma**: el castellano se garantiza con *Custom Formats*
dentro del perfil de calidad. El programa añade siempre la **etiqueta `es`** al título, pero si
quieres asegurar el idioma, usa un perfil que filtre Castellano.

### Cómo se encarga

1. Busca en la biblioteca algo que no tengas: aparece **«Pedir película a Radarr»** y
   **«Pedir serie a Sonarr»**.
2. O entra en la ficha de un actor y pulsa **Pedir** en cualquier título de su filmografía que no
   esté en tu biblioteca.
3. Elige la instancia, revisa los candidatos y, en series, marca las temporadas (todas por defecto).
4. **Pedir** → se da de alta y se lanza la búsqueda automática.

Cada encargo queda registrado en **Historial** con el título, la instancia y el resultado.

## 16. Revisión asistida

Pestaña **Revisar**. Agrupa todo lo que está en revisión o sin coincidencia **por título**, no
por fichero: *Tom and Jerry · 116 ficheros · sin temporada*. Cada fila ofrece cuatro acciones:

| Acción | Qué hace |
|---|---|
| **Aplicar** | Asigna la temporada que escribas a todos los ficheros del grupo |
| **Inferir** | Deduce temporada y episodio con la numeración absoluta y los recuentos del proveedor |
| **Renumerar** | Numera los ficheros del grupo del 1 en adelante |
| **Excluir** | Saca el título completo del catálogo |

## 17. Huecos e integridad

**Series incompletas**: episodios que el proveedor tiene y tú no, con `presentes/esperados` y
porcentaje. Sirve para decidir si buscar lo que falta o dar la serie por cerrada.

**Integridad**: revisión con `ffprobe` de todos los ficheros: menores de 1 MB, sin pista de
vídeo, duración inferior a un minuto o ilegibles. El informe queda guardado con su fecha y se
puede repetir cuando quieras.

## 18. Subtítulos

Con una clave de **OpenSubtitles** en Ajustes —y usuario y contraseña si vas a descargar, porque
la API los exige— cada ficha muestra un botón **Subtítulos** que busca en español y guarda
`<nombre>.es.srt` junto al vídeo. Si falta la clave, el aviso lo dice en vez de fallar en silencio.

## 19. Mantenimiento

- **Patrones de exclusión**: una expresión regular por línea; lo que case no se escanea. Útil
  para `(?i)/sample/`, `\.iso$`, `(?i)trailers/`.
- **Aviso por Apprise**: si indicas la URL, al terminar una tarea de más de dos minutos se envía
  título, estado y duración.
- **Espacio y calidad**: GB por biblioteca, reparto por resolución, títulos sin carátula y sin
  subtítulos externos.
- **Deshacer por sesión**: en Historial, las operaciones se agrupan en bloques de 10 minutos y
  se revierten en bloque.

## 20 quinquies. Lo visto, etiquetas, API y aniversarios

- **Continuar viendo** (Análisis): series a medio ver y abandonadas según Plex/Jellyfin/Emby.
  «Actualizar visto» relee los servidores; el umbral de abandono se ajusta en la misma fila.
- **Filmografía** y **Recomendaciones** (Análisis): dos trabajos de TMDB. «Calcular recomendaciones»
  descarga créditos y recomendaciones de los títulos con nota ≥ 7; «Buscar filmografía» busca las
  películas de esos directores que faltan.
- **Títulos sueltos**: películas fuera de su carpeta propia con destino propuesto y *Mover
  seleccionados* (dentro de la misma biblioteca).
- **Etiquetas**: en la ficha (tarjeta Etiquetas) o en lote desde la barra de selección; filtro en
  la barra de vistas de la biblioteca.
- **API e integraciones** (Ajustes): token de API con `/api/ext/status`, `/api/ext/scan`,
  `/api/ext/request` y `/api/ext/retry` (cabecera `X-API-Key`); webhook `/api/webhook/arr?token=…`
  para Radarr/Sonarr.
- **Avisos del navegador**: casilla en Ajustes y botón «Permitir avisos»; hay que usar HTTPS o
  localhost y tener la pestaña abierta.
- **Bitrate bajo** y **Subs EN que faltan** están en el panel de idiomas.
- **Descargas**: «Ver descuadre» (biblioteca frente a Radarr/Sonarr) y «Series al día».
- **Aniversarios** en Análisis.

## 20 quater. Disco, calidad, sagas, bloqueados y servidores

- **Guarda de espacio** (Ajustes → Disco y descargas): pausa qBittorrent si un disco baja del
  umbral y lo reanuda al recuperarse. La URL de qBittorrent se deduce de Radarr/Sonarr si se deja
  vacía. *Comprobar ahora* lo evalua sin esperar al planificador.
- **Aviso de disco**: por Apprise una vez al día si un disco supera el % ocupado indicado.
- **Descargas atoradas**: las descargas que llevan N minutos sin progresar aparecen en Descargas
  y se avisan una sola vez; se comprueba cada 5 minutos.
- **Importaciones bloqueadas**: en Descargas, los bloqueos con su motivo, el título y episodios
  que les corresponden y botones para lanzar un ManualImport.
- **Sagas** (Análisis): *Buscar sagas* guarda las colecciones de TMDB; *Ver sagas incompletas*
  lista las que tienen entregas sin tener y las pide a Radarr.
- **Calidad** (Análisis): *Ver calidad* da el reparto de resoluciones y las películas mejorables.
- **Disco frente a Plex/Jellyfin**: *Comparar* y *Ver resultado*.
- **Nota y vistas**: filtro de nota junto a las carátulas; *Guardar vista* guarda los filtros
  con nombre en la barra de vistas.
- **Restaurar copia** en Ajustes → Copias de seguridad (antes guarda una del estado actual) y
  purgado de la papelera a los N días (0 = nunca).

## 20 bis. Evolución, residuos, subtítulos y faltantes en bloque

- **Evolución del espacio**: cada día se guarda una foto; la gráfica muestra los últimos 90 días,
  el crecimiento diario y los días que quedan al ritmo actual.
- **Residuos**: *Buscar residuos* (tarda ~1,5 min) lista muestras, descargas a medias, ficheros
  de 0 bytes, `.nfo` huérfanos y carpetas vacías; *Mover a papelera* los lleva a `.trash`.
- **Subs ES que faltan**: en la tarjeta de Idiomas; busca en OpenSubtitles (necesita clave,
  usuario y contraseña) subtítulos en español para los vídeos que no tienen ninguno.
- **Faltantes en bloque**: *Ver series incompletas* y *Pedir faltantes a Sonarr*.
- **Búsqueda global**: `Ctrl+K` (o `⌘K`) abre el cuadro de búsqueda de títulos, personas y
  ficheros.
- **Informe periódico**: Ajustes → Barrido automático → «Informe periódico por Apprise»
  (desactivado, cada día, cada semana o cada mes).

## 20 ter. Análisis: espacio, limpieza, duplicados e idiomas

**Espacio**: cuánto ocupa cada biblioteca en la base de datos y cuánto queda libre en su
montaje (barra en ámbar por debajo del 20 % y en rojo por debajo del 10 %), más los 25 títulos
más pesados.

**Limpieza guiada**: consulta la actividad de **todos los usuarios** de Plex, Jellyfin y Emby y
propone los títulos que nadie ha visto (*nunca vista*) o que se dejaron hace más de 12 meses sin
terminar (*abandonada*), con su peso. **Actualizar vistas** recalcula esos datos en segundo plano
(tarda un par de minutos). El botón *A papelera* mueve el título a `.trash` después de confirmar:
no borra nada de forma definitiva.

**Duplicados físicos**: ficheros distintos con el mismo tamaño (más de 200 MB). Son candidatos a
revisar: dos versiones de la misma película también tienen tamaños parecidos.

**Idiomas**: *Analizar 400 ficheros* lanza ffprobe sobre los que aún no se han mirado y acumula
resultados; el resumen dice cuántos títulos tienen audio en español y lista los que no.

## 20 quater. Copias de seguridad y ventana horaria

Cada día se guarda una copia de la base de datos en `/data/backups` (se conservan 8). En Ajustes
puedes crear una copia al momento, descargarla, y **exportar o importar toda la configuración**
(ajustes, bibliotecas, Radarr/Sonarr y servidores) en un JSON.

**Ventana horaria**: en Ajustes, «Barrido automático · ventana horaria» limita el barrido
periódico a las horas que indiques (p. ej. 02:00 → 07:00). Vacío = sin límite.

## 20. Próximamente, descargas y faltantes

**Próximamente** (barra lateral) muestra los estrenos de los próximos 14 días según Sonarr y
Radarr: serie o película, episodio, carátula y estado (*Descargado*, *Pendiente*, *No
monitorizado*). Si no hay nada, lo dice.

**Descargas** reúne la salud de las instancias de Radarr/Sonarr:
- la **cola real**: Sonarr lista una fila por episodio, aquí se agrupa por descarga;
- los **bloqueos de importación** con el motivo que devuelve el programa (título que no coincide,
  episodio ya existente…);
- el **espacio libre** por carpeta raíz: en ámbar por debajo del 20 %, en rojo por debajo del 10 %.

**Faltantes → Sonarr**: en la ficha de una serie (o en la barra de selección) pide a Sonarr que
busque los episodios que faltan. Solo actúa si hay temporadas incompletas; si la serie no está
en Sonarr te lo dice. No toca nada en tu biblioteca.

## 21. Instalar como aplicación y atajos

El programa se puede instalar como aplicación (PWA) desde el navegador: menú → *Instalar
MediaScraper*. Requiere **HTTPS** (o `localhost`); detrás de tu proxy inverso funciona.

Atajos de teclado:

| Tecla | Acción |
|---|---|
| `/` | Ir a Biblioteca y enfocar la búsqueda |
| `1`…`9` | Cambiar de sección en el orden de la barra lateral |
| `Esc` | Cerrar ficha, visor de cartel, episodio o diálogo |

## 20 bis. API rápida

```bash
# estado y contadores
curl -s localhost:8890/api/status

# lanzar un análisis solo de una biblioteca
curl -s -X POST localhost:8890/api/run -H 'Content-Type: application/json' \
     -d '{"steps":["scan","match","plan"],"library":3}'

# renombrar solo los ficheros seleccionados
curl -s -X POST localhost:8890/api/apply -H 'Content-Type: application/json' \
     -d '{"scope":"titles","titles":[101,102]}'

# tareas en curso
curl -s localhost:8890/api/jobs

# lo que está en revisión, agrupado por título
curl -s localhost:8890/api/review

# asignar temporada a un lote y planificar
curl -s -X POST localhost:8890/api/review/season -H 'Content-Type: application/json' \
     -d '{"titles":[101,102,103],"season":2}'

# huecos, integridad, espacio y subtítulos
curl -s localhost:8890/api/gaps
curl -s localhost:8890/api/stats/libraries
curl -s -X POST localhost:8890/api/subtitles -H 'Content-Type: application/json' \
     -d '{"titles":[101]}'
```

Todas las rutas están en el README.
