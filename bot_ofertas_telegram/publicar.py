# -*- coding: utf-8 -*-
"""
Publicador: envía las ofertas nuevas al canal de Telegram.

- Evita repetir ofertas guardando sus IDs en `historial.json`.
- Formatea el mensaje en HTML bonito, con emojis, precio en €,
  porcentaje de descuento y botón inline "🛒 VER OFERTA".
- Si la oferta tiene imagen, la envía como foto (sendPhoto); si no, como texto.

Uso:
    python publicar.py                  # publica RSS + cola manual
    python publicar.py --dry-run        # NO envía nada: solo muestra qué enviaría
    python publicar.py --solo-manual    # solo cola_ofertas.json
    python publicar.py --solo-rss       # solo feeds RSS
    python publicar.py --limpiar-cola   # además, quita lo publicado de la cola
"""

import argparse
import html
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import parse_qsl, urlparse

import config
from afiliados import procesar_enlace
from buscador import Oferta, detectar_categoria_navidad, obtener_todas_ofertas, quitar_de_cola

# ---------------------------------------------------------------------------
# Historial anti-duplicados
# ---------------------------------------------------------------------------
def cargar_historial(path: str | None = None) -> set[str]:
    ruta = Path(path or config.HISTORIAL_PATH)
    if not ruta.exists():
        return set()
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8"))
        return set(datos) if isinstance(datos, list) else set()
    except (json.JSONDecodeError, OSError):
        return set()


def guardar_historial(ids: set[str], path: str | None = None) -> None:
    ruta = Path(path or config.HISTORIAL_PATH)
    ruta.write_text(json.dumps(sorted(ids), ensure_ascii=False, indent=2), encoding="utf-8")


# ---------------------------------------------------------------------------
# Formato del mensaje
# ---------------------------------------------------------------------------
def calcular_descuento(precio_anterior: float | None, precio_oferta: float | None) -> int | None:
    if not precio_anterior or not precio_oferta or precio_anterior <= 0:
        return None
    if precio_oferta >= precio_anterior:
        return None
    return round((1 - precio_oferta / precio_anterior) * 100)


def formatear_precio(valor: float | None) -> str:
    if valor is None:
        return ""
    return f"{valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".") + " €"


def calcular_ahorro(precio_anterior: float | None, precio_oferta: float | None) -> float | None:
    """Euros exactos que se ahorra (precio anterior tachado - precio actual)."""
    if precio_anterior is None or precio_oferta is None:
        return None
    if precio_oferta >= precio_anterior:
        return None
    return round(precio_anterior - precio_oferta, 2)


def etiqueta_descuento(descuento: int | None) -> str | None:
    """Etiqueta llamativa según el descuento; None si no se conoce."""
    if descuento is None:
        return None
    if descuento >= 40:
        return "🔥 CHOLLAZO NAVIDAD"
    if descuento >= 30:
        return "⚡ OFERTA FLASH AMAZON"
    return "💸 OFERTA AMAZON"


# Hashtags fijos de posicionamiento (buscador global de Telegram), en
# español y portugués. A estos se añaden los específicos del producto.
HASHTAGS_BASE = ("#Chollos", "#OfertasAmazon", "#Descuentos", "#Promocoes")

_HASHTAGS_POR_CATEGORIA = (
    ("Juguetes", ("#Juguetes", "#Brinquedos", "#Navidad", "#Natal")),
    ("Tecnología", ("#Tecnologia", "#Electronica", "#Eletronicos", "#Gadgets")),
    ("Hogar", ("#Hogar", "#Casa", "#Cocina", "#Cozinha", "#Lar")),
    ("Regalo", ("#Regalos", "#Navidad", "#Natal", "#Presentes")),
)

_HASHTAGS_POR_PALABRA = (
    (("lego",), ("#LEGO",)),
    (("auricular",), ("#Auriculares", "#FonesDeOuvido")),
    (("nintendo", "playstation", "ps5", "xbox", "videojuego", "consola"), ("#Gaming", "#Videojuegos", "#Jogos")),
    (("perfume", "eau de toilette"), ("#Perfumes", "#Beleza")),
    (("zapatilla",), ("#Zapatillas", "#Moda")),
    (("smartphone", "móvil", "movil"), ("#Movil", "#Celular")),
    (("fire tv", "smart tv", "televisión", "television"), ("#SmartTV",)),
    (("aspirador",), ("#Limpieza", "#Limpeza")),
    (("cafetera", "airfryer", "freidora", "robot de cocina"), ("#Cocina", "#Cozinha")),
    (("cerveza",), ("#Cervezas", "#Cerveja")),
)


def hashtags_para_oferta(oferta: Oferta) -> str:
    """
    Línea de hashtags para el buscador global de Telegram: siempre los base
    (#Chollos #OfertasAmazon #Descuentos #Promocoes) más los relevantes del
    producto en español y portugués, sin repetidos (máx. 10).
    """
    tags: list[str] = list(HASHTAGS_BASE)
    texto = (oferta.categoria + " " + oferta.titulo).lower()
    categoria = detectar_categoria_navidad(oferta.categoria + " " + oferta.titulo) or ""
    for clave, extra in _HASHTAGS_POR_CATEGORIA:
        if clave.lower() in categoria.lower():
            tags.extend(extra)
    for palabras, extra in _HASHTAGS_POR_PALABRA:
        if any(palabra in texto for palabra in palabras):
            tags.extend(extra)
    return " ".join(dict.fromkeys(tags))[:1000]


def pie_mensaje() -> str:
    """Pie discreto que invita a compartir y unirse al canal."""
    canal = config.TELEGRAM_CHANNEL_ID or "@NOVASHOPOFICIAL"
    return f"📲 Más chollos diarios en {canal}"


def formatear_mensaje_html(oferta: Oferta) -> str:
    titulo = html.escape(oferta.titulo)
    descuento = calcular_descuento(oferta.precio_anterior, oferta.precio_oferta)
    ahorro = calcular_ahorro(oferta.precio_anterior, oferta.precio_oferta)
    etiqueta = etiqueta_descuento(descuento)
    categoria = detectar_categoria_navidad(oferta.categoria + " " + oferta.titulo)

    lineas: list[str] = []
    if oferta.doble_descuento:
        lineas.append("<b>🎟️🔥 ¡DOBLE DESCUENTO EN AMAZON!</b>")
    if etiqueta:
        lineas.append(f"<b>{etiqueta}</b>")
    lineas.append(f"🎁 <b>{titulo}</b>")
    if categoria:
        lineas.append(categoria)
    lineas.append("")

    if oferta.precio_oferta is not None and oferta.precio_anterior is not None:
        lineas.append(
            f"🏷️ Precio: <s>{formatear_precio(oferta.precio_anterior)}</s> "
            f"→ <b>{formatear_precio(oferta.precio_oferta)}</b>"
        )
        if ahorro is not None and descuento:
            lineas.append(f"💸 <b>Ahorras {formatear_precio(ahorro)} (-{descuento}%)</b>")
    elif oferta.precio_oferta is not None:
        lineas.append(f"🏷️ Precio: <b>{formatear_precio(oferta.precio_oferta)}</b>")
        if descuento:
            lineas.append(f"💸 <b>¡-{descuento}% de descuento!</b>")

    if oferta.cupon:
        lineas.append(f"🎟️ Cupón: <code>{html.escape(oferta.cupon)}</code>")

    if oferta.nota_cupon:
        lineas.append(f"🎟️ <b>{html.escape(oferta.nota_cupon)}</b>")

    if descuento and descuento >= 50:
        lineas.append("")
        lineas.append("⚡ ¡Chollo histórico! ¡Corre antes de que se acabe! ⚡")

    if oferta.doble_descuento:
        lineas.append("")
        lineas.append(
            "💡 <b>Truco:</b> Recuerda marcar la casilla de <b>Aplicar cupón</b> "
            "o introducir el código antes de pagar para llevarte el descuento extra."
        )

    # Cierre SEO: hashtags (ES/PT, para el buscador global de Telegram) y
    # pie discreto de invitación al canal, justo antes del botón VER OFERTA.
    lineas.append("")
    lineas.append(hashtags_para_oferta(oferta))
    lineas.append(pie_mensaje())

    return "\n".join(lineas).strip()


# ---------------------------------------------------------------------------
# Filtro estricto final: solo se publica si el enlace FINAL es de Amazon ES/FR/IT
# (o un amzn.to que redirija a uno de ellos, ya resuelto) y lleva exactamente
# `tag=<AMAZON_TAG>` (un solo valor, el nuestro). Todo lo demas se descarta.
# ---------------------------------------------------------------------------
DOMINIOS_AMAZON_FINALES = ("amazon.es", "amazon.fr", "amazon.it")


def _host(url: str) -> str:
    try:
        return (urlparse(url).hostname or "").lower().removeprefix("www.")
    except Exception:
        return ""


def _host_pertenece(host: str, dominios: tuple[str, ...]) -> bool:
    return any(host == d or host.endswith("." + d) for d in dominios)


def resolver_enlace_corto(url: str) -> str | None:
    """Sigue la redireccion de un amzn.to y devuelve la URL final (o None)."""
    try:
        req = urllib.request.Request(
            url, headers={"User-Agent": "Mozilla/5.0 (bot-ofertas-telegram)"}, method="GET"
        )
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.geturl()
    except Exception:
        return None


def enlace_final_valido(url: str | None) -> bool:
    if not url:
        return False
    if not _host_pertenece(_host(url), DOMINIOS_AMAZON_FINALES):
        return False
    tags = [v for k, v in parse_qsl(urlparse(url).query, keep_blank_values=True) if k.lower() == "tag"]
    return tags == [config.AMAZON_TAG]


def oferta_atractiva(oferta: Oferta) -> bool:
    """
    Filtro de calidad: precio conocido y <= PRECIO_MAXIMO_EUR; si se conoce
    el precio anterior, descuento >= DESCUENTO_MINIMO_PCT. Sin precio
    conocido no se publica (nada de productos caros ni cebo), EXCEPTO las
    ofertas del radar de canales públicos de Telegram (fuente
    "telegram:..."), que no traen precio estructurado: esas entran igual
    y quedan contenidas por el límite por ejecución y el historial.
    """
    precio = oferta.precio_oferta
    if precio is None:
        return str(oferta.fuente).startswith("telegram:")
    if precio <= 0 or precio > config.PRECIO_MAXIMO_EUR:
        return False
    descuento = calcular_descuento(oferta.precio_anterior, precio)
    if descuento is not None and descuento < config.DESCUENTO_MINIMO_PCT:
        return False
    return True


def preparar_enlace_final(enlace: str) -> str | None:
    """
    Devuelve el enlace listo para publicar SOLO si es Amazon permitido con
    nuestro tag correctamente aplicado; en cualquier otro caso, None
    (la oferta se descarta y nunca se publica).
    """
    if not enlace:
        return None
    url = procesar_enlace(enlace)
    if _host_pertenece(_host(url), ("amzn.to",)):
        resuelto = resolver_enlace_corto(url)
        if not resuelto:
            return None
        url = procesar_enlace(resuelto)
    return url if enlace_final_valido(url) else None


def boton_ver_oferta(oferta: Oferta, url_final: str | None = None) -> dict:
    return {
        "inline_keyboard": [
            [{"text": "🛒 VER OFERTA", "url": url_final or procesar_enlace(oferta.enlace)}]
        ]
    }


# ---------------------------------------------------------------------------
# Envío a Telegram (solo stdlib: funciona sin instalar nada)
# ---------------------------------------------------------------------------
def _llamar_api(metodo: str, payload: dict) -> dict:
    url = f"https://api.telegram.org/bot{config.TELEGRAM_BOT_TOKEN}/{metodo}"
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detalle = e.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Telegram devolvió HTTP {e.code}: {detalle}") from e


def enviar_oferta(oferta: Oferta, url_final: str | None = None) -> None:
    texto = formatear_mensaje_html(oferta)
    base = {
        "chat_id": config.TELEGRAM_CHANNEL_ID,
        "reply_markup": boton_ver_oferta(oferta, url_final),
    }
    if oferta.imagen_url:
        _llamar_api("sendPhoto", {**base, "photo": oferta.imagen_url, "caption": texto, "parse_mode": "HTML"})
    else:
        _llamar_api("sendMessage", {**base, "text": texto, "parse_mode": "HTML"})


# ---------------------------------------------------------------------------
# Programa principal
# ---------------------------------------------------------------------------
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Publica ofertas nuevas en tu canal de Telegram.")
    parser.add_argument("--dry-run", action="store_true", help="No envía nada: solo muestra qué enviaría")
    parser.add_argument("--solo-manual", action="store_true", help="Solo leer cola_ofertas.json")
    parser.add_argument("--solo-rss", action="store_true", help="Solo leer los feeds RSS")
    parser.add_argument("--limpiar-cola", action="store_true", help="Quitar de la cola lo ya publicado")
    args = parser.parse_args(argv)

    ofertas = obtener_todas_ofertas(
        incluir_rss=not args.solo_manual,
        incluir_manual=not args.solo_rss,
        incluir_telegram=not args.solo_manual and not args.solo_rss,
    )
    historial = cargar_historial()
    nuevas = [o for o in ofertas if o.id not in historial]

    print(f"🔎 Ofertas encontradas: {len(ofertas)} | nuevas: {len(nuevas)}")
    if not nuevas:
        # Ejecución horaria sin novedades (los feeds no traen ofertas nuevas
        # de Amazon): terminar bien, sin error, y esperar a la siguiente hora.
        print("✅ Sin ofertas nuevas de Amazon en esta ejecución: nada que publicar, espero a la siguiente hora.")
        return 0

    if not args.dry_run:
        if not config.TELEGRAM_BOT_TOKEN:
            print("❌ Falta TELEGRAM_BOT_TOKEN en config.py (o en la variable de entorno).")
            print("   Crea el bot con @BotFather y pega el token en config.py.")
            return 1
        if not config.TELEGRAM_CHANNEL_ID:
            print("❌ Falta TELEGRAM_CHANNEL_ID en config.py (ej. @micanal).")
            return 1

    publicadas: list[Oferta] = []
    descartadas = 0
    mostradas = 0
    limite = int(
        getattr(config, "MAX_PUBLICACIONES_POR_EJECUCION", getattr(config, "MAX_POR_EJECUCION", 2))
    )
    print(f"🚦 Límite por ejecución: {limite} publicaciones")
    for oferta in nuevas:
        if oferta.id in historial:
            continue  # duplicado dentro de esta misma ejecución (mismo ASIN)
        if not args.dry_run and len(publicadas) >= limite:
            break
        if args.dry_run and mostradas >= limite:
            break
        # Filtro estricto: sin enlace final Amazon permitido con nuestro tag
        # correcto, la oferta se descarta y nunca se publica.
        enlace_final = preparar_enlace_final(oferta.enlace)
        if enlace_final is None:
            descartadas += 1
            print(f"🚫 Descartada (sin Amazon ES/FR/IT + tag validos): {oferta.titulo[:70]}")
            continue
        if not oferta_atractiva(oferta):
            descartadas += 1
            dto = calcular_descuento(oferta.precio_anterior, oferta.precio_oferta)
            print(f"🚫 Descartada (no atractiva: precio={oferta.precio_oferta} dto={dto}%): {oferta.titulo[:60]}")
            continue
        if args.dry_run:
            print("\n--- DRY-RUN (no se envía) ---")
            print(formatear_mensaje_html(oferta))
            print(f"🔗 Botón VER OFERTA → {enlace_final}")
            print(f"🖼️ Imagen: {oferta.imagen_url}")
            mostradas += 1
            continue
        if publicadas:
            # Pausa entre publicaciones seguidas (evita FloodWait de Telegram).
            time.sleep(3)
        try:
            enviar_oferta(oferta, enlace_final)
        except Exception as e:
            print(f"❌ Error publicando «{oferta.titulo}»: {e}")
            continue
        print(f"✅ Publicada: {oferta.titulo}")
        historial.add(oferta.id)
        publicadas.append(oferta)
        guardar_historial(historial)  # guardar tras cada envío por si se corta
    print(f"🚫 Descartadas por filtro Amazon+tag: {descartadas}")

    if args.limpiar_cola and publicadas:
        quitar_de_cola(publicadas)
        print("🧹 Cola limpiada.")

    return 0


if __name__ == "__main__":
    sys.exit(main())
