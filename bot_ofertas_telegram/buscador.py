# -*- coding: utf-8 -*-
"""
Buscador de ofertas.

Fuentes:
  1) Feeds RSS públicos de chollos (Chollometro, etc. — ver config.RSS_FEEDS).
  2) Archivo local `cola_ofertas.json` con ofertas manuales pegadas a mano.

Formato de cada oferta manual en cola_ofertas.json:
  {
    "titulo": "Auriculares Bluetooth X",
    "precio_anterior": 59.99,
    "precio_oferta": 29.99,
    "cupon": "OFERTA10",
    "imagen_url": "https://.../foto.jpg",
    "enlace": "https://www.amazon.es/dp/B0XXXX"
  }
Solo `titulo` y `enlace` son obligatorios; el resto puede omitirse o ir a null.
"""

import hashlib
import json
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from html import unescape
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener, urlopen

import config


@dataclass
class Oferta:
    titulo: str
    enlace: str
    precio_anterior: float | None = None
    precio_oferta: float | None = None
    cupon: str | None = None
    imagen_url: str | None = None
    fuente: str = "manual"
    id: str = field(default="")

    def __post_init__(self):
        if not self.id:
            # ID estable e independiente del tipo de enlace (feed, visit o manual):
            # por ASIN de Amazon si se puede extraer; si no, hash del enlace.
            m = re.search(r"/(?:dp|gp/product)/([A-Z0-9]{10})", self.enlace or "", re.IGNORECASE)
            if m and "amazon" in (self.enlace or "").lower():
                self.id = "asin:" + m.group(1).upper()
            else:
                self.id = hashlib.sha1(self.enlace.encode("utf-8")).hexdigest()[:16]
        self.titulo = (self.titulo or "").strip()
        self.enlace = (self.enlace or "").strip()


# ---------------------------------------------------------------------------
# Utilidades de precios / HTML
# ---------------------------------------------------------------------------
PRECIO_RE = re.compile(r"(\d{1,3}(?:[.\s]\d{3})*(?:,\d{2}|\.\d{2})|\d+(?:[.,]\d{1,2})?)\s*(?:€|eur)", re.IGNORECASE)
IMG_RE = re.compile(r'<img[^>]+src=["\']([^"\']+)["\']', re.IGNORECASE)


def _a_float(valor) -> float | None:
    if valor is None or valor == "":
        return None
    if isinstance(valor, (int, float)):
        return float(valor)
    texto = str(valor).replace("€", "").strip().replace(".", "").replace(",", ".")
    # Ojo: "1.299,00" -> "1299.00" con la línea anterior; "29.99" -> "2999" NO.
    # Por eso si el original solo tenía punto decimal lo restauramos:
    original = str(valor)
    if re.fullmatch(r"\d+\.\d{1,2}", original.strip()):
        texto = original.strip()
    try:
        return float(texto)
    except ValueError:
        return None


def extraer_precios_del_titulo(titulo: str) -> tuple[float | None, float | None]:
    """Chollometro pone el precio en el título: 'Producto - 29,99€ en Amazon'."""
    encontrados = PRECIO_RE.findall(titulo or "")
    precios = [_a_float(p) for p in encontrados]
    precios = [p for p in precios if p is not None]
    if not precios:
        return None, None
    if len(precios) == 1:
        return None, precios[0]
    return precios[0], precios[1]


def _extraer_imagen_html(html: str) -> str | None:
    m = IMG_RE.search(html or "")
    return unescape(m.group(1)) if m else None


def _texto_limpio(html: str) -> str:
    return re.sub(r"<[^>]+>", " ", unescape(html or "")).strip()


# ---------------------------------------------------------------------------
# Fuente 1: cola manual (cola_ofertas.json)
# ---------------------------------------------------------------------------
def leer_cola_manual(path: str | None = None) -> list[Oferta]:
    ruta = Path(path or config.COLA_OFERTAS_PATH)
    if not ruta.exists():
        return []
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as e:
        print(f"⚠️  No se pudo leer {ruta}: {e}")
        return []
    if isinstance(datos, dict):  # por si pegas un solo objeto suelto
        datos = [datos]

    ofertas: list[Oferta] = []
    for item in datos:
        if not isinstance(item, dict) or not item.get("enlace") or not item.get("titulo"):
            continue
        ofertas.append(
            Oferta(
                titulo=str(item["titulo"]),
                enlace=str(item["enlace"]),
                precio_anterior=_a_float(item.get("precio_anterior")),
                precio_oferta=_a_float(item.get("precio_oferta")),
                cupon=(str(item["cupon"]) if item.get("cupon") else None),
                imagen_url=item.get("imagen_url") or None,
                fuente=item.get("fuente", "manual"),
            )
        )
    return ofertas


def quitar_de_cola(ofertas_publicadas: list[Oferta], path: str | None = None) -> None:
    """Saca de cola_ofertas.json las ofertas manuales que ya se han publicado."""
    ruta = Path(path or config.COLA_OFERTAS_PATH)
    if not ruta.exists() or not ofertas_publicadas:
        return
    ids = {o.id for o in ofertas_publicadas}
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return
    if not isinstance(datos, list):
        return
    restantes = [
        d for d in datos
        if isinstance(d, dict) and d.get("enlace")
        and hashlib.sha1(str(d["enlace"]).strip().encode("utf-8")).hexdigest()[:16] not in ids
    ]
    ruta.write_text(json.dumps(restantes, ensure_ascii=False, indent=2), encoding="utf-8")


# ---------------------------------------------------------------------------
# Fuente 2: feeds RSS (Chollometro, etc.)
# ---------------------------------------------------------------------------
def _descargar(url: str) -> bytes:
    req = Request(url, headers={"User-Agent": "Mozilla/5.0 (bot-ofertas-telegram)"})
    with urlopen(req, timeout=20) as r:
        return r.read()


# ---------------------------------------------------------------------------
# Filtro estricto Amazon: solo se aceptan enlaces directos a estos dominios.
# Todo lo demas (otras tiendas, o items de feed sin enlace directo a Amazon
# extraible de su HTML) se descarta y nunca llega a publicarse.
# ---------------------------------------------------------------------------
DOMINIOS_AMAZON_PERMITIDOS = ("amazon.es", "amazon.fr", "amazon.it", "amzn.to")
_HREF_RE = re.compile(r"""href\s*=\s*["'](https?://[^"']+)["']""", re.IGNORECASE)
_URL_RE = re.compile(r"https?://[^\s\"'<>]+")


def _host(url: str) -> str:
    try:
        return (urlparse(url).hostname or "").lower().removeprefix("www.")
    except Exception:
        return ""


def es_dominio_amazon_permitido(url: str) -> bool:
    host = _host(url)
    return any(host == d or host.endswith("." + d) for d in DOMINIOS_AMAZON_PERMITIDOS)


def extraer_enlace_amazon(texto_html: str) -> str | None:
    """Primer href (o URL suelta) a un dominio Amazon permitido en el HTML."""
    if not texto_html:
        return None
    for m in _HREF_RE.finditer(texto_html):
        candidata = unescape(m.group(1)).strip()
        if es_dominio_amazon_permitido(candidata):
            return candidata
    for m in _URL_RE.finditer(texto_html):
        candidata = unescape(m.group(0)).strip().rstrip(").,;")
        if es_dominio_amazon_permitido(candidata):
            return candidata
    return None


class _SinRedireccion(HTTPRedirectHandler):
    """No seguir redirecciones: queremos ver la cabecera Location del 302."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D102
        return None


def _extraer_id_hilo(enlace: str) -> str | None:
    """ID numerico del hilo al final del slug: .../ofertas/<slug>-2117014."""
    try:
        ruta = urlparse(enlace).path
    except Exception:
        return None
    m = re.search(r"-(\d+)$", ruta.rstrip("/"))
    return m.group(1) if m else None


def resolver_enlace_visit(enlace_feed: str) -> str | None:
    """
    Endpoint interno de Pepper/Chollometro: GET /visit/threadmain/<id>
    responde 302 a path.chollometro.com/pepper-es/redirect?url=<merchant...>.
    Extraemos el parametro `url` (enlace directo del merchant) sin seguir
    hasta la tienda. Devuelve None si no hay ID o el endpoint falla.
    """
    thread_id = _extraer_id_hilo(enlace_feed)
    if not thread_id:
        return None
    opener = build_opener(_SinRedireccion())
    for tipo in ("threadmain", "thread"):
        url_visit = f"https://www.chollometro.com/visit/{tipo}/{thread_id}"
        req = Request(url_visit, headers={"User-Agent": "Mozilla/5.0 (bot-ofertas-telegram)"})
        try:
            with opener.open(req, timeout=15) as r:
                loc = r.headers.get("Location") or r.geturl()
        except HTTPError as e:
            loc = e.headers.get("Location") if e.headers else None
        except Exception:
            continue
        if not loc:
            continue
        params = parse_qs(urlparse(loc).query)
        if params.get("url"):
            return unescape(params["url"][0])
        if es_dominio_amazon_permitido(loc):
            return loc
    return None


def obtener_enlace_directo(enlace_feed: str, texto_html: str) -> str | None:
    """
    Enlace directo a Amazon de una oferta del feed, por orden:
    1) href a Amazon permitido en el HTML del item;
    2) endpoint /visit de Pepper usando el ID del hilo.
    Solo devuelve URLs de dominios permitidos; None si no se puede extraer.
    """
    directo = extraer_enlace_amazon(texto_html)
    if directo:
        return directo
    resuelto = resolver_enlace_visit(enlace_feed)
    if resuelto and es_dominio_amazon_permitido(resuelto):
        return resuelto
    return None


_ASIN_RE = re.compile(r"/(?:dp|gp/product)/([A-Z0-9]{10})", re.IGNORECASE)
_DEL_RE = re.compile(r"<del[^>]*>(.*?)</del>", re.S | re.IGNORECASE)


def id_canonico(enlace_directo: str, thread_id: str | None = None) -> str:
    """
    ID estable de una oferta publicada: el ASIN de Amazon si el enlace
    directo lo trae; si no, el ID del hilo de Chollometro; si no, '' (y
    Oferta.__post_init__ calculara el hash del enlace).
    """
    m = _ASIN_RE.search(enlace_directo or "")
    if m:
        return "asin:" + m.group(1).upper()
    if thread_id:
        return f"hilo:{thread_id}"
    return ""


def extraer_precio_anterior(texto_html: str) -> float | None:
    """Precio tachado (<del>..</del>) del HTML, para calcular el descuento."""
    if not texto_html:
        return None
    m = _DEL_RE.search(texto_html)
    if not m:
        return None
    precios = PRECIO_RE.findall(_texto_limpio(m.group(1)))
    return _a_float(precios[0]) if precios else None


def _leer_feed_con_feedparser(url_feed: str) -> list[Oferta]:
    import feedparser  # import perezoso: el bot funciona sin la librería

    parsed = feedparser.parse(url_feed)
    ofertas: list[Oferta] = []
    for entry in parsed.entries:
        enlace = entry.get("link", "")
        titulo = entry.get("title", "")
        if not enlace or not titulo:
            continue
        resumen_html = entry.get("summary", "") or entry.get("description", "")
        # HTML completo del item (content:encoded si existe) para buscar el
        # enlace directo a Amazon; el enlace del feed apunta a Chollometro.
        html_completo = resumen_html
        for bloque in entry.get("content", []) or []:
            if isinstance(bloque, dict) and bloque.get("value"):
                html_completo += "\n" + bloque["value"]
        hilo_id = _extraer_id_hilo(enlace)
        enlace_directo = obtener_enlace_directo(enlace, html_completo)
        if enlace_directo:
            enlace = enlace_directo
        elif not es_dominio_amazon_permitido(enlace):
            continue  # sin enlace directo a Amazon extraible: descartar
        imagen = _extraer_imagen_html(resumen_html)
        if not imagen and entry.get("media_content"):
            imagen = entry["media_content"][0].get("url")
        if not imagen and entry.get("enclosures"):
            imagen = entry["enclosures"][0].get("href")
        precio_anterior, precio_oferta = extraer_precios_del_titulo(titulo)
        # Chollometro a veces trae el precio solo en la descripción
        if precio_oferta is None:
            _, precio_oferta = extraer_precios_del_titulo(_texto_limpio(resumen_html))
        if precio_anterior is None:
            precio_anterior = extraer_precio_anterior(html_completo)
        ofertas.append(
            Oferta(
                titulo=unescape(titulo),
                enlace=enlace,
                precio_anterior=precio_anterior,
                precio_oferta=precio_oferta,
                imagen_url=imagen,
                fuente=url_feed,
                id=id_canonico(enlace, hilo_id),
            )
        )
    return ofertas


def _leer_feed_stdlib(url_feed: str) -> list[Oferta]:
    """Fallback sin dependencias: parsea el RSS con xml.etree."""
    raiz = ET.fromstring(_descargar(url_feed))
    ofertas: list[Oferta] = []
    for item in raiz.iter("item"):
        def txt(tag):
            el = item.find(tag)
            return (el.text or "").strip() if el is not None and el.text else ""

        enlace = txt("link") or txt("guid")
        titulo = txt("title")
        if not enlace or not titulo:
            continue
        descripcion = txt("description")
        # content:encoded (namespace) trae el HTML completo con el enlace a Amazon
        html_completo = descripcion
        for el in item.iter():
            if el.tag.endswith("encoded") and el.text:
                html_completo += "\n" + el.text
        hilo_id = _extraer_id_hilo(enlace)
        enlace_directo = obtener_enlace_directo(enlace, html_completo)
        if enlace_directo:
            enlace = enlace_directo
        elif not es_dominio_amazon_permitido(enlace):
            continue  # sin enlace directo a Amazon extraible: descartar
        imagen = _extraer_imagen_html(descripcion)
        # <media:content url="..."> (namespace variable: buscamos por sufijo)
        if not imagen:
            for el in item.iter():
                if el.tag.endswith("content") and el.get("url"):
                    imagen = el.get("url")
                    break
        precio_anterior, precio_oferta = extraer_precios_del_titulo(titulo)
        if precio_oferta is None and descripcion:
            # Ej. "129,99€ - Amazon ..." al principio de la descripcion
            _, precio_oferta = extraer_precios_del_titulo(_texto_limpio(descripcion))
        if precio_anterior is None:
            precio_anterior = extraer_precio_anterior(html_completo)
        ofertas.append(
            Oferta(
                titulo=unescape(titulo),
                enlace=enlace,
                precio_anterior=precio_anterior,
                precio_oferta=precio_oferta,
                imagen_url=imagen,
                fuente=url_feed,
                id=id_canonico(enlace, hilo_id),
            )
        )
    return ofertas


def leer_feed(url_feed: str) -> list[Oferta]:
    # Un feed caido (404, timeout, XML roto...) devuelve [] y se sigue con el
    # resto de fuentes; nunca debe tumbar la ejecucion completa.
    try:
        import feedparser  # noqa: F401

        hay_feedparser = True
    except ImportError:
        hay_feedparser = False
    try:
        if hay_feedparser:
            return _leer_feed_con_feedparser(url_feed)
        return _leer_feed_stdlib(url_feed)
    except Exception as e:
        print(f"⚠️  Error leyendo el feed {url_feed}: {e}")
        return []


# ---------------------------------------------------------------------------
# Combinación de fuentes
# ---------------------------------------------------------------------------
def obtener_todas_ofertas(incluir_rss: bool = True, incluir_manual: bool = True) -> list[Oferta]:
    """
    Manuales primero (tú eliges qué va primero), luego RSS.
    Se eliminan duplicados por enlace dentro de la misma ejecución.
    """
    ofertas: list[Oferta] = []
    vistos: set[str] = set()

    def anadir(lista: list[Oferta]):
        for o in lista:
            clave = hashlib.sha1(o.enlace.encode("utf-8")).hexdigest()
            if clave not in vistos:
                vistos.add(clave)
                ofertas.append(o)

    if incluir_manual:
        anadir(leer_cola_manual())
    if incluir_rss:
        for feed in config.RSS_FEEDS:
            anadir(leer_feed(feed))
    return ofertas
