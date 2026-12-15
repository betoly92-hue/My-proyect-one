# -*- coding: utf-8 -*-
"""
Generador de material para Instagram a partir de las últimas ofertas
publicadas en `historial.json`.

Para cada oferta elegida crea en `salida/` (por defecto):
  - `post_instagram.png`: imagen vertical 1080x1920 (Reel/Historia) con
    fondo degradado, título del producto, precio anterior tachado, precio
    de oferta en grande, % de descuento y botón «ENLACE EN MI BIO».
  - `caption_ig.txt`: texto ES/PT con llamada a la acción («Comenta OFERTA…»)
    y 15 hashtags de compras/descuentos de España y Portugal.

Cómo elige las ofertas (en este orden):
  1. Las que sigan vivas en las fuentes actuales (manual + RSS + radar de
     Telegram, vía buscador.obtener_todas_ofertas) y estén en el historial.
  2. ASIN sueltos del final de `historial.json` (el historial guarda IDs
     ordenados, sin fechas; con título genérico y sin precios).

Uso:
    python generar_post_ig.py                # última oferta (con red)
    python generar_post_ig.py --cantidad 3   # últimas 3
    python generar_post_ig.py --asin B0XXXX  # una concreta
    python generar_post_ig.py --sin-red      # sin RSS/radar: solo historial

Requiere Pillow (ver requirements.txt). Sin red devuelve la oferta genérica.
"""
import argparse
import re
import sys
from pathlib import Path

RAIZ_BOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ_BOT))

from PIL import Image, ImageDraw, ImageFont  # noqa: E402

import buscador  # noqa: E402
import publicar  # noqa: E402
from buscador import Oferta  # noqa: E402

ANCHO, ALTO = 1080, 1920
TEXTO_BOTON = "📲 ENLACE EN MI BIO (@NOVASHOPOFICIAL)"

# Exactamente 15 hashtags de compras/descuentos (España + Portugal).
HASHTAGS_IG = (
    "#Chollos", "#OfertasAmazon", "#Descuentos", "#Promocoes", "#Ofertas",
    "#Promociones", "#OfertaDoDia", "#Ahorro", "#Poupanca", "#Compras",
    "#ComprasOnline", "#AmazonES", "#OfertasPortugal", "#ChollosES",
    "#ChollosPT",
)

# ---------------------------------------------------------------------------
# Elección de ofertas desde historial.json
# ---------------------------------------------------------------------------
def cargar_ids_historial(ruta: str | Path) -> list[str]:
    import json

    ruta = Path(ruta)
    if not ruta.exists():
        return []
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return []
    return [str(x) for x in datos] if isinstance(datos, list) else []


def elegir_ofertas(
    cantidad: int = 1,
    historial: str | Path | None = None,
    usar_red: bool = True,
    asin: str | None = None,
) -> list[Oferta]:
    """Últimas ofertas publicadas (ver docstring del módulo para el orden)."""
    ids = cargar_ids_historial(historial or (RAIZ_BOT / "historial.json"))
    ids_set = set(ids)

    if usar_red:
        try:
            conocidas = buscador.obtener_todas_ofertas()
        except Exception as e:  # sin red/fuentes: se sigue solo con el historial
            print(f"⚠️  Sin fuentes actuales ({e}); uso solo historial.json.")
            conocidas = buscador.leer_cola_manual()
    else:
        conocidas = buscador.leer_cola_manual()

    elegidas: list[Oferta] = []
    vistos: set[str] = set()

    def anadir(oferta: Oferta):
        if oferta.id not in vistos and len(elegidas) < cantidad:
            vistos.add(oferta.id)
            elegidas.append(oferta)

    if asin:
        objetivo = f"asin:{asin.upper()}"
        for oferta in conocidas:
            if oferta.id == objetivo:
                anadir(oferta)
        if not elegidas:
            elegidas.append(
                Oferta(
                    titulo=f"Oferta en Amazon ({asin.upper()})",
                    enlace=buscador.url_amazon_limpia(asin.upper()),
                    fuente="historial",
                    id=objetivo,
                )
            )
        return elegidas

    # 1) Conocidas (con título/precio) que ya se publicaron, en orden de fuente.
    for oferta in conocidas:
        if oferta.id in ids_set:
            anadir(oferta)
    # 2) Relleno desde el final del historial (solo IDs con ASIN reutilizable).
    for oid in reversed(ids):
        if len(elegidas) >= cantidad:
            break
        if oid in vistos or not oid.startswith("asin:"):
            continue
        codigo = oid.removeprefix("asin:")
        anadir(
            Oferta(
                titulo=f"Oferta en Amazon ({codigo})",
                enlace=buscador.url_amazon_limpia(codigo),
                fuente="historial",
                id=oid,
            )
        )
    return elegidas


# ---------------------------------------------------------------------------
# Imagen vertical 1080x1920 (Pillow)
# ---------------------------------------------------------------------------
_RUTAS_BOLD = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
    r"C:\Windows\Fonts\arialbd.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
)
_RUTAS_NORMAL = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
    r"C:\Windows\Fonts\arial.ttf",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
)


def _fuente(size: int, bold: bool = False) -> ImageFont.ImageFont:
    for ruta in (_RUTAS_BOLD if bold else _RUTAS_NORMAL):
        try:
            return ImageFont.truetype(ruta, size)
        except (OSError, TypeError):
            continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # Pillow antiguo sin tamaño
        return ImageFont.load_default()


def _crear_fondo() -> Image.Image:
    """Degradado vertical morado → naranja con círculos decorativos suaves."""
    arriba, medio, abajo = (26, 11, 64), (98, 31, 140), (255, 81, 47)
    img = Image.new("RGB", (ANCHO, ALTO))
    draw = ImageDraw.Draw(img)
    mitad = ALTO // 2
    for y in range(ALTO):
        if y < mitad:
            t = y / mitad
            c1, c2 = arriba, medio
        else:
            t = (y - mitad) / mitad
            c1, c2 = medio, abajo
        color = tuple(round(a + (b - a) * t) for a, b in zip(c1, c2))
        draw.line([(0, y), (ANCHO, y)], fill=color)
    # Círculos decorativos translúcidos
    capa = Image.new("RGBA", (ANCHO, ALTO), (0, 0, 0, 0))
    d = ImageDraw.Draw(capa)
    d.ellipse([-260, -180, 420, 500], fill=(255, 255, 255, 26))
    d.ellipse([760, 1150, 1320, 1710], fill=(255, 209, 102, 30))
    d.ellipse([820, -160, 1240, 260], fill=(255, 81, 47, 32))
    return Image.alpha_composite(img.convert("RGBA"), capa).convert("RGB")


def _envolver(draw: ImageDraw.ImageDraw, texto: str, font, ancho_max: int, max_lineas: int) -> list[str]:
    palabras = (texto or "").split()
    lineas: list[str] = []
    actual = ""
    for palabra in palabras:
        prueba = f"{actual} {palabra}".strip()
        if draw.textlength(prueba, font=font) <= ancho_max:
            actual = prueba
        else:
            if actual:
                lineas.append(actual)
            actual = palabra
    if actual:
        lineas.append(actual)
    if len(lineas) > max_lineas:
        lineas = lineas[:max_lineas]
        lineas[-1] = lineas[-1].rstrip(" ,.;:") + "…"
        while lineas[-1] != "…" and draw.textlength(lineas[-1], font=font) > ancho_max:
            lineas[-1] = lineas[-1][:-2].rstrip() + "…"
    return lineas


_RUTAS_EMOJI = (
    "/usr/share/fonts/truetype/noto/NotoColorEmoji.ttf",
    "/System/Library/Fonts/Apple Color Emoji.ttc",
    r"C:\Windows\Fonts\seguiemj.ttf",
)


def _fuente_emoji():
    """Fuente de emoji en color si el sistema tiene una; si no, None."""
    for ruta in _RUTAS_EMOJI:
        try:
            return ImageFont.truetype(ruta, 109)  # NotoColorEmoji: tamaño bitmap único
        except (OSError, TypeError):
            continue
    return None


def _dibujar_boton(draw, y_boton: int, alto_boton: int, fill_texto) -> None:
    """Botón pastilla inferior. Dibuja 📲 con fuente emoji si hay; si no, ☎
    (DejaVu sí lo contiene y se ve como teléfono; el texto completo con 📲
    queda en TEXTO_BOTON)."""
    margen = 60
    draw.rounded_rectangle(
        [margen, y_boton, ANCHO - margen, y_boton + alto_boton],
        radius=alto_boton // 2,
        fill=(255, 255, 255),
    )
    resto = "ENLACE EN MI BIO (@NOVASHOPOFICIAL)"
    font_emoji = _fuente_emoji()
    emoji = "📲" if font_emoji else "☎"
    font_emoji_usar = font_emoji or None
    size = 46
    font_boton = _fuente(size, True)
    if font_emoji_usar is None:
        while size > 26 and draw.textlength(f"{emoji} {resto}", font=font_boton) > ANCHO - 2 * margen - 70:
            size -= 2
            font_boton = _fuente(size, True)
        _centrado(draw, y_boton + (alto_boton - sum(font_boton.getmetrics())) / 2, f"{emoji} {resto}", font_boton, fill_texto)
        return
    while size > 26 and draw.textlength(resto, font=font_boton) > ANCHO - 2 * margen - 220:
        size -= 2
        font_boton = _fuente(size, True)
    ancho_total = draw.textlength(emoji, font=font_emoji_usar) + 18 + draw.textlength(resto, font=font_boton)
    x = (ANCHO - ancho_total) / 2
    centro_y = y_boton + alto_boton / 2
    draw.text((x, centro_y), emoji, font=font_emoji_usar, anchor="lm", embedded_color=True)
    draw.text((x + draw.textlength(emoji, font=font_emoji_usar) + 18, centro_y), resto, font=font_boton, fill=fill_texto, anchor="lm")


def _centrado(draw, y: int, texto: str, font, fill) -> float:
    ancho = draw.textlength(texto, font=font)
    draw.text(((ANCHO - ancho) / 2, y), texto, font=font, fill=fill)
    return ancho


def generar_imagen(oferta: Oferta, ruta: str | Path) -> Path:
    """Crea la imagen vertical (Reel/Historia) del post de Instagram."""
    descuento = buscador.descuento_pct(oferta)
    etiqueta = publicar.etiqueta_descuento(descuento) or "OFERTA AMAZON"
    img = _crear_fondo()
    draw = ImageDraw.Draw(img)
    blanco = (255, 255, 255)
    amarillo = (255, 209, 102)
    gris = (225, 220, 235)

    # Etiqueta superior
    _centrado(draw, 130, etiqueta.replace("🔥 ", "").replace("⚡ ", "").replace("💸 ", ""), _fuente(52, True), amarillo)

    # Título limpio (máx. 4 líneas)
    font_titulo = _fuente(68, True)
    y = 280
    for linea in _envolver(draw, oferta.titulo, font_titulo, ANCHO - 180, 4):
        _centrado(draw, y, linea, font_titulo, blanco)
        y += 88

    # Precio anterior tachado
    y = max(y + 60, 760)
    if oferta.precio_anterior is not None:
        texto_anterior = publicar.formatear_precio(oferta.precio_anterior)
        font_anterior = _fuente(58)
        ancho_ant = _centrado(draw, y, texto_anterior, font_anterior, gris)
        x0 = (ANCHO - ancho_ant) / 2
        draw.line([(x0 - 8, y + 34), (x0 + ancho_ant + 8, y + 34)], fill=(255, 60, 60), width=7)
        y += 90

    # Precio de oferta en grande
    if oferta.precio_oferta is not None:
        _centrado(draw, y, publicar.formatear_precio(oferta.precio_oferta), _fuente(150, True), blanco)
        y += 190
    else:
        _centrado(draw, y + 40, "Ver precio en Amazon", _fuente(64, True), blanco)
        y += 150

    # Porcentaje de descuento destacado
    if descuento:
        _centrado(draw, y, f"-{descuento}% DE DESCUENTO", _fuente(62, True), amarillo)

    # Marca del canal en el hueco central inferior
    _centrado(draw, ALTO - 560, "@NOVASHOPOFICIAL", _fuente(46, True), blanco)

    # Botón inferior: «📲 ENLACE EN MI BIO (@NOVASHOPOFICIAL)»
    _dibujar_boton(draw, ALTO - 260, 140, (26, 11, 64))

    ruta = Path(ruta)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    img.save(ruta, format="PNG")
    return ruta


# ---------------------------------------------------------------------------
# Caption para Instagram (ES/PT, llamada a la acción, 15 hashtags)
# ---------------------------------------------------------------------------
def generar_caption(oferta: Oferta) -> str:
    descuento = buscador.descuento_pct(oferta)
    lineas = [f"🔥 {oferta.titulo}"]
    if oferta.precio_oferta is not None and oferta.precio_anterior is not None:
        dto = f" ¡-{descuento}%!" if descuento else ""
        lineas.append(
            f"💸 Ahora {publicar.formatear_precio(oferta.precio_oferta)} "
            f"(antes {publicar.formatear_precio(oferta.precio_anterior)}){dto}"
        )
    elif oferta.precio_oferta is not None:
        lineas.append(f"💸 Ahora {publicar.formatear_precio(oferta.precio_oferta)}")
    else:
        lineas.append("💸 Precio actualizado en el enlace de mi perfil.")
    lineas += [
        "",
        "🗨️ Comenta OFERTA o entra directo al enlace de mi perfil",
        "PT 👉 Comenta OFERTA ou entra direto no link do meu perfil",
        publicar.pie_mensaje().replace("📲", "📲 Comparte / Partilha 👇"),
        "",
        " ".join(HASHTAGS_IG),
    ]
    return "\n".join(lineas) + "\n"


def generar_post(oferta: Oferta, carpeta: Path, sufijo: str = "") -> tuple[Path, Path]:
    """Genera imagen + caption de una oferta en `carpeta`. Devuelve las rutas."""
    carpeta = Path(carpeta)
    carpeta.mkdir(parents=True, exist_ok=True)
    ruta_img = generar_imagen(oferta, carpeta / f"post_instagram{sufijo}.png")
    ruta_caption = carpeta / f"caption_ig{sufijo}.txt"
    ruta_caption.write_text(generar_caption(oferta), encoding="utf-8")
    return ruta_img, ruta_caption


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Post de Instagram desde historial.json")
    parser.add_argument("--cantidad", type=int, default=1, help="Número de ofertas (defecto: 1)")
    parser.add_argument("--historial", default=str(RAIZ_BOT / "historial.json"))
    parser.add_argument("--salida", default=str(Path(__file__).resolve().parent / "salida"))
    parser.add_argument("--asin", default=None, help="Generar el post de un ASIN concreto")
    parser.add_argument("--sin-red", action="store_true", help="No consultar RSS/radar; solo historial")
    args = parser.parse_args(argv)

    ofertas = elegir_ofertas(
        cantidad=max(1, args.cantidad), historial=args.historial,
        usar_red=not args.sin_red, asin=args.asin,
    )
    if not ofertas:
        print("❌ Sin ofertas en historial.json para generar el post.")
        return 1
    salida = Path(args.salida)
    for i, oferta in enumerate(ofertas, start=1):
        sufijo = "" if len(ofertas) == 1 else f"_{i:02d}"
        ruta_img, ruta_caption = generar_post(oferta, salida, sufijo)
        print(f"✅ {oferta.titulo[:60]}")
        print(f"   🖼️ {ruta_img}")
        print(f"   ✍️ {ruta_caption}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
