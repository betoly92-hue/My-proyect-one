# 🛒 Bot de Ofertas para Telegram (España y Portugal)

Publica automáticamente chollos en tu canal público de Telegram:

- Lee ofertas de **feeds RSS públicos**: Chollometro, Blogdechollos y Ofertitas
  (lista `RSS_FEEDS` en `config.py`; ninguna de las tres publica feed por
  categoría Amazon — verificado que esas rutas dan 404 —, así que se lee el
  feed general y el bot se queda solo con lo de Amazon, rescatando el ASIN
  de cada sitio: `/visit` en Chollometro, `/salir/<id>/` en Blogdechollos y
  `/tienda/?asin=` en Ofertitas). Puedes añadir más feeds con la variable
  de entorno `RSS_FEEDS_EXTRA` (separados por comas).
- Prioriza lo de **Navidad** (regalos, tecnología, hogar y juguetes) y, dentro
  de cada grupo, el mayor descuento.
- Acepta **ofertas manuales** pegadas a mano en `cola_ofertas.json`.
- Añade **automáticamente tu etiqueta de afiliado de Amazon** (`?tag=novashop0f2-21`).
- Soporta enlaces de referido de **Temu, Shein y Hacoo** (configurables).
- Formatea mensajes bonitos en HTML con etiqueta según descuento
  (`🔥 CHOLLAZO NAVIDAD` si es ≥40%, `⚡ OFERTA FLASH AMAZON` si es ≥30%),
  precio anterior tachado, precio actual y ahorro exacto en € y %, y botón
  inline **🛒 VER OFERTA**.
- Detecta el **doble descuento** (rebaja + cupón/código/promoción extra,
  2ª unidad…) por palabras clave en el título/descripción y lo destaca con
  la cabecera `🎟️🔥 ¡DOBLE DESCUENTO EN AMAZON!` y el truco de la casilla
  «Aplicar cupón» antes del botón.
- Si en una ejecución horaria no hay ofertas nuevas de Amazon, termina sin
  error y espera a la siguiente hora.
- **No repite ofertas**: guarda los IDs ya publicados en `historial.json`.

```
bot_ofertas_telegram/
├── config.py            # ← TU token, tu canal y tus afiliados van aquí
├── afiliados.py         # tag de Amazon + referidos Temu/Shein/Hacoo
├── buscador.py          # RSS (Chollometro) + cola manual
├── publicar.py          # envía al canal, sin duplicados
├── cola_ofertas.json    # tus ofertas manuales (empieza vacía)
├── cola_ofertas.ejemplo.json  # ejemplo de formato
├── historial.json       # IDs ya publicados (no tocar a mano)
└── requirements.txt
```

## 1. Crear el bot en @BotFather

1. Abre Telegram y busca **`@BotFather`**.
2. Envía `/newbot` y responde:
   - **Nombre** del bot (ej. `Bot Ofertas Novashop`).
   - **Usuario** del bot: debe acabar en `bot` (ej. `novashop_ofertas_bot`).
3. BotFather te dará el **token**, algo como `123456789:AAE...`. Guárdalo.
4. Crea tu canal público (o usa uno existente) de España/Portugal y entra en:
   **Ajustes del canal → Administradores → Añadir administrador** y elige tu bot.
   Dale permiso para **publicar mensajes**. Sin esto, Telegram rechazará los envíos.
5. (Opcional) Con `/setuserpic`, `/setdescription` etc. puedes darle imagen y descripción.

## 2. Configurar `config.py`

Abre `config.py` y rellena:

```python
TELEGRAM_BOT_TOKEN = "123456789:AAE..."   # el token de @BotFather
TELEGRAM_CHANNEL_ID = "@micanal"          # tu canal público (con @)
AMAZON_TAG = "novashop0f2-21"             # ya viene puesto ✅
```

Temu / Shein / Hacoo (opcional, déjalo vacío si aún no tienes afiliación):

```python
# Opción A — plantilla con {url}:
TEMU_AF_LINK = "https://temu.to/tu_codigo?url={url}"
# Opción B — parámetro nombre/valor que te haya dado la tienda:
SHEIN_AF_PARAM_NOMBRE = "referral_code"
SHEIN_AF_PARAM_VALOR = "tu_codigo"
# Hacoo igual: HACOO_AF_LINK / HACOO_AF_PARAM_NOMBRE / HACOO_AF_PARAM_VALOR
```

> También puedes usar variables de entorno (`TELEGRAM_BOT_TOKEN`, etc.) y dejar
> `config.py` sin tocar.

`nota_cupon` es un texto libre opcional para decir cuánto descuenta el cupón
extra (ej. `"Marca cupón de 15 € extra"`); si lo rellenas —o si pones
`cupon`—, la oferta se marca como doble descuento y el mensaje lleva la
cabecera `🎟️🔥 ¡DOBLE DESCUENTO EN AMAZON!` y el aviso de la casilla
«Aplicar cupón». También puedes forzar la marca con `"doble_descuento": true`.

## 3. (Opcional) Añadir ofertas manuales

Edita `cola_ofertas.json` y pega tus ofertas. Solo `titulo` y `enlace` son
obligatorios; si el enlace es de Amazon, el `tag` se pone solo aunque ya
traiga otro (se limpia el anterior):

```json
[
  {
    "titulo": "Auriculares Bluetooth con cancelación de ruido",
    "precio_anterior": 59.99,
    "precio_oferta": 29.99,
    "cupon": "OFERTA10",
    "nota_cupon": "Marca cupón de 15 € extra",
    "imagen_url": "https://ejemplo.com/foto.jpg",
    "enlace": "https://www.amazon.es/dp/B0XXXX?tag=otro-21"
  }
]
```

Hay un ejemplo completo en `cola_ofertas.ejemplo.json`.

## 4. Ejecutar

Requisitos: Python 3.10 o superior. El bot funciona solo con la librería
estándar; para mejorar el parseo de RSS puedes instalar las dependencias:

```bash
cd bot_ofertas_telegram
pip install -r requirements.txt   # opcional
```

Probar **sin enviar nada** (muestra los mensajes tal como quedarían):

```bash
python publicar.py --dry-run
```

Publicar de verdad (RSS + cola manual):

```bash
python publicar.py
```

Otras opciones:

```bash
python publicar.py --solo-manual     # solo cola_ofertas.json
python publicar.py --solo-rss        # solo Chollometro y demás feeds
python publicar.py --limpiar-cola    # quita de la cola lo ya publicado
```

Cada ejecución publica como máximo `MAX_PUBLICACIONES_POR_EJECUCION` ofertas
(en `config.py`, 2 por defecto) para no spamear el canal, y guarda cada ID en
`historial.json` en cuanto se publica. Si borras un ID de `historial.json`,
esa oferta se volverá a publicar la próxima vez.

## Radar de canales públicos de Telegram (opcional)

En `config.py` puedes poner canales públicos de referencia (sin `@`):

```python
CANALES_TELEGRAM_REFERENCIA = ["chollosamazon", "ofertas_ejemplo"]
```

El bot lee su vista previa web pública (`https://t.me/s/{canal}`, sin iniciar
sesión ni usar Telethon), rescata solo los enlaces de Amazon (`amazon.es/.fr/.it`
o acortadores `amzn.to`/`amzn.eu`, siguiendo la redirección en estos últimos),
extrae el ASIN y reconstruye siempre la URL limpia
`https://www.amazon.es/dp/{ASIN}?tag=novashop0f2-21`. No copia textos ni
imágenes del canal original (el título sale del slug de la URL de Amazon y la
oferta va sin foto) y descarta lo que no sea Amazon o no tenga ASIN válido.
Estas ofertas no traen precio, así que entran tras las del RSS/manual y quedan
contenidas por el límite por ejecución y por `historial.json`. Vacío = radar
desactivado.

## 5. Automatizarlo (que publique solo cada hora)

En Linux/macOS, con `crontab -e`:

```cron
0 * * * * cd /ruta/a/bot_ofertas_telegram && /usr/bin/python3 publicar.py >> bot.log 2>&1
```

En Windows, programa una tarea con el **Programador de tareas** que ejecute
`python publicar.py` en esa carpeta cada hora. En un servidor, lo mismo con
`systemd-timer` o un bucle `while true; do python publicar.py; sleep 3600; done`.

## Notas de afiliación

- **Amazon ES/FR/IT**: cualquier enlace (traiga el tag que traiga) sale con
  `?tag=novashop0f2-21`. El resto de parámetros útiles se conserva.
- **Temu / Shein / Hacoo**: si configuras la plantilla o el parámetro en
  `config.py`, se aplican a los enlaces de esas tiendas; si no, se publican
  tal cual. No inventes códigos: usa solo los de tu propio programa de afiliados.
- Revisa las condiciones de cada programa de afiliados antes de publicar
  enlaces en un canal público.
