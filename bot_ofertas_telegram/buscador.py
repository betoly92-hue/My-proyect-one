# -*- coding: utf-8 -*-
"""
Buscador de ofertas.

Fuentes:
  1) Feeds RSS públicos de chollos (Chollometro, Blogdechollos, Ofertitas —
     ver config.RSS_FEEDS). De cada item se rescata el enlace directo a
     Amazon con su ASIN (mecanismo propio de cada sitio, ver
     `obtener_enlace_directo`); lo que no es de Amazon se descarta aquí.
  2) Archivo local `cola_ofertas.json` con ofertas manuales pegadas a mano.
  3) Radar de canales públicos de Telegram (vista previa web t.me/s/...,
     ver `buscar_en_canales_telegram` y config.CANALES_TELEGRAM_REFERENCIA).

Formato de cada oferta manual en cola_ofertas.json:
  {
    "titulo": "Auriculares Bluetooth X",
    "precio_anterior": 59.99,
    "precio_oferta": 29.99,
    "cupon": "OFERTA10",
    "nota_cupon": "Marca cupón de 15 € extra",
    "doble_descuento": true,
    "imagen_url": "https://.../foto.jpg",
    "enlace": "https://www.amazon.es/dp/B0XXXX"
  }
Solo `titulo` y `enlace` son obligatorios; el resto puede omitirse o ir a null.
`nota_cupon` es un texto libre opcional (ej. "Marca cupón de 15 € extra") que
se muestra tal cual en el mensaje; si viene relleno (o hay `cupon`), la
oferta se marca automáticamente como de doble descuento.
"""

import hashlib
import json
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from html import unescape
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import parse_qs, unquote, urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener, urlopen

import config


@dataclass
class Oferta:
    titulo: str
    enlace: str
    precio_anterior: float | None = None
    precio_oferta: float | None = None
    cupon: str | None = None
    nota_cupon: str | None = None
    doble_descuento: bool = False
    imagen_url: str | None = None
    fuente: str = "manual"
    categoria: str = ""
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
        if self.nota_cupon:
            self.nota_cupon = self.nota_cupon.strip()
            # Una nota de cupón manual siempre implica descuento extra
            # sobre el precio ya rebajado (doble descuento).
            self.doble_descuento = True
        if self.cupon:
            self.doble_descuento = True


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


# Importes que son un AHORRO, no un precio: "39,50€ menos que antes",
# "9,49€ de ahorro". Hay que quitarlos antes de buscar precios, o el
# segundo importe se confunde con el precio de oferta.
_AHORRO_RE = re.compile(
    r"(\d{1,3}(?:[.\s]\d{3})*(?:,\d{2}|\.\d{2})|\d+(?:[.,]\d{1,2})?)\s*€\s*"
    r"(?:de\s+ahorro|menos(?:\s+que\s+antes)?|de\s+descuento"
    r"|por\s+debajo\s+de\s+(?:su\s+|la\s+)?media(?:\s+de\s+\d+\s+d[íi]as)?)",
    re.IGNORECASE,
)
_PCT_RES = (
    re.compile(r"\(\s*-\s*(\d{1,3})\s*%\)"),          # (-40%)
    re.compile(r"-(\d{1,3})\s*%"),
    re.compile(r"(\d{1,3})\s*%\s*de\s+descuento"),
    re.compile(r"(\d{1,3})\s*%\s*menos"),
    re.compile(r"ahorra\w*\s*(?:un\s+)?(\d{1,3})\s*%", re.IGNORECASE),
    # Fallback: "recorta un 32% en Amazon y se queda en 74,30€"
    re.compile(r"(\d{1,3})\s*%"),
)


def extraer_ahorro_eur(texto: str) -> float | None:
    """Euros ahorrados tal cual vienen en el título: '39,50€ menos que antes'."""
    m = _AHORRO_RE.search(texto or "")
    return _a_float(m.group(1)) if m else None


def extraer_descuento_pct(texto: str) -> int | None:
    """Porcentaje de descuento del título: '(-40%)', 'un 32% menos', etc."""
    for patron in _PCT_RES:
        m = patron.search(texto or "")
        if m and 0 < int(m.group(1)) < 100:
            return int(m.group(1))
    return None


# Doble descuento: rebaja + cupón/código/promoción extra. Palabras clave
# (con o sin tilde) que lo delatan en el título o la descripción del feed.
# "extra" a secas dispararía con cosas como "capítulos extra" de un juego,
# así que solo cuenta en contexto de descuento (descuento extra, 10% extra,
# 5 € extra, extra del 10%...).
_DOBLE_DESCUENTO_RE = re.compile(
    r"cup[oó]n|c[oó]digo|2\s*[ªºa]\s*unidad|segunda\s+unidad"
    r"|promoci[oó]n|ahorra\w*"
    r"|(?:descuento|cup[oó]n|promoci[oó]n)\s+extra"
    r"|\bextra\s+(?:del?\s*)?\d"
    r"|\d\s*(?:%|€|eur)\s*extra\b",
    re.IGNORECASE,
)

# Lista legible de las mismas palabras clave (para documentación/tests).
PALABRAS_DOBLE_DESCUENTO = (
    "cupón", "cupon", "código", "codigo", "extra", "2ª unidad",
    "segunda unidad", "promoción", "ahorra",
)


def detectar_doble_descuento(texto: str) -> bool:
    """True si el texto menciona cupón/código/extra/2ª unidad/promoción/ahorra."""
    return bool(_DOBLE_DESCUENTO_RE.search(texto or ""))


def extraer_precios_del_titulo(titulo: str) -> tuple[float | None, float | None]:
    """Chollometro pone el precio en el título: 'Producto - 29,99€ en Amazon'."""
    limpio = _AHORRO_RE.sub("", titulo or "")
    encontrados = PRECIO_RE.findall(limpio)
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
                nota_cupon=(str(item["nota_cupon"]) if item.get("nota_cupon") else None),
                doble_descuento=bool(item.get("doble_descuento")) or detectar_doble_descuento(str(item["titulo"])),
                imagen_url=item.get("imagen_url") or None,
                fuente=item.get("fuente", "manual"),
                categoria=str(item.get("categoria") or ""),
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


def resolver_enlace_salir(enlace_feed: str) -> str | None:
    """
    Blogdechollos: /salir/<id>/ redirige (siguiendo la cadena) al producto
    de Amazon, p. ej. amazon.es/dp/B09JX6B1G8?tag=bdc06b-21. Devolvemos la
    URL final si es de un dominio Amazon permitido.
    """
    thread_id = _extraer_id_hilo(enlace_feed)
    if not thread_id:
        return None
    url_salir = f"https://www.blogdechollos.com/salir/{thread_id}/"
    req = Request(url_salir, headers={"User-Agent": "Mozilla/5.0 (bot-ofertas-telegram)"})
    try:
        with urlopen(req, timeout=20) as r:
            final = r.geturl()
    except Exception:
        return None
    return final if es_dominio_amazon_permitido(final) else None


def resolver_enlace_ofertitas(enlace_feed: str) -> str | None:
    """
    Ofertitas: su página de detalle enlaza la compra con /tienda/?asin=<ASIN>
    (y también con amazon.es/dp/<ASIN>). El primer ASIN de la página es el
    producto de la oferta (los siguientes son recomendaciones). Construimos
    el enlace canónico https://www.amazon.es/dp/<ASIN>.
    """
    req = Request(enlace_feed, headers={"User-Agent": "Mozilla/5.0 (bot-ofertas-telegram)"})
    try:
        with urlopen(req, timeout=20) as r:
            html = r.read().decode("utf-8", errors="replace")
    except Exception:
        return None
    m = re.search(r"/tienda/\?asin=([A-Z0-9]{10})", html, re.IGNORECASE)
    if not m:
        m = _ASIN_RE.search(html)
    return f"https://www.amazon.es/dp/{m.group(1).upper()}" if m else None


def obtener_enlace_directo(
    enlace_feed: str,
    texto_html: str,
    categorias: list[str] | None = None,
) -> str | None:
    """
    Enlace directo a Amazon de una oferta del feed, por orden:
    1) href a Amazon permitido en el HTML del item;
    2) mecanismo de salida propio de cada sitio, según su dominio:
       Chollometro -> /visit de Pepper; Blogdechollos -> /salir/<id>/;
       Ofertitas -> ASIN de su página de detalle (solo si el item está
       categorizado como de Amazon, para no descargar páginas en vano).
    Solo devuelve URLs de dominios permitidos; None si no se puede extraer.
    """
    directo = extraer_enlace_amazon(texto_html)
    if directo:
        return directo
    host = _host(enlace_feed)
    resuelto: str | None = None
    if host.endswith("blogdechollos.com"):
        resuelto = resolver_enlace_salir(enlace_feed)
    elif host.endswith("ofertitas.es"):
        texto = " ".join(categorias or []).lower()
        if "amazon" in texto or not categorias:
            resuelto = resolver_enlace_ofertitas(enlace_feed)
    elif host.endswith("chollometro.com"):
        resuelto = resolver_enlace_visit(enlace_feed)
    else:
        resuelto = resolver_enlace_visit(enlace_feed)
    return resuelto if resuelto and es_dominio_amazon_permitido(resuelto) else None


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


# ---------------------------------------------------------------------------
# Categorías prioritarias de Navidad (regalos, tecnología, hogar, juguetes).
# Se usan para ordenar las ofertas del RSS (primero las prioritarias y con
# mayor descuento) y para etiquetarlas en el mensaje de Telegram.
# ---------------------------------------------------------------------------
CATEGORIAS_NAVIDAD: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "🧸 Juguetes y niños",
        (
            "juguet", "lego", "puzzle", "funko", "peluche", "muñec", "muñecos",
            "playmobil", "nerf", "juego de mesa", "juegos de mesa",
        ),
    ),
    (
        "📱 Tecnología",
        (
            "electrónic", "electronica", "auricular", "smartwatch", "reloj inteligente",
            "móvil", "movil", "smartphone", "portátil", "portatil", "tablet",
            "echo", "alexa", "fire tv", "firetv", "televisión", "television", " tv",
            "consola", "nintendo", "playstation", " ps5", "xbox", "videojuego",
            "gaming", "drone", "cámara", "camara", "altavoz", "teclado", "ratón",
            "raton", "monitor", "smart tv",
        ),
    ),
    (
        "🏠 Hogar y cocina",
        (
            "hogar", "cocina", " airfryer", "freidora", "robot de cocina", "aspirador",
            "cafetera", "sartén", "sarten", "edredón", "edredon", "almohada",
            "colchón", "colchon", "lámpara", "lampara", "jardín", "jardin", "casa",
        ),
    ),
    (
        "🎄 Regalo de Navidad",
        ("navidad", "regalo", "gift"),
    ),
)


def detectar_categoria_navidad(texto: str) -> str | None:
    """Etiqueta de Navidad si el texto (título/categorías) encaja; si no, None."""
    t = f" {(texto or "").lower()} "
    for etiqueta, palabras in CATEGORIAS_NAVIDAD:
        if any(palabra in t for palabra in palabras):
            return etiqueta
    return None


def descuento_pct(oferta: Oferta) -> int | None:
    """% de descuento derivado de los precios (para ordenar y para el mensaje)."""
    if not oferta.precio_anterior or not oferta.precio_oferta:
        return None
    if oferta.precio_oferta >= oferta.precio_anterior:
        return None
    return round((1 - oferta.precio_oferta / oferta.precio_anterior) * 100)


def _procesar_item(
    *,
    titulo: str,
    enlace: str,
    html_resumen: str,
    html_completo: str,
    imagenes: list[str | None],
    categorias: list[str],
    merchant: str,
    url_feed: str,
) -> Oferta | None:
    """Convierte un item de cualquier feed en Oferta de Amazon, o None si no sirve."""
    if not enlace or not titulo:
        return None
    hilo_id = _extraer_id_hilo(enlace)
    # Tienda declarada por el feed (Chollometro): si no es Amazon y el HTML
    # tampoco trae enlace directo a Amazon, ni intentarlo (ahorra peticiones).
    if merchant and "amazon" not in merchant.lower() and not extraer_enlace_amazon(html_completo):
        return None

    precio_anterior, precio_oferta = extraer_precios_del_titulo(titulo)
    if precio_oferta is None and html_resumen:
        _, precio_oferta = extraer_precios_del_titulo(_texto_limpio(html_resumen))
    if precio_anterior is None:
        precio_anterior = extraer_precio_anterior(html_completo)
    if precio_anterior is None and precio_oferta:
        # Blogdechollos/Ofertitas no dan el precio anterior, pero sí el
        # descuento ("un 32% menos", "(-40%)") o el ahorro en €: lo derivamos
        # para poder mostrar precio tachado + ahorro exacto en Telegram.
        ahorro = extraer_ahorro_eur(titulo)
        pct = extraer_descuento_pct(titulo)
        if ahorro:
            precio_anterior = round(precio_oferta + ahorro, 2)
        elif pct:
            precio_anterior = round(precio_oferta / (1 - pct / 100), 2)

    enlace_directo = obtener_enlace_directo(enlace, html_completo, categorias)
    if enlace_directo:
        enlace = enlace_directo
    elif not es_dominio_amazon_permitido(enlace):
        return None  # sin enlace directo a Amazon extraíble: descartar

    imagen = next((i for i in imagenes if i), None)
    categoria = detectar_categoria_navidad(" ".join([*categorias, titulo])) or (categorias[0] if categorias else "")
    # Doble descuento (rebaja + cupón/promoción extra) anunciado en el
    # título o en el texto del item (descripción ya sin HTML).
    doble = detectar_doble_descuento(titulo + " " + _texto_limpio(html_completo))
    return Oferta(
        titulo=unescape(titulo),
        enlace=enlace,
        precio_anterior=precio_anterior,
        precio_oferta=precio_oferta,
        doble_descuento=doble,
        imagen_url=imagen,
        fuente=url_feed,
        categoria=categoria,
        id=id_canonico(enlace, hilo_id),
    )


def _leer_feed_con_feedparser(url_feed: str) -> list[Oferta]:
    import feedparser  # import perezoso: el bot funciona sin la librería

    parsed = feedparser.parse(url_feed)
    ofertas: list[Oferta] = []
    for entry in parsed.entries:
        enlace = entry.get("link", "")
        titulo = entry.get("title", "")
        resumen_html = entry.get("summary", "") or entry.get("description", "")
        # HTML completo del item (content:encoded si existe) para buscar el
        # enlace directo a Amazon; el enlace del feed apunta a la web origen.
        html_completo = resumen_html
        for bloque in entry.get("content", []) or []:
            if isinstance(bloque, dict) and bloque.get("value"):
                html_completo += "\n" + bloque["value"]
        categorias = [
            tag.get("term", "") for tag in entry.get("tags", []) or [] if isinstance(tag, dict)
        ]
        merchant = (
            entry.get("pepper_merchant") or entry.get("merchant") or ""
        )
        imagenes = [_extraer_imagen_html(resumen_html)]
        if entry.get("media_content"):
            imagenes.append(entry["media_content"][0].get("url"))
        if entry.get("enclosures"):
            imagenes.append(entry["enclosures"][0].get("href"))
        oferta = _procesar_item(
            titulo=titulo,
            enlace=enlace,
            html_resumen=resumen_html,
            html_completo=html_completo,
            imagenes=imagenes,
            categorias=categorias,
            merchant=str(merchant),
            url_feed=url_feed,
        )
        if oferta:
            ofertas.append(oferta)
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
        descripcion = txt("description")
        # content:encoded (namespace) trae el HTML completo con el enlace a Amazon
        html_completo = descripcion
        for el in item.iter():
            if el.tag.endswith("encoded") and el.text:
                html_completo += "\n" + el.text
        categorias = [
            (el.text or "").strip()
            for el in item.findall("category")
            if (el.text or "").strip()
        ]
        # <pepper:merchant>Amazon</pepper:merchant> o <media:content url="...">
        # (namespaces variables: buscamos por sufijo del tag local).
        merchant = ""
        imagen_media = None
        for el in item.iter():
            local = el.tag.rsplit("}", 1)[-1]
            if local == "merchant" and el.text:
                merchant = el.text.strip()
            elif local == "content" and el.get("url") and not imagen_media:
                imagen_media = el.get("url")
        oferta = _procesar_item(
            titulo=titulo,
            enlace=enlace,
            html_resumen=descripcion,
            html_completo=html_completo,
            imagenes=[_extraer_imagen_html(descripcion), imagen_media],
            categorias=categorias,
            merchant=merchant,
            url_feed=url_feed,
        )
        if oferta:
            ofertas.append(oferta)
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
# Fuente 3: radar de canales públicos de Telegram (vista previa web)
# ---------------------------------------------------------------------------
# Lee SOLO la página pública https://t.me/s/{canal} con una petición HTTP
# normal (sin Telethon ni iniciar sesión). De cada canal se rescatan los
# enlaces de Amazon, se les saca el ASIN y se reconstruye SIEMPRE nuestra
# URL limpia con nuestro tag, descartando el resto de parámetros (smid,
# tags de otros afiliados...). No se copian textos ni imágenes del canal
# original: el título sale del slug de la URL de Amazon (o uno genérico) y
# la oferta va sin imagen.
UA_NAVEGADOR = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0 Safari/537.36"
)
_DOMINIOS_ENLACE_RADAR = ("amazon.es", "amazon.fr", "amazon.it", "amzn.to", "amzn.eu")
_DOMINIOS_CORTOS_RADAR = ("amzn.to", "amzn.eu")
_MAX_ENLACES_POR_CANAL = 50


def _host_pertenece_a(host: str, dominios: tuple[str, ...]) -> bool:
    return any(host == d or host.endswith("." + d) for d in dominios)


def extraer_asin(url: str) -> str | None:
    """ASIN de 10 caracteres de una URL de Amazon (/dp/ o /gp/product/), o None."""
    m = _ASIN_RE.search(url or "")
    return m.group(1).upper() if m else None


def url_amazon_limpia(asin: str) -> str:
    """URL canónica de Amazon ES con NUESTRO tag, sin tracking de terceros."""
    return f"https://www.amazon.es/dp/{asin}?tag={config.AMAZON_TAG}"


def titulo_desde_url_amazon(url: str, asin: str) -> str:
    """
    Título limpio derivado del slug del producto en la URL de Amazon
    (p. ej. /Oral-B-Cepillo-Electrico/dp/B0...), sin copiar el texto del
    canal que publicó el enlace. Si la URL no trae slug, título genérico.
    """
    segmentos = [s for s in urlparse(url or "").path.split("/") if s]
    slug = ""
    for segmento in reversed(segmentos):
        if segmento.upper() == asin.upper() or segmento.lower() in ("dp", "gp", "product"):
            continue
        slug = segmento
        break
    limpio = re.sub(r"\s+", " ", unquote(slug).replace("-", " ").replace("_", " ")).strip()
    return limpio[:120].strip() if len(limpio) >= 4 else f"Oferta en Amazon ({asin})"


def extraer_enlaces_amazon_radar(html: str) -> list[str]:
    """Enlaces de Amazon (dominios del radar) del HTML, sin duplicados y en orden."""
    vistos: set[str] = set()
    enlaces: list[str] = []

    def considerar(url: str):
        url = unescape(url).strip().rstrip(").,;")
        if url and url not in vistos and _host_pertenece_a(_host(url), _DOMINIOS_ENLACE_RADAR):
            vistos.add(url)
            enlaces.append(url)

    for m in _HREF_RE.finditer(html or ""):
        considerar(m.group(1))
    for m in _URL_RE.finditer(html or ""):
        considerar(m.group(0))
    return enlaces


def _obtener_html_canal(canal: str) -> str:
    """Página pública de vista previa del canal: https://t.me/s/{canal}."""
    req = Request(f"https://t.me/s/{canal}", headers={"User-Agent": UA_NAVEGADOR})
    with urlopen(req, timeout=20) as r:
        return r.read().decode("utf-8", errors="replace")


def _resolver_enlace_corto(enlace: str) -> str | None:
    """Sigue la redirección de un amzn.to/amzn.eu y devuelve la URL final."""
    req = Request(enlace, headers={"User-Agent": UA_NAVEGADOR})
    try:
        with urlopen(req, timeout=20) as r:
            return r.geturl()
    except Exception:
        return None


def buscar_en_canales_telegram(canales: list[str] | None = None) -> list[Oferta]:
    """
    Radar seguro de canales públicos de Telegram de referencia
    (config.CANALES_TELEGRAM_REFERENCIA). Devuelve ofertas de Amazon con
    ASIN válido y URL limpia con nuestro tag; descarta cualquier enlace
    que no sea de Amazon o del que no se pueda extraer un ASIN. Un canal
    caído no aborta el resto. Sin canales configurados devuelve [].
    """
    if canales is None:
        canales = getattr(config, "CANALES_TELEGRAM_REFERENCIA", []) or []
    ofertas: list[Oferta] = []
    asines_vistos: set[str] = set()
    for canal_raw in canales:
        canal = str(canal_raw).strip().lstrip("@")
        if not re.fullmatch(r"[A-Za-z0-9_]{5,64}", canal):
            print(f"⚠️  Canal de Telegram no válido, se omite: {canal_raw!r}")
            continue
        try:
            html = _obtener_html_canal(canal)
        except Exception as e:
            print(f"⚠️  Error leyendo el canal público @{canal}: {e}")
            continue
        for enlace in extraer_enlaces_amazon_radar(html)[:_MAX_ENLACES_POR_CANAL]:
            url_real = enlace
            asin = extraer_asin(enlace)
            if _host_pertenece_a(_host(enlace), _DOMINIOS_CORTOS_RADAR):
                resuelto = _resolver_enlace_corto(enlace)
                if not resuelto:
                    continue
                url_real = resuelto
                asin = extraer_asin(resuelto)
            if not asin or asin in asines_vistos:
                continue  # sin ASIN válido (o repetido): descartar por completo
            asines_vistos.add(asin)
            ofertas.append(
                Oferta(
                    titulo=titulo_desde_url_amazon(url_real, asin),
                    enlace=url_amazon_limpia(asin),
                    fuente=f"telegram:{canal}",
                    id=f"asin:{asin}",
                )
            )
    return ofertas


# ---------------------------------------------------------------------------
# Combinación de fuentes
# ---------------------------------------------------------------------------
def _fusionar_si_falta(destino: Oferta, origen: Oferta) -> None:
    """Rellena los huecos de una oferta con los datos de su duplicado en otro feed."""
    for campo in ("precio_anterior", "precio_oferta", "imagen_url", "categoria", "nota_cupon", "doble_descuento"):
        if not getattr(destino, campo) and getattr(origen, campo):
            setattr(destino, campo, getattr(origen, campo))


def obtener_todas_ofertas(
    incluir_rss: bool = True, incluir_manual: bool = True, incluir_telegram: bool = True
) -> list[Oferta]:
    """
    Manuales primero (tú eliges qué va primero), luego RSS ordenado: primero
    las categorías prioritarias de Navidad y dentro de cada grupo, mayor
    descuento primero. Al final, el radar de canales públicos de Telegram
    (sin precio conocido: solo cubre huecos de duplicados y entra cuando no
    hay ofertas del RSS/manual). Se eliminan duplicados por ID canónico
    (ASIN de Amazon si se pudo extraer) dentro de la misma ejecución,
    fusionando los datos que le falten a la primera copia. Sin ofertas
    devuelve [], nunca lanza por un feed caído o un canal inaccesible (ver `leer_feed` y
    `buscar_en_canales_telegram`): la ejecución horaria simplemente no
    publica nada y espera a la siguiente.
    """
    ofertas: list[Oferta] = []
    por_id: dict[str, Oferta] = {}

    def anadir(lista: list[Oferta]):
        for o in lista:
            clave = o.id or hashlib.sha1(o.enlace.encode("utf-8")).hexdigest()
            if clave in por_id:
                _fusionar_si_falta(por_id[clave], o)
            else:
                por_id[clave] = o
                ofertas.append(o)

    if incluir_manual:
        anadir(leer_cola_manual())
    if incluir_rss:
        rss: list[Oferta] = []
        for feed in config.RSS_FEEDS:
            rss.extend(leer_feed(feed))
        rss.sort(
            key=lambda o: (
                0 if o.doble_descuento else 1,
                0 if detectar_categoria_navidad(o.categoria + " " + o.titulo) else 1,
                -(descuento_pct(o) or 0),
            )
        )
        anadir(rss)
    if incluir_telegram:
        anadir(buscar_en_canales_telegram())
    return ofertas
