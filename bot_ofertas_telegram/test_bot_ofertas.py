# -*- coding: utf-8 -*-
"""Tests del bot de ofertas (unittest, sin red): ejecutable con
`python -m unittest` o con pytest desde esta carpeta."""

import importlib.util
import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import buscador
import publicar
from buscador import Oferta


def oferta_ejemplo(**kwargs) -> Oferta:
    datos = dict(
        titulo="LEGO Star Wars Casco Mandaloriano",
        enlace="https://www.amazon.es/dp/B0CASSIN12",
        precio_anterior=99.99,
        precio_oferta=49.99,
    )
    datos.update(kwargs)
    return Oferta(**datos)


class TestEtiquetaYMensaje(unittest.TestCase):
    def test_etiquetas_segun_descuento(self):
        self.assertEqual(publicar.etiqueta_descuento(50), "🔥 CHOLLAZO NAVIDAD")
        self.assertEqual(publicar.etiqueta_descuento(40), "🔥 CHOLLAZO NAVIDAD")
        self.assertEqual(publicar.etiqueta_descuento(39), "⚡ OFERTA FLASH AMAZON")
        self.assertEqual(publicar.etiqueta_descuento(30), "⚡ OFERTA FLASH AMAZON")
        self.assertIsNone(publicar.etiqueta_descuento(None))

    def test_mensaje_muestra_precio_tachado_y_ahorro_exacto(self):
        mensaje = publicar.formatear_mensaje_html(oferta_ejemplo())
        self.assertIn("<s>99,99 €</s>", mensaje)
        self.assertIn("<b>49,99 €</b>", mensaje)
        self.assertIn("Ahorras 50,00 € (-50%)", mensaje)
        self.assertIn("🔥 CHOLLAZO NAVIDAD", mensaje)

    def test_mensaje_sin_precio_anterior_no_rompe(self):
        mensaje = publicar.formatear_mensaje_html(oferta_ejemplo(precio_anterior=None))
        self.assertIn("<b>49,99 €</b>", mensaje)
        self.assertNotIn("<s>", mensaje)


class TestHashtagsYPie(unittest.TestCase):
    def test_siempre_incluye_hashtags_base(self):
        linea = publicar.hashtags_para_oferta(oferta_ejemplo(titulo="Producto cualquiera XYZ"))
        for tag in ("#Chollos", "#OfertasAmazon", "#Descuentos", "#Promocoes"):
            self.assertIn(tag, linea)

    def test_hashtags_segun_producto_es_y_pt(self):
        linea = publicar.hashtags_para_oferta(oferta_ejemplo())  # LEGO (juguetes)
        for tag in ("#Juguetes", "#Brinquedos", "#LEGO", "#Navidad", "#Natal"):
            self.assertIn(tag, linea)
        # Sin repetidos
        tags = linea.split()
        self.assertEqual(len(tags), len(set(tags)))
        self.assertLessEqual(len(tags), 10)

        tecnologia = publicar.hashtags_para_oferta(
            oferta_ejemplo(titulo="Auriculares Bluetooth con cancelación de ruido")
        )
        for tag in ("#Tecnologia", "#Auriculares", "#FonesDeOuvido"):
            self.assertIn(tag, tecnologia)

        hogar = publicar.hashtags_para_oferta(
            oferta_ejemplo(titulo="Robot de cocina multifunción para el hogar")
        )
        for tag in ("#Hogar", "#Cocina", "#Cozinha"):
            self.assertIn(tag, hogar)

    def test_mensaje_termina_en_hashtags_y_pie(self):
        mensaje = publicar.formatear_mensaje_html(oferta_ejemplo())
        canal = publicar.config.TELEGRAM_CHANNEL_ID or "@NOVASHOPOFICIAL"
        self.assertTrue(mensaje.endswith(f"📲 Más chollos diarios en {canal}"))
        self.assertIn("#Chollos #OfertasAmazon #Descuentos #Promocoes", mensaje)
        # La línea de hashtags va justo antes del pie
        lineas = mensaje.splitlines()
        self.assertTrue(lineas[-2].startswith("#Chollos"))


class TestExtraccionPrecios(unittest.TestCase):
    def test_titulo_blogdechollos_no_confunde_ahorro_con_precio(self):
        titulo = "Citizen Racing Chronograph: 177,31€ en Amazon, 39,50€ menos que antes"
        anterior, oferta = buscador.extraer_precios_del_titulo(titulo)
        self.assertIsNone(anterior)
        self.assertEqual(oferta, 177.31)
        self.assertEqual(buscador.extraer_ahorro_eur(titulo), 39.50)

    def test_descuento_pct_formatos(self):
        self.assertEqual(buscador.extraer_descuento_pct("Oral-B por sólo 29,95€ (-40%)"), 40)
        self.assertEqual(
            buscador.extraer_descuento_pct("El Xiaomi Redmi Watch 6 recorta un 32% en Amazon"), 32
        )
        self.assertEqual(
            buscador.extraer_descuento_pct("Death Stranding 2 tiene un 58% de descuento"), 58
        )
        self.assertIsNone(buscador.extraer_descuento_pct("Juego sin descuento anunciado"))

    def test_procesar_item_deriva_precio_anterior_desde_porcentaje(self):
        titulo = "El Xiaomi Redmi Watch 6 recorta un 32% en Amazon y se queda en 74,30€"
        with mock.patch.object(
            buscador, "obtener_enlace_directo", return_value="https://www.amazon.es/dp/B0EXAMPLE1"
        ):
            oferta = buscador._procesar_item(
                titulo=titulo,
                enlace="https://www.blogdechollos.com/ofertas/xiaomi-redmi-watch-6-2116648/",
                html_resumen="",
                html_completo="",
                imagenes=[None],
                categorias=["Electrónica"],
                merchant="",
                url_feed="https://www.blogdechollos.com/feed/",
            )
        self.assertIsNotNone(oferta)
        self.assertEqual(oferta.precio_oferta, 74.30)
        self.assertEqual(oferta.precio_anterior, 109.26)  # 74,30 / (1 - 0,32)
        self.assertEqual(oferta.id, "asin:B0EXAMPLE1")
        self.assertEqual(oferta.categoria, "📱 Tecnología")


class TestDobleDescuento(unittest.TestCase):
    def test_detecta_palabras_clave(self):
        for texto in [
            "Auriculares con cupón de 10 € extra",
            "Usa el código OFERTA10 al pagar",
            "con cupon del 5%",
            "aplica este codigo en el carrito",
            "descuento extra del 10% adicional",
            "Pack 2ª unidad al 50%",
            "segunda unidad gratis",
            "en promoción hasta fin de existencias",
            "ahorra 15 € más con este cupón",
        ]:
            self.assertTrue(buscador.detectar_doble_descuento(texto), texto)
        self.assertFalse(buscador.detectar_doble_descuento("Oferta normal sin más"))
        self.assertFalse(buscador.detectar_doble_descuento(""))
        # "extra" sin contexto de descuento no cuenta (p. ej. contenido del juego)
        self.assertFalse(
            buscador.detectar_doble_descuento("Reúne los capítulos extra de la Edición definitiva")
        )
        self.assertTrue(buscador.detectar_doble_descuento("llévate un 10% extra hoy"))

    def test_titulo_por_debajo_de_su_media_no_es_precio(self):
        titulo = "Dragon Quest XI S, a 20,58€ en Amazon y 14,10€ por debajo de su media de 90 días"
        anterior, oferta = buscador.extraer_precios_del_titulo(titulo)
        self.assertIsNone(anterior)
        self.assertEqual(oferta, 20.58)
        self.assertEqual(buscador.extraer_ahorro_eur(titulo), 14.10)

    def test_procesar_item_detecta_en_descripcion(self):
        with mock.patch.object(
            buscador, "obtener_enlace_directo", return_value="https://www.amazon.es/dp/B0EXAMPLE1"
        ):
            oferta = buscador._procesar_item(
                titulo="Auriculares X por sólo 29,99€ (-50%)",
                enlace="https://www.ofertitas.es/auriculares-x/123/",
                html_resumen="<p>Además, marca el cupón de 5 € extra en Amazon.</p>",
                html_completo="<p>Además, marca el cupón de 5 € extra en Amazon.</p>",
                imagenes=[None],
                categorias=["Amazon España"],
                merchant="",
                url_feed="https://www.ofertitas.es/feed/",
            )
        self.assertIsNotNone(oferta)
        self.assertTrue(oferta.doble_descuento)

    def test_mensaje_doble_descuento_cabecera_y_truco(self):
        mensaje = publicar.formatear_mensaje_html(oferta_ejemplo(doble_descuento=True))
        self.assertIn("🎟️🔥 ¡DOBLE DESCUENTO EN AMAZON!", mensaje)
        self.assertIn(
            "💡 <b>Truco:</b> Recuerda marcar la casilla de <b>Aplicar cupón</b> "
            "o introducir el código antes de pagar para llevarte el descuento extra.",
            mensaje,
        )
        # Sin doble descuento, ni cabecera ni truco.
        mensaje_normal = publicar.formatear_mensaje_html(oferta_ejemplo())
        self.assertNotIn("¡DOBLE DESCUENTO EN AMAZON!", mensaje_normal)
        self.assertNotIn("<b>Truco:</b>", mensaje_normal)

    def test_nota_cupon_manual_marca_doble_y_se_muestra(self):
        oferta = oferta_ejemplo(nota_cupon="Marca cupón de 15 € extra")
        self.assertTrue(oferta.doble_descuento)
        mensaje = publicar.formatear_mensaje_html(oferta)
        self.assertIn("🎟️ <b>Marca cupón de 15 € extra</b>", mensaje)

    def test_cola_manual_lee_nota_cupon(self):
        datos = [
            {
                "titulo": "Tablet Y",
                "enlace": "https://www.amazon.es/dp/B0EXAMPLE2",
                "precio_oferta": 99.99,
                "nota_cupon": "Marca cupón de 15 € extra",
            },
            {
                "titulo": "Otro producto",
                "enlace": "https://www.amazon.es/dp/B0EXAMPLE3",
                "precio_oferta": 19.99,
            },
        ]
        with tempfile.TemporaryDirectory() as tmp:
            ruta = Path(tmp) / "cola.json"
            ruta.write_text(json.dumps(datos), encoding="utf-8")
            ofertas = buscador.leer_cola_manual(str(ruta))
        self.assertEqual(ofertas[0].nota_cupon, "Marca cupón de 15 € extra")
        self.assertTrue(ofertas[0].doble_descuento)
        self.assertIsNone(ofertas[1].nota_cupon)
        self.assertFalse(ofertas[1].doble_descuento)


class TestRadarTelegram(unittest.TestCase):
    HTML_EJEMPLO = """
    <a href="https://www.amazon.es/Oral-B-Cepillo-Electrico/dp/B0C6M9XL5D?tag=otro-21&amp;smid=XYZ">ver</a>
    <a href="https://amzn.to/abc1234">corto</a>
    <a href="https://www.mediamarkt.es/producto/123">otra tienda</a>
    <a href="https://www.amazon.es/gp/browse.html?node=1234">sin ASIN</a>
    <a href="https://www.amazon.fr/dp/B0C6M9XL5D?tag=otro-21">duplicado</a>
    """

    def _resolver_falso(self, enlace):
        return "https://www.amazon.es/Auriculares-Bluetooth-X/dp/B0EXAMPLE1?tag=otro-21"

    def test_buscar_extrae_asin_y_reconstruye_url_limpia(self):
        with (
            mock.patch.object(buscador, "_obtener_html_canal", return_value=self.HTML_EJEMPLO),
            mock.patch.object(buscador, "_resolver_enlace_corto", side_effect=self._resolver_falso),
        ):
            ofertas = buscador.buscar_en_canales_telegram(["chollosamazon"])
        self.assertEqual(len(ofertas), 2)  # directo + corto; duplicado y sin ASIN fuera
        por_asin = {o.id: o for o in ofertas}
        directa = por_asin["asin:B0C6M9XL5D"]
        self.assertEqual(
            directa.enlace, f"https://www.amazon.es/dp/B0C6M9XL5D?tag={buscador.config.AMAZON_TAG}"
        )
        self.assertNotIn("smid", directa.enlace)
        self.assertEqual(directa.titulo, "Oral B Cepillo Electrico")
        self.assertEqual(directa.fuente, "telegram:chollosamazon")
        self.assertIsNone(directa.imagen_url)  # nunca se copian imágenes del canal
        corta = por_asin["asin:B0EXAMPLE1"]
        self.assertEqual(corta.titulo, "Auriculares Bluetooth X")
        self.assertEqual(
            corta.enlace, f"https://www.amazon.es/dp/B0EXAMPLE1?tag={buscador.config.AMAZON_TAG}"
        )

    def test_sin_canales_no_hace_red_y_devuelve_vacio(self):
        with mock.patch.object(buscador, "_obtener_html_canal") as obtener:
            self.assertEqual(buscador.buscar_en_canales_telegram([]), [])
        obtener.assert_not_called()

    def test_canal_caido_no_aborta_el_resto(self):
        def html_o_error(canal):
            if canal == "canal_caido":
                raise OSError("timeout")
            return '<a href="https://www.amazon.es/dp/B0EXAMPLE9">x</a>'

        with mock.patch.object(buscador, "_obtener_html_canal", side_effect=html_o_error):
            ofertas = buscador.buscar_en_canales_telegram(["@canal_caido", "canal_ok"])
        self.assertEqual([o.id for o in ofertas], ["asin:B0EXAMPLE9"])
        self.assertEqual(ofertas[0].titulo, "Oferta en Amazon (B0EXAMPLE9)")  # sin slug: genérico

    def test_oferta_radar_sin_precio_es_publicable_y_la_de_rss_no(self):
        radar = Oferta(
            titulo="Auriculares Bluetooth X",
            enlace="https://www.amazon.es/dp/B0EXAMPLE1",
            fuente="telegram:chollosamazon",
        )
        rss = Oferta(
            titulo="Sin precio del feed",
            enlace="https://www.amazon.es/dp/B0EXAMPLE2",
            fuente="https://www.chollometro.com/rss/nuevos",
        )
        self.assertTrue(publicar.oferta_atractiva(radar))
        self.assertFalse(publicar.oferta_atractiva(rss))


class TestLimitePorEjecucion(unittest.TestCase):
    def test_dry_run_respeta_max_publicaciones(self):
        import contextlib
        import io

        ofertas = [
            Oferta(
                titulo=f"Producto {i}",
                enlace=f"https://www.amazon.es/dp/B0TEST000{i}",
                precio_anterior=59.99,
                precio_oferta=29.99,
            )
            for i in range(1, 6)
        ]
        salida = io.StringIO()
        with (
            mock.patch.object(publicar, "obtener_todas_ofertas", return_value=ofertas),
            mock.patch.object(publicar, "cargar_historial", return_value=set()),
            mock.patch.object(publicar.config, "MAX_PUBLICACIONES_POR_EJECUCION", 2),
            contextlib.redirect_stdout(salida),
        ):
            self.assertEqual(publicar.main(["--dry-run", "--solo-manual"]), 0)
        self.assertEqual(salida.getvalue().count("DRY-RUN (no se envía)"), 2)

    def test_pausa_3s_entre_publicaciones(self):
        def ejecutar(n_ofertas):
            ofertas = [
                Oferta(
                    titulo=f"Producto {i}",
                    enlace=f"https://www.amazon.es/dp/B0TEST000{i}",
                    precio_anterior=59.99,
                    precio_oferta=29.99,
                )
                for i in range(1, n_ofertas + 1)
            ]
            with (
                mock.patch.object(publicar, "obtener_todas_ofertas", return_value=ofertas),
                mock.patch.object(publicar, "cargar_historial", return_value=set()),
                mock.patch.object(publicar, "guardar_historial", return_value=None),
                mock.patch.object(publicar, "enviar_oferta", return_value=None) as enviar,
                mock.patch.object(publicar.time, "sleep") as dormir,
                mock.patch.object(publicar.config, "TELEGRAM_BOT_TOKEN", "token-falso"),
                mock.patch.object(publicar.config, "TELEGRAM_CHANNEL_ID", "@canal"),
                mock.patch.object(publicar.config, "MAX_PUBLICACIONES_POR_EJECUCION", 7),
            ):
                self.assertEqual(publicar.main(["--solo-manual"]), 0)
            return enviar, dormir

        enviar, dormir = ejecutar(3)
        self.assertEqual(enviar.call_count, 3)
        self.assertEqual(dormir.call_args_list, [mock.call(3), mock.call(3)])

        enviar, dormir = ejecutar(1)
        self.assertEqual(enviar.call_count, 1)
        dormir.assert_not_called()  # una sola publicación: sin pausa


class TestSinNovedades(unittest.TestCase):
    def test_main_sin_ofertas_nuevas_sale_bien_sin_token(self):
        with (
            mock.patch.object(publicar, "obtener_todas_ofertas", return_value=[]),
            mock.patch.object(publicar.config, "TELEGRAM_BOT_TOKEN", ""),
        ):
            self.assertEqual(publicar.main(["--solo-rss"]), 0)

    def test_dedupe_por_asin_fusiona_datos_entre_feeds(self):
        primera = Oferta(
            titulo="Auriculares X",
            enlace="https://www.amazon.es/dp/B0EXAMPLE1?tag=uno-21",
            precio_oferta=29.99,
        )
        segunda = Oferta(
            titulo="Auriculares X (otro feed)",
            enlace="https://www.amazon.es/dp/B0EXAMPLE1?tag=dos-21",
            precio_anterior=59.99,
            precio_oferta=29.99,
            imagen_url="https://ejemplo.com/foto.jpg",
        )
        with (
            mock.patch.object(buscador, "leer_cola_manual", return_value=[]),
            mock.patch.object(buscador, "leer_feed", side_effect=[[primera], [segunda]]),
            mock.patch.object(buscador, "buscar_en_canales_telegram", return_value=[]),
            mock.patch.object(buscador.config, "RSS_FEEDS", ["feed1", "feed2"]),
        ):
            ofertas = buscador.obtener_todas_ofertas(incluir_manual=True, incluir_rss=True)
        self.assertEqual(len(ofertas), 1)
        self.assertEqual(ofertas[0].precio_anterior, 59.99)
        self.assertEqual(ofertas[0].imagen_url, "https://ejemplo.com/foto.jpg")


@unittest.skipUnless(importlib.util.find_spec("PIL"), "Pillow no instalado")
class TestInstagramKit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ruta = Path(__file__).parent / "instagram_kit" / "generar_post_ig.py"
        spec = importlib.util.spec_from_file_location("generar_post_ig", ruta)
        cls.ig = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.ig)

    def test_caption_con_cta_pt_y_15_hashtags(self):
        caption = self.ig.generar_caption(oferta_ejemplo())
        self.assertIn("Comenta OFERTA o entra directo al enlace de mi perfil", caption)
        self.assertIn("Comenta OFERTA ou entra direto no link do meu perfil", caption)
        self.assertIn("49,99 €", caption)
        self.assertIn("99,99 €", caption)
        self.assertEqual(len(self.ig.HASHTAGS_IG), 15)
        self.assertEqual(len(re.findall(r"#\w+", caption)), 15)

    def test_imagen_vertical_1080x1920(self):
        from PIL import Image

        with tempfile.TemporaryDirectory() as tmp:
            ruta_img, ruta_caption = self.ig.generar_post(oferta_ejemplo(), Path(tmp))
            self.assertTrue(ruta_img.exists())
            self.assertTrue(ruta_caption.exists())
            with Image.open(ruta_img) as img:
                self.assertEqual(img.size, (1080, 1920))

    def test_elegir_sin_red_usa_final_del_historial(self):
        with tempfile.TemporaryDirectory() as tmp:
            ruta = Path(tmp) / "historial.json"
            ruta.write_text(json.dumps(["asin:B0EXAMPLE1", "asin:B0EXAMPLE2"]), encoding="utf-8")
            with mock.patch.object(buscador, "leer_cola_manual", return_value=[]):
                elegidas = self.ig.elegir_ofertas(1, historial=ruta, usar_red=False)
        self.assertEqual([o.id for o in elegidas], ["asin:B0EXAMPLE2"])
        self.assertTrue(elegidas[0].enlace.startswith("https://www.amazon.es/dp/B0EXAMPLE2?tag="))

    def test_elegir_reutiliza_oferta_conocida_publicada(self):
        publicada = oferta_ejemplo()
        with tempfile.TemporaryDirectory() as tmp:
            ruta = Path(tmp) / "historial.json"
            ruta.write_text(json.dumps([publicada.id]), encoding="utf-8")
            with mock.patch.object(buscador, "obtener_todas_ofertas", return_value=[publicada]):
                elegidas = self.ig.elegir_ofertas(1, historial=ruta, usar_red=True)
        self.assertEqual(elegidas[0].precio_oferta, 49.99)
        self.assertEqual(elegidas[0].titulo, publicada.titulo)


if __name__ == "__main__":
    unittest.main()
