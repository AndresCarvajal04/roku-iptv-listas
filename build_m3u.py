#!/usr/bin/env python3
"""Generador de listas de TV en español para Roku (Kwick Player), Stremio y Nuvio.

v2: se arma desde la base de datos de iptv-org en lugar de concatenar listas.

Listas que genera:
  roku_espanol.m3u   Lista principal, curada y liviana. Sin anuncios insertados.
  super_lista.m3u    Todo lo que pasó los filtros (incluye canales que no son 24/7).
  fast_latino.m3u    Canales FAST en español (Pluto, Plex, Samsung, LG...). Gratis y legales,
                     pero CON anuncios insertados: por eso van aparte.
  nba_deportes.m3u   NBA primero, luego deportes sin anuncios, luego deportes FAST.
  epg.xml            Guía para las listas sin anuncios (fuente: epgshare01).
  epg_fast.xml       Guía para fast_latino.m3u (fuente: i.mjh.nz).
  stremio/           Addon estático de Stremio/Nuvio con los mismos canales.
  reporte.md         Resumen de la última ejecución.

Filtros que aplica:
  * Solo canales en español (idioma del feed) o de países hispanohablantes.
  * Fuera: bloqueados por iptv-org (reclamos de derechos), NSFW, cerrados, teletienda.
  * Fuera: canales de pago (ESPN, HBO, Fox Sports...): en listas gratuitas casi siempre son
    retransmisiones sin licencia que además se caen a cada rato.
  * Fuera de las listas "sin anuncios": servidores que insertan publicidad (FAST, SSAI).
  * Un solo enlace por canal: el que responde, con HTTPS y mayor resolución.
  * Chequeo de salud de cada enlace en paralelo.

Uso:
  python build_m3u.py              # modo estricto (GitHub Actions)
  python build_m3u.py --suave      # no descarta enlaces que solo fallan por conexión
  python build_m3u.py --sin-chequeo
"""

from __future__ import annotations

import argparse
import concurrent.futures as cf
import gzip
import json
import re
import shutil
import socket
import ssl
import unicodedata
import urllib.request
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace
from functools import lru_cache
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse

# --------------------------------------------------------------------------------------
# Configuración
# --------------------------------------------------------------------------------------

REPO_RAW = "https://raw.githubusercontent.com/AndresCarvajal04/roku-iptv-listas/main"
API = "https://iptv-org.github.io/api"
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
TIMEOUT = 25
TIMEOUT_CHEQUEO = 10
HILOS_CHEQUEO = 64

PAISES = {
    "CO": "Colombia", "MX": "México", "AR": "Argentina", "CL": "Chile", "PE": "Perú",
    "EC": "Ecuador", "VE": "Venezuela", "DO": "Rep. Dominicana", "BO": "Bolivia",
    "PY": "Paraguay", "UY": "Uruguay", "CR": "Costa Rica", "GT": "Guatemala",
    "PA": "Panamá", "PR": "Puerto Rico", "HN": "Honduras", "SV": "El Salvador",
    "NI": "Nicaragua", "CU": "Cuba", "ES": "España", "GQ": "Guinea Ecuatorial",
    "US": "EE. UU.",
}
HISPANOS = set(PAISES) - {"US"}

# Orden de los grupos en el reproductor. Los "Generalistas · País" van después de
# "Institucionales", ordenados por cantidad, y "Religión" siempre al final.
ORDEN_GRUPOS = [
    "Win+ Futbol", "Colombia", "Noticias", "Novelas y Series", "Cine", "Entretenimiento",
    "Infantil", "Deportes", "NBA y Baloncesto", "Música", "Cultura y Documentales",
    "Institucionales",
]
GRUPO_RELIGION = "Religión"

CATEGORIA_A_GRUPO = [  # se evalúa en este orden
    ({"kids", "animation"}, "Infantil"),
    ({"news", "business", "weather"}, "Noticias"),
    ({"sports"}, "Deportes"),
    ({"series"}, "Novelas y Series"),
    ({"movies", "classic"}, "Cine"),
    ({"music"}, "Música"),
    ({"documentary", "science", "education", "culture", "travel", "outdoor"}, "Cultura y Documentales"),
    ({"legislative"}, "Institucionales"),
    ({"entertainment", "comedy", "family", "lifestyle", "cooking", "auto", "woman", "relax",
      "interactive"}, "Entretenimiento"),
]

# Servidores que insertan anuncios (plataformas FAST y SSAI).
HOSTS_CON_ANUNCIOS_RE = re.compile(
    r"jmp2\.uk|pluto\.tv|plex\.tv|samsung|tubi\.(?:io|tv)|ottera|its-newid|wurl|amagi"
    r"|stitcher|dai\.google|xumo|vizio|lgchannels|rakuten|runtime|tvplus|roku|frequency"
    r"|distro\.tv|redbox|cinedigm|glewed|ssai|(?:^|[.-])ads?(?:[.-]|$)",
    re.IGNORECASE,
)

# Canales de pago: en listas gratuitas suelen ser retransmisiones sin licencia.
CANALES_PAGO_RE = re.compile(
    r"\b(?:espn\d?|fox ?sports|fox deportes|tnt(?: sports| series)?|hbo|cinemax|star ?(?:channel|\+|plus|life)"
    r"|disney|nat ?geo|national geographic|discovery|history|a&e|amc|warner|tcm|cartoon network"
    r"|nickelodeon|nick ?jr|sony|axn|syfy|e!|paramount network|comedy central|mtv(?! chontales| mas)|vh1"
    r"|universal (?:channel|tv|premiere|cinema|comedy|crime|reality)|studio universal|calle 13 universal"
    r"|golden(?: edge| premier| plus)?|cinecanal|space|i\.?sat|directv|win ?sports|win\+|bein"
    r"|dazn|tyc sports|tudn|movistar|gol ?(?:tv|play)|laliga|eurosport|sky (?:sports|cinema)"
    r"|nba ?tv|nfl network|mlb network|nhl network|golf channel|tennis channel|telemundo|univision"
    r"|unimas|galavision|telefe internacional|antena 3 internacional|tv azteca internacional)\b",
    re.IGNORECASE,
)

# Topes para que la lista principal no sature un Roku (la super lista no tiene topes).
TOPE_GENERALISTAS_POR_PAIS = 12
MIN_GENERALISTAS_GRUPO = 8
TOPES_GRUPO = {"Música": 40, GRUPO_RELIGION: 15}

NBA_RE = re.compile(r"\b(?:nba|wnba|basketball|baloncesto|basquet|básquet|fiba|g league)\b", re.I)

# Grupo "Win+ Futbol": canales de las fuentes que coinciden + los de winplus_manual.m3u.
GRUPO_WINPLUS = "Win+ Futbol"
WINPLUS_RE = re.compile(r"win\s*\+|win\s*sports|win\s*f[uú]tbol|liga\s*betplay|bucaramanga|b[uú]caros|rcn\s*nuestra", re.I)

# --- Fuentes FAST (con anuncios) ------------------------------------------------------
BUDDY = "https://raw.githubusercontent.com/BuddyChewChew/app-m3u-generator/main/playlists"
FUENTES_FAST = [  # (plataforma, url, solo_espanol)
    ("Pluto TV", f"{BUDDY}/plutotv_mx.m3u", False),
    ("Pluto TV", f"{BUDDY}/plutotv_ar.m3u", False),
    ("Pluto TV", f"{BUDDY}/plutotv_cl.m3u", False),
    ("Pluto TV", f"{BUDDY}/plutotv_es.m3u", False),
    ("Pluto TV", f"{BUDDY}/plutotv_us.m3u", True),
    ("Plex", f"{BUDDY}/plex_mx.m3u", False),
    ("Plex", f"{BUDDY}/plex_es.m3u", False),
    ("Plex", f"{BUDDY}/plex_us.m3u", True),
    ("Samsung TV Plus", f"{BUDDY}/samsungtvplus_es.m3u", False),
    ("Roku Channel", f"{BUDDY}/roku_all.m3u", True),
    ("LG Channels", "https://www.apsattv.com/colg.m3u", False),
    ("LG Channels", "https://www.apsattv.com/mxlg.m3u", False),
    ("LG Channels", "https://www.apsattv.com/arlg.m3u", False),
    ("LG Channels", "https://www.apsattv.com/cllg.m3u", False),
    ("LG Channels", "https://www.apsattv.com/pelg.m3u", False),
    ("LG Channels", "https://www.apsattv.com/eslg.m3u", False),
    ("Rakuten TV", "https://www.apsattv.com/rakuten_es.m3u", False),
    ("WhaleTV", "https://www.apsattv.com/whaletvplus_all.m3u", True),
]
EPG_FAST = [
    "https://i.mjh.nz/PlutoTV/mx.xml.gz", "https://i.mjh.nz/PlutoTV/ar.xml.gz",
    "https://i.mjh.nz/PlutoTV/cl.xml.gz", "https://i.mjh.nz/PlutoTV/es.xml.gz",
    "https://i.mjh.nz/PlutoTV/us.xml.gz", "https://i.mjh.nz/Plex/mx.xml.gz",
    "https://i.mjh.nz/Plex/es.xml.gz", "https://i.mjh.nz/Plex/us.xml.gz",
    "https://i.mjh.nz/SamsungTVPlus/es.xml.gz",
]
ESPANOL_FAST_RE = re.compile(
    r"\[ES\]|en espa[ñn]ol|\bespa[ñn]ol\b|\blatino\b|\bspanish\b|\bvix\b|\bcanela\b"
    r"|\bestrella\s?(?:tv|news|games)\b|\bazteca\b|\bnovelas?\b|\btelenovelas?\b"
    r"|\bcuriosity (?:explora|animales|motores)\b|\bcine (?:de oro|retro|romantico|amor|premiere"
    r"|adrenalina|aventura|comedia|terror|estrellatv)\b|\bcnn noticias\b|\bnoticias\b",
    re.IGNORECASE,
)
# Grupo de la fuente FAST -> nuestros grupos
GRUPO_FAST_RE = [
    (re.compile(r"infantil|kids|niñ|anim|caricatura", re.I), "Infantil"),
    (re.compile(r"noticia|news", re.I), "Noticias"),
    (re.compile(r"deport|sport", re.I), "Deportes"),
    (re.compile(r"novela|serie|drama|comedia|sitcom", re.I), "Novelas y Series"),
    (re.compile(r"cine|pel[ií]cula|movie|film", re.I), "Cine"),
    (re.compile(r"m[uú]sica|music", re.I), "Música"),
    (re.compile(r"document|ciencia|historia|naturaleza|viaje|cultura|science|nature", re.I),
     "Cultura y Documentales"),
]

# EPG de epgshare01 por país (ids propios: se emparejan por nombre)
EPGSHARE = "https://epgshare01.online/epgshare01/epg_ripper_{}.xml.gz"
EPGSHARE_PAISES = {"AR": "AR1", "CL": "CL1", "CO": "CO1", "CR": "CR1", "DO": "DO1", "EC": "EC1",
                   "ES": "ES1", "MX": "MX1", "PA": "PA1", "PE": "PE1", "SV": "SV1", "UY": "UY1"}

# --------------------------------------------------------------------------------------
# Utilidades
# --------------------------------------------------------------------------------------

_SSL = ssl.create_default_context()


def descargar(url: str, timeout: int = TIMEOUT) -> bytes | None:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=_SSL) as r:
            datos = r.read()
        return gzip.decompress(datos) if datos[:2] == b"\x1f\x8b" else datos
    except (HTTPError, URLError, TimeoutError, OSError) as exc:
        print(f"  [OMITIDA] {url} -> {exc}")
        return None


@lru_cache(maxsize=64)
def descargar_texto(url: str) -> str | None:
    datos = descargar(url)
    return datos.decode("utf-8", errors="replace") if datos is not None else None


def api(nombre: str) -> list[dict]:
    datos = descargar(f"{API}/{nombre}.json", timeout=90)
    if datos is None:
        raise SystemExit(f"No se pudo descargar {nombre}.json de iptv-org; se aborta para no "
                         "publicar listas vacías.")
    return json.loads(datos)


def clave_corta(texto: str) -> str:
    """Nombre sin palabras genéricas, para emparejar guías ('Caracol TV' ~ 'Caracol')."""
    base = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode().lower()
    base = re.sub(r"\b(?:tv|television|televisión|channel|canal|hd|sd|internacional|en vivo)\b", " ", base)
    return re.sub(r"[^a-z0-9]+", "", base)


def normalizar(texto: str) -> str:
    texto = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode().lower()
    texto = re.sub(r"\((?:\d{3,4}[pi]|[^)]*)\)|\[[^\]]*\]", " ", texto)
    texto = re.sub(r"[^a-z0-9]+", "", texto)
    return re.sub(r"(?:hd|sd|fhd|uhd)$", "", texto) or texto


def atributo(extinf: str, nombre: str) -> str:
    m = re.search(rf'{nombre}="([^"]*)"', extinf, re.I)
    return m.group(1) if m else ""


def calidad(q: str | None) -> int:
    m = re.match(r"(\d+)", q or "")
    return int(m.group(1)) if m else 0


def limpiar(texto: str) -> str:
    return texto.replace('"', "'").replace(",", " ").strip()


@dataclass
class Canal:
    id: str
    nombre: str
    url: str
    grupo: str
    pais: str = ""
    logo: str = ""
    calidad: int = 0
    tvg_id: str = ""
    etiquetas: list[str] = field(default_factory=list)
    plataforma: str = ""  # solo FAST
    estado: str = "sin chequear"

    @property
    def es_24_7(self) -> bool:
        return "Not 24/7" not in self.etiquetas


# --------------------------------------------------------------------------------------
# Chequeo de salud
# --------------------------------------------------------------------------------------

def chequear(url: str) -> str:
    """ok | geo | muerto | sin conexion"""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_CHEQUEO, context=_SSL) as r:
            r.read(2048)
            return "ok"
    except HTTPError as e:
        if e.code in (401, 403, 451):
            return "geo"
        return "muerto"
    except URLError as e:
        if isinstance(e.reason, socket.gaierror):
            return "muerto"  # el dominio ya no existe
        return "sin conexion"
    except (TimeoutError, OSError, ValueError):
        return "sin conexion"


def chequear_todos(urls: list[str]) -> dict[str, str]:
    unicas = sorted(set(urls))
    print(f"\n=== Chequeando {len(unicas)} enlaces ({HILOS_CHEQUEO} en paralelo) ===")
    with cf.ThreadPoolExecutor(HILOS_CHEQUEO) as ex:
        resultado = dict(zip(unicas, ex.map(chequear, unicas)))
    print("  ", dict(Counter(resultado.values())))
    return resultado


def sirve(estado: str, modo: str) -> bool:
    if modo == "sin-chequeo" or estado in ("ok", "geo", "sin chequear"):
        return True
    return modo == "suave" and estado == "sin conexion"


PUNTAJE_ESTADO = {"ok": 3, "sin chequear": 2, "geo": 1, "sin conexion": 0, "muerto": -1}

# --------------------------------------------------------------------------------------
# Canales sin anuncios (iptv-org)
# --------------------------------------------------------------------------------------

def grupo_para(categorias: list[str], pais: str) -> str | None:
    cats = set(categorias)
    if "shop" in cats or "xxx" in cats:
        return None
    if "religious" in cats:
        return GRUPO_RELIGION
    if pais == "CO":
        return "Colombia"
    for claves, grupo in CATEGORIA_A_GRUPO:
        if cats & claves:
            return grupo
    return f"Generalistas · {PAISES.get(pais, 'Internacional')}"


def candidatos_iptv_org() -> tuple[list[Canal], dict]:
    print("=== Descargando base de datos de iptv-org ===")
    canales = {c["id"]: c for c in api("channels")}
    feeds = {(f["channel"], f["id"]): f for f in api("feeds")}
    principal = {f["channel"]: f for f in feeds.values() if f.get("is_main")}
    bloqueados = {b["channel"] for b in api("blocklist")}
    logos: dict[str, dict] = {}
    for l in api("logos"):
        clave = l["channel"]
        previo = logos.get(clave)
        if l.get("in_use", True) and (previo is None or (l.get("feed") is None and previo.get("feed"))):
            logos[clave] = l

    stats = Counter()
    salida: list[Canal] = []
    for s in api("streams"):
        c = canales.get(s.get("channel") or "")
        if not c:
            stats["sin metadatos"] += 1
            continue
        feed = feeds.get((c["id"], s.get("feed"))) or principal.get(c["id"])
        idiomas = set(feed["languages"]) if feed else set()
        pais = c.get("country") or ""
        if "spa" not in idiomas and not (pais in HISPANOS and not idiomas):
            continue
        if c["id"] in bloqueados or c.get("is_nsfw") or c.get("closed"):
            stats["bloqueado/nsfw/cerrado"] += 1
            continue
        if s.get("user_agent") or s.get("referrer"):
            stats["requiere cabeceras (Roku no las envía)"] += 1
            continue
        nombres = " ".join([c["name"], *c.get("alt_names", [])])
        if CANALES_PAGO_RE.search(nombres):
            stats["canal de pago"] += 1
            continue
        if HOSTS_CON_ANUNCIOS_RE.search(urlparse(s["url"]).hostname or ""):
            stats["servidor con anuncios"] += 1
            continue
        grupo = grupo_para(c.get("categories", []), pais)
        if grupo is None:
            stats["teletienda"] += 1
            continue
        salida.append(Canal(
            id=c["id"], nombre=c["name"], url=s["url"].strip(), grupo=grupo, pais=pais,
            logo=(logos.get(c["id"]) or {}).get("url", ""), calidad=calidad(s.get("quality")),
            tvg_id=c["id"], etiquetas=list(s.get("labels") or []),
        ))
    print(f"  Candidatos en español: {len(salida)}  | descartados: {dict(stats)}")
    return salida, canales


def mejor_por_canal(candidatos: list[Canal], modo: str) -> list[Canal]:
    por_id: dict[str, list[Canal]] = defaultdict(list)
    for c in candidatos:
        if sirve(c.estado, modo):
            por_id[c.id].append(c)

    def puntaje(c: Canal):
        return (PUNTAJE_ESTADO[c.estado], c.url.startswith("https"), c.es_24_7, c.calidad)

    elegidos = [max(v, key=puntaje) for v in por_id.values()]
    # Segundo filtro: mismo nombre normalizado y mismo país = mismo canal con otro id
    vistos: dict[tuple, Canal] = {}
    for c in sorted(elegidos, key=puntaje, reverse=True):
        vistos.setdefault((normalizar(c.nombre), c.pais), c)
    return list(vistos.values())


# --------------------------------------------------------------------------------------
# Canales FAST (con anuncios)
# --------------------------------------------------------------------------------------

def parsear_m3u(texto: str) -> list[tuple[str, str]]:
    pares, extinf = [], None
    for linea in texto.splitlines():
        linea = linea.strip()
        if linea.startswith("#EXTINF"):
            extinf = linea
        elif linea and not linea.startswith("#") and extinf:
            if re.match(r"^https?://\S+$", linea, re.I):
                pares.append((extinf, linea))
            extinf = None
    return pares


def grupo_fast(grupo_origen: str, nombre: str) -> str:
    for patron, grupo in GRUPO_FAST_RE:
        if patron.search(grupo_origen) or patron.search(nombre):
            return grupo
    return "Entretenimiento"


def candidatos_fast() -> list[Canal]:
    print("\n=== Fuentes FAST (con anuncios) ===")
    salida, vistos = [], set()
    for plataforma, url, solo_espanol in FUENTES_FAST:
        texto = descargar_texto(url)
        if not texto:
            continue
        n = 0
        for extinf, stream in parsear_m3u(texto):
            nombre = extinf.rsplit(",", 1)[-1].strip()
            buscar = f"{nombre} {atributo(extinf, 'group-title')} {atributo(extinf, 'tvg-name')}"
            if solo_espanol and not (ESPANOL_FAST_RE.search(buscar) or NBA_RE.search(nombre)):
                continue
            if CANALES_PAGO_RE.search(nombre):
                continue
            clave = normalizar(nombre)
            if not clave or clave in vistos:
                continue
            vistos.add(clave)
            salida.append(Canal(
                id=f"fast-{plataforma}-{clave}", nombre=nombre, url=stream,
                grupo=grupo_fast(atributo(extinf, "group-title"), nombre),
                logo=atributo(extinf, "tvg-logo"), tvg_id=atributo(extinf, "tvg-id"),
                plataforma=plataforma,
            ))
            n += 1
        print(f"  [OK] {plataforma} ({url.rsplit('/', 1)[-1]}): +{n}")
    return salida


# --------------------------------------------------------------------------------------
# Grupo Win+ Futbol
# --------------------------------------------------------------------------------------

def cargar_winplus_manual(archivo: Path) -> list[Canal]:
    """Canales de winplus_manual.m3u (opcional). Solo entran entradas con URL http(s) válida."""
    if not archivo.exists():
        return []
    salida = []
    for extinf, url in parsear_m3u(archivo.read_text(encoding="utf-8", errors="replace")):
        nombre = extinf.rsplit(",", 1)[-1].strip()
        if nombre:
            salida.append(Canal(id=f"winplus-{len(salida)}", nombre=nombre, url=url,
                                grupo=GRUPO_WINPLUS, logo=atributo(extinf, "tvg-logo"),
                                tvg_id=atributo(extinf, "tvg-id")))
    print(f"  winplus_manual.m3u: {len(salida)} canales válidos")
    return salida


def con_winplus(canales: list[Canal], manuales: list[Canal]) -> list[Canal]:
    """Pone al inicio el grupo Win+ Futbol (manuales + coincidencias copiadas), sin URLs repetidas."""
    coinciden = [c for c in canales if WINPLUS_RE.search(f"{c.nombre} {c.grupo}")]
    vistos: set[str] = set()
    win = []
    for c in manuales + coinciden:
        if c.url not in vistos:
            vistos.add(c.url)
            win.append(replace(c, grupo=GRUPO_WINPLUS))
    return win + canales


# --------------------------------------------------------------------------------------
# EPG
# --------------------------------------------------------------------------------------

def cargar_xmltv(url: str) -> ET.Element | None:
    datos = descargar(url, timeout=90)
    if datos is None:
        return None
    try:
        return ET.fromstring(datos)
    except ET.ParseError as exc:
        print(f"  [OMITIDA] {url} -> {exc}")
        return None


def escribir_xmltv(raices: list[ET.Element], ids: set[str], archivo: Path) -> int:
    nuevo = ET.Element("tv", {"generator-info-name": "roku-iptv-listas"})
    canales_xml, programas = set(), []
    for raiz in raices:
        for elem in raiz:
            if elem.tag == "channel" and elem.get("id") in ids and elem.get("id") not in canales_xml:
                canales_xml.add(elem.get("id"))
                nuevo.append(elem)
            elif elem.tag == "programme" and elem.get("channel") in ids:
                programas.append(elem)
    for p in programas:
        if p.get("channel") in canales_xml:
            nuevo.append(p)
    ET.ElementTree(nuevo).write(archivo, encoding="utf-8", xml_declaration=True)
    print(f"--> {archivo.name}: {len(canales_xml)} canales con guía.")
    return len(canales_xml)


def asignar_epg(canales: list[Canal], meta: dict, archivo: Path) -> int:
    print("\n=== Guía de programación (epgshare01) ===")
    paises = {c.pais for c in canales if c.pais in EPGSHARE_PAISES}
    raices, indice = [], {}
    for pais in sorted(paises):
        raiz = cargar_xmltv(EPGSHARE.format(EPGSHARE_PAISES[pais]))
        if raiz is None:
            continue
        raices.append(raiz)
        for ch in raiz.iter("channel"):
            cid = ch.get("id", "")
            nombres = [d.text or "" for d in ch.findall("display-name")] + [cid.rsplit(".", 1)[0]]
            for n in nombres:
                indice.setdefault((pais, normalizar(n)), cid)
                if clave_corta(n):
                    indice.setdefault((pais, "~" + clave_corta(n)), cid)
    usados = set()
    for c in canales:
        info = meta.get(c.id, {})
        nombres = [c.nombre, *info.get("alt_names", [])]
        claves = [normalizar(n) for n in nombres] + ["~" + clave_corta(n) for n in nombres if clave_corta(n)]
        for clave in claves:
            cid = indice.get((c.pais, clave))
            if cid:
                c.tvg_id = cid
                usados.add(cid)
                break
    return escribir_xmltv(raices, usados, archivo)


def curar(canales: list[Canal]) -> list[Canal]:
    """Lista principal: solo 24/7, y con topes en los grupos más grandes y menos útiles."""
    def prioridad(c: Canal):
        return (c.estado == "ok", c.tvg_id != c.id, bool(c.logo), c.calidad, c.url.startswith("https"))

    por_grupo: dict[str, list[Canal]] = defaultdict(list)
    for c in canales:
        if c.es_24_7:
            por_grupo[c.grupo].append(c)
    salida = []
    for grupo, lista in por_grupo.items():
        tope = TOPES_GRUPO.get(grupo)
        if tope is None and grupo.startswith("Generalistas"):
            tope = TOPE_GENERALISTAS_POR_PAIS
        lista.sort(key=prioridad, reverse=True)
        salida += lista[:tope] if tope else lista
    return ordenar(salida)


# --------------------------------------------------------------------------------------
# Salidas
# --------------------------------------------------------------------------------------

def orden_grupos(canales: list[Canal]) -> list[str]:
    conteo = Counter(c.grupo for c in canales)
    generalistas = sorted((g for g in conteo if g.startswith("Generalistas")), key=lambda g: -conteo[g])
    extra = sorted(g for g in conteo if g not in ORDEN_GRUPOS and g not in generalistas
                   and g != GRUPO_RELIGION)
    orden = [g for g in ORDEN_GRUPOS if g in conteo] + generalistas + extra
    return orden + ([GRUPO_RELIGION] if GRUPO_RELIGION in conteo else [])


def ordenar(canales: list[Canal]) -> list[Canal]:
    pos = {g: i for i, g in enumerate(orden_grupos(canales))}
    return sorted(canales, key=lambda c: (pos[c.grupo], normalizar(c.nombre)))


def escribir_m3u(archivo: Path, canales: list[Canal], epg: str) -> None:
    lineas = [f'#EXTM3U x-tvg-url="{epg}" url-tvg="{epg}"']
    for c in canales:
        lineas.append(
            f'#EXTINF:-1 tvg-id="{limpiar(c.tvg_id)}" tvg-name="{limpiar(c.nombre)}" '
            f'tvg-logo="{c.logo}" group-title="{c.grupo}",{c.nombre}'
        )
        lineas.append(c.url)
    archivo.write_text("\n".join(lineas) + "\n", encoding="utf-8", newline="\n")
    print(f"--> {archivo.name}: {len(canales)} canales en {len({c.grupo for c in canales})} grupos.")


def id_stremio(c: Canal) -> str:
    return "tvlat_" + re.sub(r"[^A-Za-z0-9.@_-]", "_", c.id)


def escribir_stremio(carpeta: Path, secciones: list[tuple[str, list[Canal]]]) -> None:
    """Addon estático: funciona servido desde raw.githubusercontent.com o GitHub Pages."""
    if carpeta.exists():
        shutil.rmtree(carpeta)
    for sub in ("catalog/tv", "meta/tv", "stream/tv"):
        (carpeta / sub).mkdir(parents=True)

    catalogos = []
    for prefijo, canales in secciones:
        for grupo in orden_grupos(canales):
            cat_id = re.sub(r"[^a-z0-9]+", "-", normalizar_slug(f"{prefijo}{grupo}")).strip("-")
            nombre = f"{grupo}{' (con anuncios)' if prefijo else ''}"
            catalogos.append({"type": "tv", "id": cat_id, "name": nombre})
            metas = []
            for c in ordenar([x for x in canales if x.grupo == grupo]):
                sid = id_stremio(c)
                desc = " · ".join(x for x in [PAISES.get(c.pais, ""), c.plataforma, c.grupo] if x)
                meta = {"id": sid, "type": "tv", "name": c.nombre, "poster": c.logo or None,
                        "posterShape": "landscape", "logo": c.logo or None, "description": desc,
                        "genres": [c.grupo]}
                metas.append({k: v for k, v in meta.items() if v})
                escribir_json(carpeta / "meta/tv" / f"{sid}.json", {"meta": metas[-1]})
                hints = {"notWebReady": True} if c.url.startswith("http://") else {}
                stream = {"url": c.url, "name": c.plataforma or "TV en vivo", "title": c.nombre}
                if hints:
                    stream["behaviorHints"] = hints
                escribir_json(carpeta / "stream/tv" / f"{sid}.json", {"streams": [stream]})
            escribir_json(carpeta / "catalog/tv" / f"{cat_id}.json", {"metas": metas})

    manifest = {
        "id": "co.andrescarvajal.tvlatino",
        "version": "2.0.0",
        "name": "TV Latino en Vivo",
        "description": "Canales gratuitos en español, ordenados por grupos. Generado por "
                       "roku-iptv-listas cada 12 horas.",
        "resources": ["catalog", "meta", "stream"],
        "types": ["tv"],
        "idPrefixes": ["tvlat_"],
        "catalogs": catalogos,
        "behaviorHints": {"configurable": False},
    }
    escribir_json(carpeta / "manifest.json", manifest)
    print(f"--> stremio/: {len(catalogos)} catálogos.")


def normalizar_slug(texto: str) -> str:
    return unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode().lower()


def escribir_json(ruta: Path, datos: dict) -> None:
    ruta.write_text(json.dumps(datos, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def escribir_reporte(archivo: Path, listas: dict[str, list[Canal]], estados: Counter,
                     guias: dict[str, int]) -> None:
    lineas = ["# Reporte de la última generación", "",
              "| Lista | Canales | Grupos |", "|---|---:|---:|"]
    for nombre, canales in listas.items():
        lineas.append(f"| `{nombre}` | {len(canales)} | {len({c.grupo for c in canales})} |")
    lineas += ["", "**Guía:** " + ", ".join(f"`{k}` {v} canales" for k, v in guias.items()), "",
               "**Chequeo de enlaces:** " + ", ".join(f"{k}: {v}" for k, v in estados.items()), "",
               "## Canales por grupo (roku_espanol.m3u)", "", "| Grupo | Canales |", "|---|---:|"]
    principal = listas["roku_espanol.m3u"]
    conteo = Counter(c.grupo for c in principal)
    for g in orden_grupos(principal):
        lineas.append(f"| {g} | {conteo[g]} |")
    archivo.write_text("\n".join(lineas) + "\n", encoding="utf-8", newline="\n")


# --------------------------------------------------------------------------------------
# Principal
# --------------------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser()
    grupo = parser.add_mutually_exclusive_group()
    grupo.add_argument("--suave", action="store_true",
                       help="conserva enlaces que fallan solo por conexión (útil fuera de Actions)")
    grupo.add_argument("--sin-chequeo", action="store_true")
    args = parser.parse_args()
    modo = "sin-chequeo" if args.sin_chequeo else "suave" if args.suave else "estricto"
    raiz = Path(__file__).resolve().parent

    libres, meta = candidatos_iptv_org()
    fast = candidatos_fast()

    if modo != "sin-chequeo":
        estados = chequear_todos([c.url for c in libres + fast])
        for c in libres + fast:
            c.estado = estados[c.url]
    conteo_estados = Counter(c.estado for c in libres + fast)

    libres = mejor_por_canal(libres, modo)
    # Países con muy pocos canales generalistas se juntan en un solo grupo
    conteo = Counter(c.grupo for c in libres)
    for c in libres:
        if c.grupo.startswith("Generalistas") and conteo[c.grupo] < MIN_GENERALISTAS_GRUPO:
            c.grupo = "Generalistas · Otros países"
    fast = [c for c in fast if sirve(c.estado, modo)]
    manuales = cargar_winplus_manual(raiz / "winplus_manual.m3u")

    super_lista = ordenar(libres)
    fast = ordenar(fast)
    guias = {"epg.xml": asignar_epg(super_lista, meta, raiz / "epg.xml")}
    principal = curar(super_lista)
    print("\n=== Guía FAST (i.mjh.nz) ===")
    raices_fast = [r for r in (cargar_xmltv(u) for u in EPG_FAST) if r is not None]
    guias["epg_fast.xml"] = escribir_xmltv(raices_fast, {c.tvg_id for c in fast if c.tvg_id},
                                           raiz / "epg_fast.xml")

    nba = [c for c in principal + fast if NBA_RE.search(c.nombre)]
    deportes = (
        [Canal(**{**c.__dict__, "grupo": "NBA y Baloncesto"}) for c in nba]
        + [c for c in principal if c.grupo == "Deportes" and c not in nba]
        + [Canal(**{**c.__dict__, "grupo": "Deportes (con anuncios)"})
           for c in fast if c.grupo == "Deportes" and c not in nba]
    )

    print()
    epg, epg_fast = f"{REPO_RAW}/epg.xml", f"{REPO_RAW}/epg_fast.xml"
    principal_w = con_winplus(principal, manuales)
    super_w = con_winplus(super_lista, manuales)
    fast_w = con_winplus(fast, [])
    print(f"--> {GRUPO_WINPLUS}: {sum(c.grupo == GRUPO_WINPLUS for c in principal_w)} canales en "
          f"roku_espanol.m3u ({len(manuales)} manuales), "
          f"{sum(c.grupo == GRUPO_WINPLUS for c in super_w)} en super_lista.m3u, "
          f"{sum(c.grupo == GRUPO_WINPLUS for c in fast_w)} en fast_latino.m3u")
    escribir_m3u(raiz / "roku_espanol.m3u", principal_w, epg)
    escribir_m3u(raiz / "super_lista.m3u", super_w, epg)
    escribir_m3u(raiz / "fast_latino.m3u", fast_w, epg_fast)
    escribir_m3u(raiz / "nba_deportes.m3u", deportes, epg)
    solo_win = [c for c in con_winplus(super_lista + fast, manuales) if c.grupo == GRUPO_WINPLUS]
    nba_cat = [Canal(**{**c.__dict__, "grupo": "NBA y Baloncesto"}) for c in nba]
    escribir_m3u(raiz / "winplus_futbol.m3u", solo_win, epg)
    escribir_stremio(raiz / "stremio", [("", solo_win + nba_cat + principal), ("fast-", fast)])
    escribir_reporte(raiz / "reporte.md", {
        "roku_espanol.m3u": principal_w, "super_lista.m3u": super_w,
        "fast_latino.m3u": fast_w, "nba_deportes.m3u": deportes,
    }, conteo_estados, guias)


if __name__ == "__main__":
    main()
