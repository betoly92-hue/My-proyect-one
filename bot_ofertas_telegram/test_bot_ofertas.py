# -*- coding: utf-8 -*-
"""Tests del bot de ofertas (unittest, sin red): ejecutable con
`python -m unittest` o con pytest desde esta carpeta."""

import unittest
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
            mock.patch.object(buscador.config, "RSS_FEEDS", ["feed1", "feed2"]),
        ):
            ofertas = buscador.obtener_todas_ofertas(incluir_manual=True, incluir_rss=True)
        self.assertEqual(len(ofertas), 1)
        self.assertEqual(ofertas[0].precio_anterior, 59.99)
        self.assertEqual(ofertas[0].imagen_url, "https://ejemplo.com/foto.jpg")


if __name__ == "__main__":
    unittest.main()
