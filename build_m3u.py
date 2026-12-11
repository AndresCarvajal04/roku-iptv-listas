#!/usr/bin/env python3
"""Generador de listas M3U limpias y deduplicadas para Roku (Kwick Player)."""

from functools import lru_cache
import gzip
from pathlib import Path
import re
import ssl
import urllib.request
from urllib.error import HTTPError, URLError
import xml.etree.ElementTree as ET

EPG_URL = "https://raw.githubusercontent.com/AndresCarvajal04/roku-iptv-listas/main/epg.xml"
EPG_SOURCE_URL = "https://www.tdtchannels.com/epg/TV.xml.gz"
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
TIMEOUT_SECONDS = 25

# Fuentes optimizadas en español (ideales para no saturar la RAM del TCL Roku)
FUENTES_ESPANOL = [
    ("Pluto TV MX", "https://raw.githubusercontent.com/BuddyChewChew/app-m3u-generator/main/playlists/plutotv_mx.m3u"),
    ("Pluto TV AR", "https://raw.githubusercontent.com/BuddyChewChew/app-m3u-generator/main/playlists/plutotv_ar.m3u"),
    ("Pluto TV CL", "https://raw.githubusercontent.com/BuddyChewChew/app-m3u-generator/main/playlists/plutotv_cl.m3u"),
    ("Pluto TV ES", "https://raw.githubusercontent.com/BuddyChewChew/app-m3u-generator/main/playlists/plutotv_es.m3u"),
    ("Plex TV MX", "https://raw.githubusercontent.com/BuddyChewChew/app-m3u-generator/main/playlists/plex_mx.m3u"),
    ("Plex TV ES", "https://raw.githubusercontent.com/BuddyChewChew/app-m3u-generator/main/playlists/plex_es.m3u"),
    ("Samsung TV Plus ES", "https://raw.githubusercontent.com/BuddyChewChew/app-m3u-generator/main/playlists/samsungtvplus_es.m3u"),
    ("Colombia TV", "https://iptv-org.github.io/iptv/countries/co.m3u"),
    ("Mexico TV", "https://iptv-org.github.io/iptv/countries/mx.m3u"),
    ("Argentina TV", "https://iptv-org.github.io/iptv/countries/ar.m3u"),
    ("Chile TV", "https://iptv-org.github.io/iptv/countries/cl.m3u"),
    ("Peru TV", "https://iptv-org.github.io/iptv/countries/pe.m3u"),
    ("Ecuador TV", "https://iptv-org.github.io/iptv/countries/ec.m3u"),
    ("Venezuela TV", "https://iptv-org.github.io/iptv/countries/ve.m3u"),
    ("Rep. Dominicana TV", "https://iptv-org.github.io/iptv/countries/do.m3u"),
    ("Bolivia TV", "https://iptv-org.github.io/iptv/countries/bo.m3u"),
    ("Paraguay TV", "https://iptv-org.github.io/iptv/countries/py.m3u"),
    ("Uruguay TV", "https://iptv-org.github.io/iptv/countries/uy.m3u"),
    ("Costa Rica TV", "https://iptv-org.github.io/iptv/countries/cr.m3u"),
    ("Guatemala TV", "https://iptv-org.github.io/iptv/countries/gt.m3u"),
    ("Panama TV", "https://iptv-org.github.io/iptv/countries/pa.m3u"),
    ("Puerto Rico TV", "https://iptv-org.github.io/iptv/countries/pr.m3u"),
    ("Honduras TV", "https://iptv-org.github.io/iptv/countries/hn.m3u"),
    ("El Salvador TV", "https://iptv-org.github.io/iptv/countries/sv.m3u"),
    ("Nicaragua TV", "https://iptv-org.github.io/iptv/countries/ni.m3u"),
    ("Cuba TV", "https://iptv-org.github.io/iptv/countries/cu.m3u"),
    ("LG Channels CO", "https://www.apsattv.com/colg.m3u"),
    ("LG Channels MX", "https://www.apsattv.com/mxlg.m3u"),
    ("LG Channels AR", "https://www.apsattv.com/arlg.m3u"),
    ("LG Channels CL", "https://www.apsattv.com/cllg.m3u"),
    ("LG Channels PE", "https://www.apsattv.com/pelg.m3u"),
    ("LG Channels ES", "https://www.apsattv.com/eslg.m3u"),
    ("Rakuten TV ES", "https://www.apsattv.com/rakuten_es.m3u"),
    ("TDT Espana", "https://www.tdtchannels.com/lists/tv.m3u"),
    ("Espanol General", "https://iptv-org.github.io/iptv/languages/spa.m3u"),
]

# Plataformas FAST internacionales filtradas a canales en espanol/latino
FUENTES_FAST_ESPANOL = [
    ("Pluto TV US Latino", "https://raw.githubusercontent.com/BuddyChewChew/app-m3u-generator/main/playlists/plutotv_us.m3u"),
    ("Roku Channel Latino", "https://raw.githubusercontent.com/BuddyChewChew/app-m3u-generator/main/playlists/roku_all.m3u"),
    ("WhaleTV Latino", "https://www.apsattv.com/whaletvplus_all.m3u"),
    ("Plex TV US Latino", "https://raw.githubusercontent.com/BuddyChewChew/app-m3u-generator/main/playlists/plex_us.m3u"),
]

# Categorias extra para la mega lista (cine, series, anime, deportes y HD curado)
FUENTES_EXTRA = [
    ("The Roku Channel", "https://raw.githubusercontent.com/BuddyChewChew/app-m3u-generator/main/playlists/roku_all.m3u"),
    ("Tubi", "https://raw.githubusercontent.com/BuddyChewChew/app-m3u-generator/main/playlists/tubi_all.m3u"),
    ("WhaleTV Plus", "https://www.apsattv.com/whaletvplus_all.m3u"),
    ("Peliculas", "https://iptv-org.github.io/iptv/categories/movies.m3u"),
    ("Series", "https://iptv-org.github.io/iptv/categories/series.m3u"),
    ("Anime y Animacion", "https://iptv-org.github.io/iptv/categories/animation.m3u"),
    ("Infantil", "https://iptv-org.github.io/iptv/categories/kids.m3u"),
    ("Deportes", "https://iptv-org.github.io/iptv/categories/sports.m3u"),
    ("Entretenimiento", "https://iptv-org.github.io/iptv/categories/entertainment.m3u"),
    ("Comedia", "https://iptv-org.github.io/iptv/categories/comedy.m3u"),
    ("Documentales", "https://iptv-org.github.io/iptv/categories/documentary.m3u"),
    ("Clasicos", "https://iptv-org.github.io/iptv/categories/classic.m3u"),
    ("Musica", "https://iptv-org.github.io/iptv/categories/music.m3u"),
    ("Ciencia", "https://iptv-org.github.io/iptv/categories/science.m3u"),
    ("Noticias", "https://iptv-org.github.io/iptv/categories/news.m3u"),
    ("Educacion", "https://iptv-org.github.io/iptv/categories/education.m3u"),
    ("Cultura", "https://iptv-org.github.io/iptv/categories/culture.m3u"),
    ("Free-TV HD", "https://raw.githubusercontent.com/Free-TV/IPTV/master/playlist.m3u8"),
]

# Fuentes deportivas y EE. UU. para filtrar NBA, baloncesto y deportes en vivo
FUENTES_DEPORTES = [
    ("Deportes IPTV", "https://iptv-org.github.io/iptv/categories/sports.m3u"),
    ("Pluto TV US", "https://raw.githubusercontent.com/BuddyChewChew/app-m3u-generator/main/playlists/plutotv_us.m3u"),
    ("Plex TV US", "https://raw.githubusercontent.com/BuddyChewChew/app-m3u-generator/main/playlists/plex_us.m3u"),
    ("Samsung TV Plus US", "https://raw.githubusercontent.com/BuddyChewChew/app-m3u-generator/main/playlists/samsungtvplus_us.m3u"),
]

HTTP_URL_RE = re.compile(r"^https?://\S+$", re.IGNORECASE)
TVG_ID_RE = re.compile(r'tvg-id=["\']([^"\']+)["\']', re.IGNORECASE)
TVG_LOGO_RE = re.compile(r'tvg-logo=(["\']).*?\1', re.IGNORECASE)
GROUP_TITLE_RE = re.compile(r'group-title=(["\']).*?\1', re.IGNORECASE)

PALABRAS_NBA = ("nba", "basketball", "baloncesto", "wnba", "g league", "fiba", "hoops", "bball")
PALABRAS_DEPORTES = (
    "espn", "fox sports", "cbs sports", "tnt", "bein", "tudn",
    "tyc", "directv sports", "win sports", "gol", "dazn", "sport",
)
NBA_RE = re.compile(r"\b(?:" + "|".join(re.escape(k) for k in PALABRAS_NBA) + r")\b", re.IGNORECASE)
DEPORTES_RE = re.compile("|".join(re.escape(k) for k in PALABRAS_DEPORTES), re.IGNORECASE)
ESPANOL_FAST_RE = re.compile(
    r"\[ES\]|en español|en espanol|\bespanol\b|\bespañol\b|\blatino\b|\bspanish\b"
    r"|\bvix\b|\bcanela\b|\bestrella\s?(?:tv|news|games)\b"
    r"|\btelemundo\b|\bunivision\b|\bunimas\b|\bgalavision\b|\bazteca\b|\bwapa\+"
    r"|\bnovelas?\b|\btelenovelas?\b|\bcuriosity (?:explora|animales|motores)\b"
    r"|\bcine (?:de oro|retro|romantico|amor|premiere|adrenalina|aventura|comedia|navideño|terror|estrellatv|friki)\b"
    r"|\b(?:acapulco shore|caso cerrado|casos de la dra|el capo|celia|la fea mas bella|rebelde"
    r"|el señor de los cielos|como dice el dicho|una familia de diez|40 y 20|las 3 marías|fatmagül"
    r"|construcciones asombrosas|crímenes imperfectos|misterios sin resolver|vidas extremas|más adrenalina"
    r"|la familia del barrio|la novia de estambul|sala de emergencias|freetv estelar|galanes|dramon"
    r"|vevo íconos latinos|vevo regional mexicano|cnn noticias|123go! español|ñ)\b",
    re.IGNORECASE,
)


def descargar_bytes(url: str) -> bytes | None:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    ctx = ssl.create_default_context()
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_SECONDS, context=ctx) as resp:
            return resp.read()
    except (HTTPError, URLError, TimeoutError, OSError) as exc:
        print(f"  [OMITIDA] {url} -> {exc}")
        return None


@lru_cache(maxsize=128)
def descargar_texto(url: str) -> str | None:
    datos = descargar_bytes(url)
    return datos.decode("utf-8", errors="replace") if datos is not None else None


def asegurar_grupo(extinf: str, grupo_default: str) -> str:
    """Si la linea #EXTINF no tiene group-title, inyecta uno para ordenar en Kwick Player."""
    if "group-title=" in extinf.lower():
        return extinf
    idx = extinf.rfind(",")
    if idx == -1:
        return extinf
    return f'{extinf[:idx]} group-title="{grupo_default}"{extinf[idx:]}'


def asignar_grupo(extinf: str, grupo: str) -> str:
    """Fuerza el group-title de la linea #EXTINF al grupo indicado."""
    if GROUP_TITLE_RE.search(extinf):
        return GROUP_TITLE_RE.sub(f'group-title="{grupo}"', extinf, count=1)
    return asegurar_grupo(extinf, grupo)


def parsear_canales(contenido: str, grupo_default: str) -> list[tuple[str, str]]:
    canales: list[tuple[str, str]] = []
    extinf_actual: str | None = None

    for linea_raw in contenido.splitlines():
        linea = linea_raw.strip()
        if not linea or linea.startswith("#EXTM3U"):
            continue
        if linea.startswith("#EXTINF"):
            extinf_actual = asegurar_grupo(linea, grupo_default)
        elif linea.startswith("#"):
            # Se omiten directivas #EXTVLCOPT / #KODIPROP que Roku no usa
            continue
        elif HTTP_URL_RE.match(linea):
            if extinf_actual:
                canales.append((extinf_actual, linea))
            extinf_actual = None
        else:
            extinf_actual = None

    return canales


def escribir_playlist(archivo_salida: Path, canales: list[tuple[str, str]]) -> int:
    lineas_salida: list[str] = [f'#EXTM3U x-tvg-url="{EPG_URL}"']
    for extinf, stream_url in canales:
        lineas_salida.append(extinf)
        lineas_salida.append(stream_url)
    archivo_salida.write_text("\n".join(lineas_salida) + "\n", encoding="utf-8", newline="\n")
    print(f"--> Guardado {archivo_salida.name} con {len(canales)} canales unicos.")
    return len(canales)


def _agregar_sin_duplicados(
    canales: list[tuple[str, str]],
    vistos: set[str],
    destino: list[tuple[str, str]],
) -> int:
    agregados = 0
    for extinf, stream_url in canales:
        clave = stream_url.strip()
        if clave in vistos:
            continue
        vistos.add(clave)
        destino.append((extinf, clave))
        agregados += 1
    return agregados


def extraer_canales_filtrados(
    fuentes: list[tuple[str, str]],
    patron: re.Pattern[str],
) -> list[tuple[str, str]]:
    """Extrae canales que coinciden con el patron y fuerza group-title a la etiqueta."""
    vistos: set[str] = set()
    canales_filtrados: list[tuple[str, str]] = []

    print("\n=== Filtrando fuentes FAST en espanol/latino ===")
    for etiqueta, url in fuentes:
        texto = descargar_texto(url)
        if not texto:
            continue
        coincidencias = [
            (asignar_grupo(extinf, etiqueta), stream_url)
            for extinf, stream_url in parsear_canales(texto, etiqueta)
            if patron.search(TVG_LOGO_RE.sub("", extinf))
        ]
        agregados = _agregar_sin_duplicados(coincidencias, vistos, canales_filtrados)
        print(f"  [OK] {etiqueta}: +{agregados} canales en espanol")
    return canales_filtrados


def construir_playlist(
    fuentes: list[tuple[str, str]],
    archivo_salida: Path,
    canales_iniciales: list[tuple[str, str]] | None = None,
    canales_finales: list[tuple[str, str]] | None = None,
) -> int:
    vistos: set[str] = set()
    canales_salida: list[tuple[str, str]] = []

    print(f"\n=== Generando {archivo_salida.name} ===")
    if canales_iniciales:
        agregados_ini = _agregar_sin_duplicados(canales_iniciales, vistos, canales_salida)
        print(f"  [OK] Inyectados al inicio: +{agregados_ini} canales")

    for etiqueta, url in fuentes:
        texto = descargar_texto(url)
        if not texto:
            continue
        agregados = _agregar_sin_duplicados(parsear_canales(texto, etiqueta), vistos, canales_salida)
        print(f"  [OK] {etiqueta}: +{agregados} canales nuevos")

    if canales_finales:
        agregados_fin = _agregar_sin_duplicados(canales_finales, vistos, canales_salida)
        print(f"  [OK] FAST Latino extra: +{agregados_fin} canales nuevos")

    return escribir_playlist(archivo_salida, canales_salida)


def construir_nba_deportes(
    fuentes: list[tuple[str, str]],
    archivo_salida: Path,
) -> tuple[list[tuple[str, str]], int, int]:
    """Filtra NBA/Baloncesto (prioridad 1) y Deportes En Vivo (prioridad 2)."""
    vistos: set[str] = set()
    canales_nba: list[tuple[str, str]] = []
    canales_deportes: list[tuple[str, str]] = []

    print(f"\n=== Generando {archivo_salida.name} ===")
    for etiqueta, url in fuentes:
        texto = descargar_texto(url)
        if not texto:
            continue
        nba_src = 0
        dep_src = 0
        for extinf, stream_url in parsear_canales(texto, etiqueta):
            clave = stream_url.strip()
            if clave in vistos:
                continue
            texto_busqueda = TVG_LOGO_RE.sub("", extinf)
            if NBA_RE.search(texto_busqueda):
                vistos.add(clave)
                canales_nba.append((asignar_grupo(extinf, "NBA y Baloncesto"), clave))
                nba_src += 1
            elif DEPORTES_RE.search(texto_busqueda):
                vistos.add(clave)
                canales_deportes.append((asignar_grupo(extinf, "Deportes En Vivo"), clave))
                dep_src += 1
        print(f"  [OK] {etiqueta}: +{nba_src} NBA/Baloncesto, +{dep_src} Deportes En Vivo")

    escribir_playlist(archivo_salida, canales_nba + canales_deportes)
    return canales_nba, len(canales_nba), len(canales_deportes)


def generar_epg(archivo_m3u: Path, archivo_salida: Path) -> None:
    """Descarga TV.xml.gz, filtra por tvg-id de roku_espanol.m3u y guarda XML plano."""
    print(f"\n=== Generando {archivo_salida.name} ===")
    tvg_ids = {
        tvg_id.strip()
        for tvg_id in TVG_ID_RE.findall(archivo_m3u.read_text(encoding="utf-8"))
        if tvg_id.strip()
    }
    gz_bytes = descargar_bytes(EPG_SOURCE_URL)
    if gz_bytes is None:
        return
    try:
        xml_bytes = gzip.decompress(gz_bytes)
        root = ET.fromstring(xml_bytes)
    except (gzip.BadGzipFile, OSError, ET.ParseError) as exc:
        print(f"  [OMITIDA] {EPG_SOURCE_URL} -> {exc}")
        return

    nuevo_root = ET.Element(root.tag, root.attrib)
    canales = 0
    programas = 0
    for elem in root:
        if elem.tag == "channel" and elem.get("id") in tvg_ids:
            nuevo_root.append(elem)
            canales += 1
        elif elem.tag == "programme" and elem.get("channel") in tvg_ids:
            nuevo_root.append(elem)
            programas += 1

    ET.ElementTree(nuevo_root).write(archivo_salida, encoding="utf-8", xml_declaration=True)
    print(f"--> Guardado {archivo_salida.name}: {canales} canales, {programas} programas.")


def main() -> None:
    raiz = Path(__file__).resolve().parent
    roku_m3u = raiz / "roku_espanol.m3u"
    canales_nba, _, _ = construir_nba_deportes(FUENTES_DEPORTES, raiz / "nba_deportes.m3u")
    canales_fast_esp = extraer_canales_filtrados(FUENTES_FAST_ESPANOL, ESPANOL_FAST_RE)
    construir_playlist(
        FUENTES_ESPANOL,
        roku_m3u,
        canales_iniciales=canales_nba,
        canales_finales=canales_fast_esp,
    )
    construir_playlist(
        FUENTES_ESPANOL + FUENTES_EXTRA,
        raiz / "super_lista.m3u",
        canales_finales=canales_fast_esp,
    )
    generar_epg(roku_m3u, raiz / "epg.xml")


if __name__ == "__main__":
    main()
