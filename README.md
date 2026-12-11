# roku-iptv-listas

Listas de TV en vivo **gratuitas y en español**, ordenadas por grupos, para Roku (Kwick Player), Stremio y Nuvio.
Una GitHub Action las regenera cada 12 horas, revisa que cada enlace responda y deja el resumen en `reporte.md`.

## Listas

| Lista | Para qué | Anuncios insertados |
|---|---|---|
| `roku_espanol.m3u` | **Principal.** Unos 750 canales 24/7, curados para que el Roku no se ponga lento. | No |
| `super_lista.m3u` | Todo lo que pasó los filtros, incluidos canales que no transmiten 24/7. | No |
| `fast_latino.m3u` | Pluto TV, Plex, Samsung TV Plus, LG Channels, Rakuten y otros en español. | **Sí** |
| `nba_deportes.m3u` | NBA y baloncesto primero, luego deportes sin anuncios y deportes FAST. | Mixto |

"Sin anuncios insertados" significa que la lista no usa servidores que meten publicidad propia (FAST/SSAI).
Los canales siguen pasando sus comerciales normales, como en la TV abierta.

### URLs para Kwick Player (`kwickplayer.tv/link`)

- Principal: `https://raw.githubusercontent.com/AndresCarvajal04/roku-iptv-listas/main/roku_espanol.m3u`
- Super lista: `https://raw.githubusercontent.com/AndresCarvajal04/roku-iptv-listas/main/super_lista.m3u`
- FAST con anuncios: `https://raw.githubusercontent.com/AndresCarvajal04/roku-iptv-listas/main/fast_latino.m3u`
- Deportes: `https://raw.githubusercontent.com/AndresCarvajal04/roku-iptv-listas/main/nba_deportes.m3u`

Guías (EPG): `epg.xml` para las listas sin anuncios y `epg_fast.xml` para la lista FAST. Cada lista ya trae su guía en la cabecera.

## Grupos

Colombia · Noticias · Novelas y Series · Cine · Entretenimiento · Infantil · Deportes · Música ·
Cultura y Documentales · Institucionales · Generalistas por país · Religión (al final).

## Addon para Stremio y Nuvio

Los mismos canales, con un catálogo por grupo. En Stremio: **Addons → pegar URL**. En Nuvio: **Ajustes → Addons → Añadir addon**.

```
https://raw.githubusercontent.com/AndresCarvajal04/roku-iptv-listas/main/stremio/manifest.json
```

## Filtros que aplica `build_m3u.py`

- Fuente: base de datos de [iptv-org](https://github.com/iptv-org/iptv) (canal, país, categoría, idioma, logo).
- Solo canales en español o de países hispanohablantes.
- Fuera: canales bloqueados por iptv-org por reclamos de derechos, NSFW, cerrados y teletienda.
- Fuera: canales de pago (ESPN, HBO, Fox Sports, Movistar…), que en listas gratuitas suelen ser retransmisiones sin licencia.
- Un solo enlace por canal (el que responde, con HTTPS y mejor resolución).
- Los enlaces muertos (404, dominio inexistente, sin respuesta) se descartan en cada ejecución.

Para ajustar: `TOPE_GENERALISTAS_POR_PAIS`, `TOPES_GRUPO`, `ORDEN_GRUPOS` y `CANALES_PAGO_RE` al inicio del script.

```
python build_m3u.py            # modo estricto (el que usa la Action)
python build_m3u.py --suave    # conserva enlaces que solo fallan por conexión
```
