"""Prueba end-to-end del pipeline sin red (proveedores simulados)."""
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(tempfile.mkdtemp(prefix="mc-test-"))
os.environ["MC_DATA"] = str(ROOT / "data")
LIB_SERIES = ROOT / "lib" / "SERIESTV"
LIB_MOVIES = ROOT / "lib" / "Peliculas"
LIB_MUSIC = ROOT / "lib" / "MUSICA"
for d in (LIB_SERIES, LIB_MOVIES, LIB_MUSIC):
    d.mkdir(parents=True, exist_ok=True)

sys.path.insert(0, "/opt/data/workspace/mediacurator")
from app import config, scan, match, plan, apply as apply_mod  # noqa: E402
from app.providers import Result  # noqa: E402

config.init_db()
with config.connect() as c:
    c.execute("DELETE FROM libraries")
    for path, kind in ((LIB_SERIES, "series"), (LIB_MOVIES, "movie"), (LIB_MUSIC, "music")):
        c.execute("INSERT INTO libraries(path,kind,label) VALUES (?,?,?)", (str(path), kind, str(path)))
    c.commit()

# --- ficheros de prueba
ep = LIB_SERIES / "1992"
ep.mkdir()
(ep / "1992.1x01.Te.acuerdas.de.Curro.(Spanish.English.Subs).WEB-DL.1080p.x264-EAC3.mkv").write_bytes(b"x" * 2048)
(ep / "1992.1x01.Te.acuerdas.de.Curro.(Spanish.English.Subs).WEB-DL.1080p.x264-EAC3.srt").write_bytes(b"1\n")
loose = LIB_SERIES / "1923 - s01e02 - Trono vacio de la naturaleza.mkv"
loose.write_bytes(b"y" * 1024)
(LIB_SERIES / "1923 - s01e02 - Trono vacio de la naturaleza.nfo").write_bytes(b"<x/>")

(LIB_MOVIES / "Abominable.2019.1080p.BluRay.x264-GRP.mkv").write_bytes(b"z" * 4096)

album = LIB_MUSIC / "ABBA" / "Gold (1992)"
album.mkdir(parents=True)
(album / "01 - Dancing Queen.flac").write_bytes(b"f" * 512)

# --- escaneo
stats = scan.scan_all()
print("scan:", stats)
assert stats["seen"] == 4, stats
assert stats["new"] == 4, stats

# --- emparejamiento simulado
FAKE = {
    "movie": Result(provider="tmdb", kind="movie", title="Abominable", year=2019,
                    overview="Yeti.", ids={"tmdb": "1"}, score=0.97, genres=["Animación"],
                    poster=None, fanart=None),
    "series": Result(provider="tmdb", kind="series", title="1992", year=2024,
                     ids={"tmdb": "2", "tvdb": "3"}, score=0.95,
                     seasons=[{"season": 1, "episodes": 6}]),
    "series1923": Result(provider="tmdb", kind="series", title="1923", year=2022,
                         ids={"tmdb": "4"}, score=0.99,
                         seasons=[{"season": 1, "episodes": 8}]),
}


def fake_identify(prov, kind, title, year, season=None, conn=None):
    if kind == "movie":
        return FAKE["movie"]
    if "1923" in title:
        return FAKE["series1923"]
    return FAKE["series"]


match.identify = fake_identify
from app.providers import Providers  # noqa: E402
Providers.musicbrainz_album = lambda self, artist, album, year: {}
Providers.tmdb_episodes = lambda self, series, season: []
Providers.tvmaze_episodes = lambda self, series, season: []
stats = match.match_pending()
print("match:", stats)
assert stats["matched"] == 4, stats

stats = plan.plan_all()
print("plan:", stats)
with config.connect() as c:
    for r in c.execute("SELECT name,status,target FROM files ORDER BY id"):
        print("  ", r["status"], "|", r["name"][:50], "->", (r["target"] or "")[len(str(ROOT)):])

# --- aplicar (mover de verdad, sin descargar artwork: URLs None)
config.set_setting("mode", "apply")
stats = apply_mod.apply_pending()
print("apply:", stats)
assert stats["applied"] == 4, stats

expected = [
    LIB_SERIES / "1992 (2024)" / "Season 01" / "1992 - S01E01 - Te acuerdas de Curro.mkv",
    LIB_SERIES / "1923 (2022)" / "Season 01" / "1923 - S01E02 - Trono vacio de la naturaleza.mkv",
    LIB_MOVIES / "Abominable (2019)" / "Abominable (2019).mkv",
    LIB_MUSIC / "ABBA" / "Gold (1992)" / "01 - Dancing Queen.flac",
]
for p in expected:
    assert p.exists(), f"FALTA {p}"
    print("  OK", p.relative_to(ROOT))
assert (LIB_SERIES / "1992 (2024)" / "Season 01" / "1992 - S01E01 - Te acuerdas de Curro.nfo").exists(), "nfo episodio"
assert (LIB_SERIES / "1992 (2024)" / "tvshow.nfo").exists(), "nfo serie"
assert (LIB_SERIES / "1992 (2024)" / "Season 01" / "1992 - S01E01 - Te acuerdas de Curro.srt").exists(), "subtítulo arrastrado"
assert (LIB_MOVIES / "Abominable (2019)" / "movie.nfo").exists(), "nfo peli"
assert (LIB_MUSIC / "ABBA" / "Gold (1992)" / "album.nfo").exists(), "nfo album"

# Ningún fichero de media borrado: 4 originales -> 4 en destino
media = [p for p in ROOT.rglob("*") if p.suffix in (".mkv", ".flac")]
assert len(media) == 4, media

# --- conflicto: mismo fichero otra vez -> se marca conflicto, no se toca
dup = LIB_MOVIES / "Abominable.2019.1080p.BluRay.x264-GRP.mkv"
dup.write_bytes(b"z" * 4096)
scan.scan_all()
match.match_pending()
plan.plan_all()
apply_mod.apply_pending()
with config.connect() as c:
    st = c.execute("SELECT status FROM files WHERE path=?", (str(dup),)).fetchone()["status"]
assert st == "duplicate", st
assert dup.exists(), "el duplicado se conserva intacto en su sitio"
assert expected[2].exists(), "el destino original sigue intacto"
media = [p for p in ROOT.rglob("*") if p.suffix in (".mkv", ".flac")]
assert len(media) == 5, media

# --- deshacer
with config.connect() as c:
    opid = c.execute("SELECT id FROM ops WHERE action='rename' ORDER BY id DESC LIMIT 1").fetchone()["id"]
res = apply_mod.undo(opid)
print("undo:", res)
assert res["ok"] and Path(res["detail"].split(" a ", 1)[1]).exists()

print("\nTODO OK ·", ROOT)
