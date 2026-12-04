"""Opinión de valor en vivo: matemática (core/opinion_valor.py) y armado de
datos del router (routers/opinion_valor.py), sin red."""
from __future__ import annotations

import unittest

from core import opinion_valor as calc


def anuncio(precio, m2c, colonia="Chapultepec Norte", lat=19.70, lng=-101.18, **extra):
    a = {"tipo": "casa", "operacion": "venta", "precio": precio, "m2_construccion": m2c, "m2_terreno": m2c,
         "recamaras": 3, "banos": 2, "colonia": colonia, "lat": lat, "lng": lng,
         "url": f"https://portal.mx/{precio}-{m2c}", "portal": "Inmuebles24"}
    a.update(extra)
    return a


SUJETO = {"tipo": "casa", "operacion": "venta", "m2_construccion": 200, "m2_terreno": 180, "recamaras": 3,
          "banos": 2, "colonia": "Chapultepec Norte", "lat": 19.70, "lng": -101.18, "edad": None}


class LimpiezaTests(unittest.TestCase):
    def test_quita_sin_precio_sin_m2_otro_tipo_y_tamano(self):
        lista = [
            anuncio(4_000_000, 200),
            anuncio(None, 200),
            anuncio(4_000_000, None, m2_terreno=None),
            anuncio(4_000_000, 200, tipo="departamento"),
            anuncio(4_000_000, 200, operacion="renta"),
            anuncio(9_000_000, 400),          # +100 % de tamaño
            anuncio(2_000_000, 100),          # −50 %
            anuncio(3_400_000, 170),          # −15 %: entra
        ]
        limpios, motivos = calc.limpiar(SUJETO, lista)
        self.assertEqual(len(limpios), 2)
        self.assertEqual(motivos["tamano"], 2)
        self.assertEqual(motivos["otro_tipo_u_operacion"], 2)

    def test_precio_en_otra_moneda_sin_convertir_no_entra(self):
        a = anuncio(200_000, 200, moneda="EUR")
        a["precio_mxn"] = None
        limpios, motivos = calc.limpiar(SUJETO, [a])
        self.assertEqual(limpios, [])
        self.assertEqual(motivos["sin_precio"], 1)

    def test_duplicado_en_dos_portales_cuenta_una_vez(self):
        a = anuncio(4_000_000, 200, url="https://inmuebles24.com/a", portal="Inmuebles24")
        b = anuncio(4_050_000, 200, url="https://lamudi.com.mx/b", portal="Lamudi", lat=None, lng=None)
        c = anuncio(4_000_000, 200, url="https://www.inmuebles24.com/a/?utm=x", portal="Inmuebles24")
        limpios, _ = calc.limpiar(SUJETO, [a, b, c])
        unicos, quitados = calc.deduplicar(limpios)
        self.assertEqual(len(unicos), 1)
        self.assertEqual(quitados, 2)
        self.assertIn("Lamudi", unicos[0]["tambien_en"])

    def test_iqr_quita_precio_absurdo(self):
        lista = [anuncio(4_000_000 + i * 50_000, 200) for i in range(8)] + [anuncio(30_000_000, 200)]
        limpios, _ = calc.limpiar(SUJETO, lista)
        buenos, fuera = calc.quitar_atipicos(limpios)
        self.assertEqual(len(fuera), 1)
        self.assertEqual(fuera[0]["precio_mxn"], 30_000_000)


class ZonaTests(unittest.TestCase):
    def test_amplia_hasta_juntar_8(self):
        en_colonia = [anuncio(4_000_000 + i * 10_000, 200) for i in range(3)]
        a_2km = [anuncio(4_100_000 + i * 10_000, 200, colonia="Otra", lat=19.70 + 0.018, lng=-101.18)
                 for i in range(6)]
        r = calc.calcular(SUJETO, en_colonia + a_2km)
        self.assertEqual(r["anillo"], "3km")
        self.assertEqual(r["n_comparables"], 9)

    def test_misma_colonia_basta_si_hay_8(self):
        lista = [anuncio(4_000_000 + i * 10_000, 200) for i in range(9)]
        r = calc.calcular(SUJETO, lista)
        self.assertEqual(r["anillo"], "colonia")

    def test_sin_coordenadas_solo_entra_en_municipio(self):
        lista = [anuncio(4_000_000 + i * 10_000, 200, colonia="Lejana", lat=None, lng=None) for i in range(5)]
        r = calc.calcular(SUJETO, lista)
        self.assertEqual(r["anillo"], "municipio")
        self.assertEqual(r["n_comparables"], 5)


class CalculoTests(unittest.TestCase):
    def test_valor_es_m2_por_mediana_menos_descuento(self):
        lista = [anuncio(4_000_000, 200) for _ in range(1)] + [
            anuncio(4_000_000 + i, 200, url=f"https://x.mx/{i}", recamaras=3 + (i % 2)) for i in range(1, 10)]
        # Todos ≈ 20,000 $/m² → valor oferta 4 M, con −5 % = 3.8 M.
        r = calc.calcular(SUJETO, lista, descuento_pct=5)
        self.assertTrue(r["emitido"])
        self.assertAlmostEqual(r["valor"], 3_800_000, delta=20_000)
        self.assertEqual(r["descuento_pct"], 5.0)
        self.assertLessEqual(r["rango"][0], r["valor"])
        self.assertGreaterEqual(r["rango"][1], r["valor"])

    def test_misma_entrada_mismo_resultado(self):
        lista = [anuncio(3_500_000 + i * 97_000, 180 + i * 3, url=f"https://x.mx/{i}") for i in range(12)]
        a = calc.calcular(dict(SUJETO), [dict(x) for x in lista])
        b = calc.calcular(dict(SUJETO), [dict(x) for x in lista])
        self.assertEqual(a["valor"], b["valor"])
        self.assertEqual(a["rango"], b["rango"])

    def test_menos_de_3_no_da_valor(self):
        r = calc.calcular(SUJETO, [anuncio(4_000_000, 200), anuncio(4_200_000, 205, url="https://x.mx/2")])
        self.assertFalse(r["emitido"])
        self.assertIsNone(r["valor"])
        self.assertEqual(r["confianza"], "sin_datos")

    def test_confianza(self):
        parejos = [anuncio(4_000_000 + i * 20_000, 200, url=f"https://x.mx/{i}") for i in range(12)]
        self.assertEqual(calc.calcular(SUJETO, parejos)["confianza"], "alta")
        dispersos = [anuncio(2_800_000 + i * 230_000, 200, url=f"https://x.mx/{i}") for i in range(6)]
        self.assertIn(calc.calcular(SUJETO, dispersos)["confianza"], ("media", "baja"))

    def test_ajustes_de_tamano_y_edad(self):
        self.assertGreater(calc.ajuste_tamano(200, 240), 1.0)   # comparable más grande: su $/m² sube
        self.assertLess(calc.ajuste_tamano(200, 160), 1.0)
        self.assertLessEqual(calc.ajuste_tamano(100, 1000), 1.10)
        self.assertLess(calc.ajuste_edad(20, 2), 1.0)           # comparable más nuevo: baja
        self.assertEqual(calc.ajuste_edad(None, 5), 1.0)
        self.assertGreaterEqual(calc.ajuste_edad(40, 0), 0.90)

    def test_renta_redondea_a_cientos(self):
        s = dict(SUJETO, operacion="renta", tipo="departamento", m2_construccion=80)
        lista = [dict(anuncio(20_000 + i * 150, 80, url=f"https://x.mx/{i}"), operacion="renta", tipo="departamento")
                 for i in range(10)]
        r = calc.calcular(s, lista)
        self.assertTrue(r["emitido"])
        self.assertEqual(r["valor"] % 100, 0)

    def test_terreno_usa_m2_de_terreno(self):
        s = {"tipo": "terreno", "operacion": "venta", "m2_terreno": 300, "colonia": "Juriquilla", "lat": 20.7, "lng": -100.4}
        lista = [{"tipo": "terreno", "operacion": "venta", "precio": 1_500_000 + i * 10_000, "m2_terreno": 300,
                  "colonia": "Juriquilla", "lat": 20.7, "lng": -100.4, "url": f"https://x.mx/{i}"} for i in range(9)]
        r = calc.calcular(s, lista)
        self.assertTrue(r["emitido"])
        self.assertAlmostEqual(r["precio_m2"], 5_133, delta=200)


class RouterTests(unittest.TestCase):
    def test_fila_para_avm_listings(self):
        from routers import opinion_valor as ov
        s = {"estado": "Michoacán", "municipio": "Morelia"}
        a = dict(anuncio(4_000_000, 200), tipo="departamento", portal_clave="lamudi", foto_url="https://img/x.jpg",
                 banos=2.5)
        f = ov.fila_avm_listing(a, s)
        self.assertEqual(f["tipo"], "depto")
        self.assertEqual(f["fuente"], "lamudi")
        self.assertEqual(f["fotos"], ["https://img/x.jpg"])
        self.assertEqual(f["municipio"], "Morelia")
        self.assertIsNone(ov.fila_avm_listing(dict(a, url=None), s))
        self.assertIsNone(ov.fila_avm_listing(dict(a, tipo="bodega"), s))

    def test_anuncio_de_apify(self):
        from routers import opinion_valor as ov
        item = {"generatedTitle": "Casa · 180m² · 3 Recámaras · 2 Estacionamientos", "price_amount": 3_900_000,
                "price_currency": "MN", "operation_type": "Venta", "realEstateType_name": "Casas",
                "url": "https://www.inmuebles24.com/propiedades/clasificado/x-123.html",
                "house_image": "https://img10.naventcdn.com/a.jpg?x=1", "postingLocation_location_name": "Cumbres",
                "postingLocation_postingGeolocation_geolocation_latitude": 25.7,
                "postingLocation_postingGeolocation_geolocation_longitude": -100.4}
        c = ov._anuncio_apify(item, {"operacion": "venta", "municipio": "Monterrey", "estado": "Nuevo León"})
        self.assertEqual(c["tipo"], "casa")
        self.assertEqual(c["m2_terreno"], 180)   # Inmuebles24 pone el lote en el título de casas
        self.assertEqual(c["recamaras"], 3)
        self.assertEqual(c["lat"], 25.7)
        self.assertEqual(c["foto_url"], "https://img10.naventcdn.com/a.jpg")
        self.assertEqual(c["precision_ubicacion"], "exacta")

    def test_anuncios_desde_bloque_estructurado_con_foto(self):
        from routers import opinion_valor as ov
        texto = ("ANUNCIOS ESTRUCTURADOS DE LA PÁGINA (alta confianza, 1 anuncio):\n"
                 "1) Casa en venta | Chapultepec Norte, Morelia | operacion=venta | precio=4500000 | "
                 "m2_construccion=210 | recamaras=3 | url=https://www.lamudi.com.mx/x | foto_url=https://img.lamudi/x.jpg\n\n")
        s = {"colonia": "Chapultepec Norte", "municipio": "Morelia", "estado": "Michoacán", "tipo": "casa",
             "operacion": "venta"}
        lista = ov._anuncios_de_texto(texto, "https://www.lamudi.com.mx/busqueda", "lamudi", "zona", s)
        self.assertEqual(len(lista), 1)
        self.assertEqual(lista[0]["foto_url"], "https://img.lamudi/x.jpg")
        self.assertEqual(lista[0]["portal"], "Lamudi")
        self.assertEqual(lista[0]["colonia"], "Chapultepec Norte")

    def test_anuncios_de_firecrawl_sin_tope_y_con_liga_relativa(self):
        from routers import opinion_valor as ov
        s = {"colonia": "Del Valle Centro", "municipio": "Benito Juárez", "estado": "Ciudad de México",
             "tipo": "departamento", "operacion": "venta"}
        anuncios = [{"titulo": f"Departamento {i}", "ubicacion": "Del Valle Centro, Benito Juárez",
                     "operacion": "venta", "precio": 4_000_000 + i, "m2_construccion": 90 + i,
                     "url": f"/propiedades/clasificado/x-{i}.html", "foto_url": "//img.x/a.jpg"} for i in range(40)]
        r = {"ok": True, "anuncios": anuncios, "markdown": "", "final": "https://www.inmuebles24.com/deptos.html"}
        lista = ov._anuncios_firecrawl(r, "https://www.inmuebles24.com/deptos.html", "inmuebles24", "zona", s)
        self.assertEqual(len(lista), 40)
        self.assertTrue(lista[0]["url"].startswith("https://www.inmuebles24.com/propiedades/"))
        self.assertEqual(lista[0]["foto_url"], "https://img.x/a.jpg")

    def test_clave_de_cache_por_zona(self):
        from routers import opinion_valor as ov
        s = {"estado": "Ciudad de México", "municipio": "Benito Juárez", "colonia": "Del Valle Centro",
             "tipo": "departamento", "operacion": "venta"}
        self.assertEqual(ov.clave_cache(s),
                         "opinion-valor://mx/ciudad-de-mexico/benito-juarez/del-valle-centro/departamento/venta")

    def test_paginas_de_resultados_por_portal(self):
        from routers import opinion_valor as ov
        u = ov.urls_de_resultados({"tipo": "departamento", "operacion": "venta", "colonia": "Del Valle Centro",
                                   "municipio": "Benito Juárez", "estado": "Ciudad de México"})
        self.assertIn(("https://www.inmuebles24.com/departamentos-en-venta-en-del-valle-centro.html", "zona"),
                      u["inmuebles24"])
        self.assertIn(("https://inmuebles.mercadolibre.com.mx/departamentos/venta/distrito-federal/benito-juarez/",
                       "municipio"), u["mercadolibre"])
        self.assertIn(("https://www.vivanuncios.com.mx/s-departamentos-en-venta/benito-juarez/v1c1294q0p1",
                       "municipio"), u["vivanuncios"])
        self.assertIn(("https://propiedades.com/del-valle-centro-benito-juarez/departamentos-venta", "zona"),
                      u["propiedades"])
        self.assertEqual(u["easybroker"], [])

    def test_casa_sin_construccion_se_compara_por_lote(self):
        s = dict(SUJETO, m2_construccion=200, m2_terreno=160)
        lista = [dict(anuncio(4_000_000 + i * 20_000, None, url=f"https://x.mx/{i}"), m2_terreno=160)
                 for i in range(9)]
        r = calc.calcular(s, lista)
        self.assertTrue(r["emitido"])
        self.assertEqual(r["comparables"][0]["base"], "terreno")
        self.assertAlmostEqual(r["valor_oferta"], 4_080_000, delta=60_000)

    def test_validacion_de_entrada(self):
        from fastapi import HTTPException
        from routers import opinion_valor as ov
        with self.assertRaises(HTTPException):
            ov._sujeto(ov.ConsultaIn(municipio="Morelia", estado="Michoacán", colonia="Centro", tipo="casa"))
        s = ov._sujeto(ov.ConsultaIn(municipio="Morelia", estado="Michoacán", colonia="Centro", tipo="depto",
                                     m2_construccion=80))
        self.assertEqual(s["tipo"], "departamento")


if __name__ == "__main__":
    unittest.main()
