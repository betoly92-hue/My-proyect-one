# -*- coding: utf-8 -*-
"""
Configuración del bot de ofertas de Telegram.

IMPORTANTE: rellena las variables vacías de abajo con tus datos.
También puedes ahorrarte editar este archivo usando variables de entorno
(TELEGRAM_BOT_TOKEN, TELEGRAM_CHANNEL_ID, ...), que tienen prioridad.
"""

import os

# ---------------------------------------------------------------------------
# Telegram
# ---------------------------------------------------------------------------
# Token que te da @BotFather al crear el bot. Ej: "123456789:AAE..."
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")

# Canal público donde se publicarán las ofertas. Ej: "@micanal" o "-1001234567890"
TELEGRAM_CHANNEL_ID = os.getenv("TELEGRAM_CHANNEL_ID", "@NOVASHOPOFICIAL")

# ---------------------------------------------------------------------------
# Amazon Afiliados
# ---------------------------------------------------------------------------
# Tu etiqueta de afiliado de Amazon ES. Se añade automáticamente a TODOS
# los enlaces de amazon.es / amazon.fr / amazon.it como ?tag=novashop0f2-21
AMAZON_TAG = os.getenv("AMAZON_TAG", "novashop0f2-21")

# ---------------------------------------------------------------------------
# Temu / Shein / Hacoo (afiliación / referidos)
# ---------------------------------------------------------------------------
# Deja estos campos vacíos si aún no tienes cuenta de afiliado.
# Hay dos formas de usarlos (en afiliados.py se aplica en este orden):
#
#  1) PLANTILLA: pega tu enlace de afiliado usando {url} donde debe ir
#     la URL de la oferta. Ejemplo:
#        TEMU_AF_LINK = "https://temu.to/tu_codigo?url={url}"
#
#  2) PARÁMETRO: nombre y valor del parámetro de referido que Temu/Shein/Hacoo
#     te hayan dado. Ejemplo:
#        SHEIN_AF_PARAM_NOMBRE = "referral_code"
#        SHEIN_AF_PARAM_VALOR  = "tu_codigo"
#
# Si dejas todo vacío, los enlaces de esas tiendas se publican tal cual,
# sin modificar.

# --- Temu ---
TEMU_AF_LINK = os.environ.get("TEMU_AF_LINK", "")
TEMU_AF_PARAM_NOMBRE = os.environ.get("TEMU_AF_PARAM_NOMBRE", "")
TEMU_AF_PARAM_VALOR = os.environ.get("TEMU_AF_PARAM_VALOR", "")
# Código de referido de la app de Temu (por si te lo dan suelto)
TEMU_CODIGO_REFERIDO = os.environ.get("TEMU_CODIGO_REFERIDO", "")

# --- Shein ---
SHEIN_AF_LINK = os.environ.get("SHEIN_AF_LINK", "")
SHEIN_AF_PARAM_NOMBRE = os.environ.get("SHEIN_AF_PARAM_NOMBRE", "")
SHEIN_AF_PARAM_VALOR = os.environ.get("SHEIN_AF_PARAM_VALOR", "")
SHEIN_CODIGO_REFERIDO = os.environ.get("SHEIN_CODIGO_REFERIDO", "")

# --- Hacoo ---
HACOO_AF_LINK = os.environ.get("HACOO_AF_LINK", "")
HACOO_AF_PARAM_NOMBRE = os.environ.get("HACOO_AF_PARAM_NOMBRE", "")
HACOO_AF_PARAM_VALOR = os.environ.get("HACOO_AF_PARAM_VALOR", "")
HACOO_CODIGO_REFERIDO = os.environ.get("HACOO_CODIGO_REFERIDO", "")

# ---------------------------------------------------------------------------
# Fuentes de ofertas (RSS)
# ---------------------------------------------------------------------------
# Feeds públicos de chollos. Puedes añadir o quitar los que quieras.
RSS_FEEDS = [
    # Chollometro (España): /rss redirige a /rss/nuevos (la antigua /feed da 404)
    "https://www.chollometro.com/rss/nuevos",
    # Chollometro Portugal: sin feed publico localizado (los candidatos dan 404);
    # si encuentras uno valido, añádelo aqui.
]

# Archivos locales (relativos a esta carpeta)
COLA_OFERTAS_PATH = "cola_ofertas.json"
HISTORIAL_PATH = "historial.json"

# Máximo de ofertas a publicar por ejecución (para no spamear el canal)
MAX_POR_EJECUCION = 10

# Filtro de atractivo: solo productos con precio conocido dentro de este rango
# y, cuando se conoce el precio anterior, con al menos este descuento (%).
PRECIO_MAXIMO_EUR = 100
DESCUENTO_MINIMO_PCT = 30
