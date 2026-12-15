# 📲 Instagram Kit

Genera material listo para subir a Instagram (Reel/Historia) desde las
últimas ofertas publicadas en `../historial.json`.

```bash
pip install -r ../requirements.txt   # incluye Pillow
python generar_post_ig.py              # última oferta (con red: RSS/manual/radar)
python generar_post_ig.py --cantidad 3 # últimas 3
python generar_post_ig.py --asin B0XXXXXXXXXX
python generar_post_ig.py --sin-red    # solo historial, sin consultar fuentes
```

Salida en `salida/` (ignorado por git):

- `post_instagram.png` — imagen vertical 1080×1920 con fondo degradado,
  título del producto, precio anterior tachado, precio de oferta en grande,
  % de descuento y botón «📲 ENLACE EN MI BIO (@NOVASHOPOFICIAL)».
- `caption_ig.txt` — texto ES/PT con llamada a la acción («Comenta OFERTA o
  entra directo al enlace de mi perfil») y 15 hashtags de compras/descuentos
  de España y Portugal.

Si pidieras varias (`--cantidad N`), los archivos llevan sufijo `_01`, `_02`…
El historial solo guarda IDs (sin título ni precio), así que si la oferta ya
no está en las fuentes actuales, el post se genera genérico con el ASIN.
