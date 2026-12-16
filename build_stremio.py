#!/usr/bin/env python3
"""Crea docs/ como addon estático de Stremio (GitHub Pages) con el grupo "Win+ Futbol".

Lee winplus_futbol.m3u (generada por build_m3u.py) y winplus_manual.m3u si existe. Varios enlaces del mismo canal quedan en
un solo item con una señal por enlace. Solo librería estándar.

    python build_stremio.py
"""

from __future__ import annotations

import json
import re
import shutil
import unicodedata
from pathlib import Path

GRUPO = "Win+ Futbol"
RAIZ = Path(__file__).resolve().parent


def slug(texto: str) -> str:
    ascii_ = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", ascii_).strip("-")


def atributo(extinf: str, nombre: str) -> str:
    m = re.search(rf'{nombre}="([^"]*)"', extinf, re.I)
    return m.group(1) if m else ""


def canales_winplus(m3u: Path, canales: dict[str, dict]) -> dict[str, dict]:
    """Suma a canales (slug -> {nombre, logo, urls[]}) las entradas http(s) de m3u, sin URLs repetidas."""
    extinf = None
    for linea in m3u.read_text(encoding="utf-8", errors="replace").splitlines():
        linea = linea.strip()
        if linea.startswith("#EXTINF"):
            extinf = linea
        elif linea and not linea.startswith("#") and extinf:
            nombre = extinf.rsplit(",", 1)[-1].strip()
            clave = slug(nombre)
            if clave and re.match(r"^https?://\S+$", linea, re.I):
                c = canales.setdefault(clave, {"nombre": nombre, "logo": "", "urls": []})
                c["logo"] = c["logo"] or atributo(extinf, "tvg-logo")
                if linea not in c["urls"]:
                    c["urls"].append(linea)
            extinf = None
    return canales


def escribir_json(ruta: Path, datos: dict) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(json.dumps(datos, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def main() -> None:
    docs = RAIZ / "docs"
    canales: dict[str, dict] = {}
    for nombre in ("winplus_futbol.m3u", "winplus_manual.m3u"):
        if (RAIZ / nombre).exists():
            canales_winplus(RAIZ / nombre, canales)

    for sub in ("catalog", "meta", "stream"):  # solo nuestras carpetas; docs/ puede tener más cosas
        shutil.rmtree(docs / sub, ignore_errors=True)
    docs.mkdir(exist_ok=True)
    (docs / ".nojekyll").write_text("", encoding="utf-8")

    metas = []
    for clave, c in sorted(canales.items(), key=lambda kv: kv[0]):
        sid = f"wp-{clave}"
        meta = {"id": sid, "type": "tv", "name": c["nombre"], "posterShape": "landscape",
                "description": f"{GRUPO} · {len(c['urls'])} señal(es)", "genres": [GRUPO]}
        if c["logo"]:
            meta["poster"] = meta["logo"] = c["logo"]
        metas.append(meta)
        escribir_json(docs / "meta/tv" / f"{sid}.json", {"meta": meta})
        streams = []
        for i, url in enumerate(c["urls"], 1):
            s = {"url": url, "name": f"Señal {i}", "title": f"{c['nombre']} · Señal {i}"}
            if url.startswith("http://"):
                s["behaviorHints"] = {"notWebReady": True}
            streams.append(s)
        escribir_json(docs / "stream/tv" / f"{sid}.json", {"streams": streams})
    escribir_json(docs / "catalog/tv/winplus_co.json", {"metas": metas})

    escribir_json(docs / "manifest.json", {
        "id": "co.andrescarvajal.winplus",
        "version": "1.0.0",
        "name": GRUPO,
        "description": "Canales del grupo Win+ Futbol (fútbol colombiano). Generado por roku-iptv-listas.",
        "resources": ["catalog", "meta", "stream"],
        "types": ["tv"],
        "idPrefixes": ["wp-"],
        "catalogs": [{"type": "tv", "id": "winplus_co", "name": GRUPO}],
        "behaviorHints": {"configurable": False},
    })
    print(f"--> docs/: {len(canales)} canales, {sum(len(c['urls']) for c in canales.values())} señales.")
    if not canales:
        print("AVISO: 0 canales Win+ Futbol; catálogo vacío. Pega enlaces en winplus_manual.m3u.")


if __name__ == "__main__":
    main()
