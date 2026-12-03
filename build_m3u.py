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
    ("TDT Espana", "https://www.tdtchannels.com/lists/tv.m3u"),
    ("Espanol General", "https://iptv-org.github.io/iptv/languages/spa.m3u"),
]

# Categorias extra para la mega lista (cine, series, anime, deportes y HD curado)
FUENTES_EXTRA = [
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


def descargar_bytes(url: str) -> bytes | None:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    ctx = ssl.create_default_context()
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_SECONDS, context=ctx) as resp:
            return resp.read()
    except (HTTPError, URLError, TimeoutError, OSError) as exc:
        print(f"  [OMITIDA] {url} -> {exc}")
        return None


@lru_cache(maxsize=64)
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


def construir_playlist(
    fuentes: list[tuple[str, str]],
    archivo_salida: Path,
    canales_iniciales: list[tuple[str, str]] | None = None,
) -> int:
    vistos: set[str] = set()
    canales_salida: list[tuple[str, str]] = []

    print(f"\n=== Generando {archivo_salida.name} ===")
    for extinf, stream_url in canales_iniciales or ():
        clave = stream_url.strip()
        if clave in vistos:
            continue
        vistos.add(clave)
        canales_salida.append((extinf, clave))
    if canales_iniciales:
        print(f"  [OK] Inyectados al inicio: +{len(canales_salida)} canales NBA y Baloncesto")

    for etiqueta, url in fuentes:
        texto = descargar_texto(url)
        if not texto:
            continue
        canales = parsear_canales(texto, etiqueta)
        agregados = 0
        for extinf, stream_url in canales:
            clave = stream_url.strip()
            if clave in vistos:
                continue
            vistos.add(clave)
            canales_salida.append((extinf, clave))
            agregados += 1
        print(f"  [OK] {etiqueta}: +{agregados} canales nuevos")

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
    construir_playlist(FUENTES_ESPANOL, roku_m3u, canales_iniciales=canales_nba)
    construir_playlist(FUENTES_ESPANOL + FUENTES_EXTRA, raiz / "super_lista.m3u")
    generar_epg(roku_m3u, raiz / "epg.xml")


if __name__ == "__main__":
    main()
