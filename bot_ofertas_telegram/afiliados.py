# -*- coding: utf-8 -*-
"""
Módulo de afiliados.

- Detecta enlaces de Amazon (amazon.es / amazon.fr / amazon.it, también .de/.com),
  quita cualquier `tag` anterior y añade automáticamente `?tag=novashop0f2-21`.
- Para Temu, Shein y Hacoo: si has configurado en config.py una plantilla
  ({url}) o un parámetro de referido, lo aplica; si no, deja el enlace intacto.
"""

from urllib.parse import parse_qsl, quote, urlencode, urlparse, urlunparse

import config

AMAZON_DOMINIOS = (
    "amazon.es",
    "amazon.fr",
    "amazon.it",
    "amazon.de",
    "amazon.com",
    "amazon.co.uk",
)

PLATAFORMA_DOMINIOS = {
    "temu": ("temu.com", "temu.es", "temu.fr", "temu.it"),
    "shein": ("shein.com", "shein.es", "shein.fr", "shein.it"),
    "hacoo": ("hacoo.com", "hacoo.app", "hacoo.es"),
}

# Parámetros típicos de afiliación de Amazon que conviene borrar al cambiar el tag
PARAMS_AZON_A_BORRAR = ("tag", "ascsubtag", "asc_campaign", "asc_source", "asc_content", "linkCode", "creativeASIN")


def _dominio(url: str) -> str:
    try:
        return (urlparse(url).hostname or "").lower().removeprefix("www.")
    except Exception:
        return ""


def detectar_plataforma(url: str) -> str:
    """Devuelve 'amazon' | 'temu' | 'shein' | 'hacoo' | 'otro'."""
    dominio = _dominio(url)
    if any(dominio == d or dominio.endswith("." + d) for d in AMAZON_DOMINIOS):
        return "amazon"
    for plataforma, dominios in PLATAFORMA_DOMINIOS.items():
        if any(dominio == d or dominio.endswith("." + d) for d in dominios):
            return plataforma
    return "otro"


def es_amazon(url: str) -> bool:
    return detectar_plataforma(url) == "amazon"


def limpiar_y_anadir_tag_amazon(url: str, tag: str | None = None) -> str:
    """
    Quita la etiqueta de afiliado anterior (y parámetros de tracking típicos)
    y añade `tag=AMAZON_TAG`. Conserva el resto de parámetros útiles.
    """
    tag = tag or config.AMAZON_TAG
    if not tag or not url:
        return url

    parsed = urlparse(url)
    params = [
        (k, v)
        for k, v in parse_qsl(parsed.query, keep_blank_values=True)
        if k.lower() not in {p.lower() for p in PARAMS_AZON_A_BORRAR}
    ]
    params.append(("tag", tag))
    return urlunparse(parsed._replace(query=urlencode(params)))


def _aplicar_afiliado_plataforma(url: str, plataforma: str) -> str:
    """Aplica la plantilla o el parámetro configurado para Temu/Shein/Hacoo."""
    plantilla = getattr(config, f"{plataforma.upper()}_AF_LINK", "") or ""
    param_nombre = getattr(config, f"{plataforma.upper()}_AF_PARAM_NOMBRE", "") or ""
    param_valor = getattr(config, f"{plataforma.upper()}_AF_PARAM_VALOR", "") or ""
    codigo = getattr(config, f"{plataforma.upper()}_CODIGO_REFERIDO", "") or ""

    # 1) Plantilla personalizada con {url}
    if plantilla and "{url}" in plantilla:
        return plantilla.replace("{url}", quote(url, safe=""))

    # 2) Parámetro nombre=valor ya configurado
    if param_nombre:
        valor = param_valor or codigo
        if not valor:
            return url
        parsed = urlparse(url)
        params = [(k, v) for k, v in parse_qsl(parsed.query, keep_blank_values=True) if k != param_nombre]
        params.append((param_nombre, valor))
        return urlunparse(parsed._replace(query=urlencode(params)))

    # 3) Solo código de referido: lo dejamos en la URL como `ref` si no hay nada más
    if codigo:
        parsed = urlparse(url)
        params = [(k, v) for k, v in parse_qsl(parsed.query, keep_blank_values=True) if k != "ref"]
        params.append(("ref", codigo))
        return urlunparse(parsed._replace(query=urlencode(params)))

    # Sin configuración: enlace intacto
    return url


def procesar_enlace(url: str) -> str:
    """
    Punto de entrada único: recibe cualquier enlace de oferta y lo devuelve
    listo para publicar, con el afiliado correspondiente ya aplicado.
    """
    if not url:
        return url
    plataforma = detectar_plataforma(url)
    if plataforma == "amazon":
        return limpiar_y_anadir_tag_amazon(url)
    if plataforma in PLATAFORMA_DOMINIOS:
        return _aplicar_afiliado_plataforma(url, plataforma)
    return url


# Alias con nombre más intuitivo por si lo importas desde otro script
enlace_con_afiliado = procesar_enlace
