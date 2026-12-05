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
        en_colonia = [anuncio(4_000_000 + i * 60_000, 200) for i in range(3)]
        a_2km = [anuncio(4_100_000 + i * 60_000, 200, colonia="Otra", lat=19.70 + 0.018, lng=-101.18)
                 for i in range(6)]
        r = calc.calcular(SUJETO, en_colonia + a_2km)
        self.assertEqual(r["anillo"], "3km")
        self.assertEqual(r["n_comparables"], 9)

    def test_misma_colonia_basta_si_hay_8(self):
        lista = [anuncio(4_000_000 + i * 60_000, 200) for i in range(9)]
        r = calc.calcular(SUJETO, lista)
        self.assertEqual(r["anillo"], "colonia")

    def test_sin_coordenadas_solo_entra_en_municipio(self):
        lista = [anuncio(4_000_000 + i * 60_000, 200, colonia="Lejana", lat=None, lng=None) for i in range(5)]
        r = calc.calcular(SUJETO, lista)
        self.assertEqual(r["anillo"], "municipio")
        self.assertEqual(r["n_comparables"], 5)


class CalculoTests(unittest.TestCase):
    def test_valor_es_m2_por_mediana_menos_descuento(self):
        lista = [anuncio(4_000_000, 200) for _ in range(1)] + [
            anuncio(4_000_000 + i * 1_000, 200 + i % 3, url=f"https://x.mx/{i}", recamaras=3 + (i % 2)) for i in range(1, 10)]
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
        parejos = [anuncio(4_000_000 + i * 50_000, 200, url=f"https://x.mx/{i}") for i in range(12)]
        self.assertEqual(calc.calcular(SUJETO, parejos)["confianza"], "alta")
        dispersos = [anuncio(2_800_000 + i * 230_000, 200, url=f"https://x.mx/{i}") for i in range(6)]
        self.assertIn(calc.calcular(SUJETO, dispersos)["confianza"], ("media", "baja"))

    def test_ajustes_de_tamano_y_edad(self):
        self.assertGreater(calc.ajuste_tamano(200, 240), 1.0)   # comparable más grande: su $/m² sube
        self.assertLess(calc.ajuste_tamano(200, 160), 1.0)
        self.assertLessEqual(calc.ajuste_tamano(100, 1000), 1.15)
        self.assertLess(calc.ajuste_edad(20, 2), 1.0)           # comparable más nuevo: baja
        self.assertEqual(calc.ajuste_edad(None, 5), 1.0)
        self.assertGreaterEqual(calc.ajuste_edad(40, 0), 0.80)

    def test_renta_redondea_a_cientos(self):
        s = dict(SUJETO, operacion="renta", tipo="departamento", m2_construccion=80)
        lista = [dict(anuncio(20_000 + i * 150, 80, url=f"https://x.mx/{i}"), operacion="renta", tipo="departamento")
                 for i in range(10)]
        r = calc.calcular(s, lista)
        self.assertTrue(r["emitido"])
        self.assertEqual(r["valor"] % 100, 0)

    def test_terreno_usa_m2_de_terreno(self):
        s = {"tipo": "terreno", "operacion": "venta", "m2_terreno": 300, "colonia": "Juriquilla", "lat": 20.7, "lng": -100.4}
        lista = [{"tipo": "terreno", "operacion": "venta", "precio": 1_500_000 + i * 60_000, "m2_terreno": 300,
                  "colonia": "Juriquilla", "lat": 20.7, "lng": -100.4, "url": f"https://x.mx/{i}"} for i in range(9)]
        r = calc.calcular(s, lista)
        self.assertTrue(r["emitido"])
        self.assertAlmostEqual(r["precio_m2"], 5_800, delta=200)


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


NAVENT = """<html><body>
<div class="postingCardLayout" data-qa="posting PROPERTY" data-id="150757572" data-posting-type="PROPERTY"
     data-to-posting="/propiedades/clasificado/casa-en-venta-en-altozano-150757572.html">
  <div data-qa="POSTING_CARD_GALLERY"><img src="https://img10.naventcdn.com/avisos/18/360x266/1624817744.jpg?isFirstImage=true"/></div>
  <div data-qa="POSTING_CARD_PRICE">MN 6,990,000</div><div data-qa="expensas">MN 1,000 Mantenimiento</div>
  <h3 data-qa="POSTING_CARD_FEATURES"><span>203 m² lote</span><span>3 rec.</span><span>3 baños</span><span>2 estac.</span></h3>
  <h2 class="postingLocations-module__location-block"><span>Kinyeti</span><span> </span>
     <span data-qa="POSTING_CARD_LOCATION">Morelia, Michoacán</span></h2>
  <h3 data-qa="POSTING_CARD_DESCRIPTION">Residencia ubicada al sur de Morelia</h3>
</div>
<div data-qa="posting PROPERTY" data-posting-type="PROPERTY" data-to-posting="/propiedades/clasificado/depto-1.html">
  <div data-qa="POSTING_CARD_PRICE">USD 250,000</div>
  <h3 data-qa="POSTING_CARD_FEATURES"><span>95 m² tot.</span><span>88 m² cub.</span><span>2 rec.</span></h3>
  <h2><span>Insurgentes Sur 1000</span><span data-qa="POSTING_CARD_LOCATION">Del Valle Centro, Benito Juárez</span></h2>
</div>
</body></html>"""

LAMUDI = """<html><body><div id="listings-content">
<a href="/detalle/41032-73-90feef7b881f" data-test="snippet-link">
<ds-snippet-multidevice-desktop data-idanuncio="01a1" data-alternateid="41032-73-90feef7b881f"
   data-serp-map-hover-listing='{"latitude":19.6497106,"longitude":-101.1673128,"exactLocation":true}'>
  <img slot="image" src="https://img.lamudi.com.mx/abc.jpg"/>
  <span slot="title">Casa en Venta en Altozano</span><span slot="price">$ 6,450,000 MXN</span>
  <span slot="address">Altozano, Morelia, Michoacán de Ocampo</span>
  <ds-amenity value="3" data-test="bedrooms-value"><span slot="value">3</span></ds-amenity>
  <ds-amenity value="3" data-test="full-bathrooms-value"><span slot="value">3</span></ds-amenity>
  <ds-amenity value="210 m²" data-test="area-value"><span slot="value">210 m²</span></ds-amenity>
</ds-snippet-multidevice-desktop></a></div></body></html>"""


class TarjetasTests(unittest.TestCase):
    def test_navent(self):
        from core import opinion_valor_tarjetas as t
        lista = t.leer("vivanuncios", NAVENT, "https://www.vivanuncios.com.mx/s-casas-en-venta/morelia/v1c1293p1", "casa")
        self.assertEqual(len(lista), 2)
        a = lista[0]
        self.assertEqual(a["precio"], 6_990_000)
        self.assertEqual(a["m2_terreno"], 203)
        self.assertNotIn("m2_construccion", a)
        self.assertEqual(a["recamaras"], 3)
        self.assertEqual(a["ubicacion"], "Morelia, Michoacán, Kinyeti")
        self.assertEqual(a["url"], "https://www.vivanuncios.com.mx/propiedades/clasificado/casa-en-venta-en-altozano-150757572.html")
        self.assertEqual(a["foto_url"], "https://img10.naventcdn.com/avisos/18/360x266/1624817744.jpg")
        self.assertEqual(lista[1]["moneda"], "USD")
        d = t.leer("inmuebles24", NAVENT, "https://www.inmuebles24.com/x.html", "departamento")[1]
        self.assertEqual(d["m2_construccion"], 88)

    def test_lamudi(self):
        from core import opinion_valor_tarjetas as t
        lista = t.leer("lamudi", LAMUDI, "https://www.lamudi.com.mx/michoacan-de-ocampo/morelia/casa/for-sale/", "casa")
        self.assertEqual(len(lista), 1)
        a = lista[0]
        self.assertEqual(a["precio"], 6_450_000)
        self.assertEqual(a["m2_construccion"], 210)
        self.assertEqual((a["recamaras"], a["banos"]), (3, 3))
        self.assertAlmostEqual(a["lat"], 19.6497106)
        self.assertTrue(a["ubicacion_exacta"])
        self.assertEqual(a["url"], "https://www.lamudi.com.mx/detalle/41032-73-90feef7b881f")

    def test_comparables_desde_tarjetas_conservan_coordenadas(self):
        from core import opinion_valor_tarjetas as t
        from routers import opinion_valor as ov
        s = {"colonia": "Altozano", "municipio": "Morelia", "estado": "Michoacán", "tipo": "casa", "operacion": "venta"}
        r = {"anuncios": t.leer("lamudi", LAMUDI, "https://www.lamudi.com.mx/x/", "casa"), "final": "https://www.lamudi.com.mx/x/"}
        c = ov._anuncios_firecrawl(r, "https://www.lamudi.com.mx/x/", "lamudi", "municipio", s)[0]
        self.assertEqual(c["precision_ubicacion"], "exacta")
        self.assertAlmostEqual(c["lng"], -101.1673128)
        self.assertEqual(c["colonia"], "Altozano")


class RemateTests(unittest.TestCase):
    def test_remates_y_cesiones_no_son_comparables(self):
        lista = [anuncio(4_000_000 + i * 60_000, 200, url=f"https://x.mx/{i}") for i in range(9)] + [
            anuncio(520_000, 199, url="https://x.mx/r1", titulo="Casa remate bancario"),
            anuncio(900_000, 200, url="https://x.mx/r2", descripcion="Se vende por cesión de derechos, solo contado"),
        ]
        r = calc.calcular(SUJETO, lista)
        self.assertEqual(r["conteo"]["descartados"]["remate"], 2)
        self.assertEqual(r["n_comparables"], 9)


class FueraDeMercadoTests(unittest.TestCase):
    def test_racimo_de_remates_en_la_colonia_se_va(self):
        ciudad = [anuncio(4_000_000 + i * 50_000, 200, colonia="Otra", lat=19.75, lng=-101.25, url=f"https://x.mx/c{i}")
                  for i in range(20)]
        remates = [anuncio(520_000 + i * 60_000, 200, url=f"https://x.mx/r{i}") for i in range(9)]
        buenos = [anuncio(4_200_000 + i * 60_000, 200, url=f"https://x.mx/b{i}") for i in range(8)]
        r = calc.calcular(SUJETO, ciudad + remates + buenos)
        self.assertEqual(r["conteo"]["fuera_de_mercado"], 9)
        self.assertEqual(r["anillo"], "colonia")
        self.assertGreater(r["valor"], 3_500_000)


class MunicipioTests(unittest.TestCase):
    def test_anuncio_de_otra_ciudad_se_va(self):
        from routers import opinion_valor as ov
        s = {"municipio": "Morelia", "estado": "Michoacán"}
        self.assertTrue(ov.fuera_del_municipio("Chapultepec, Cuernavaca, Morelos", s))
        self.assertFalse(ov.fuera_del_municipio("Morelia, Michoacán, Kinyeti", s))
        self.assertFalse(ov.fuera_del_municipio("Altozano, Morelia, Michoacán de Ocampo", s))
        self.assertFalse(ov.fuera_del_municipio("Chapultepec Norte", s))
        cdmx = {"municipio": "Benito Juárez", "estado": "Ciudad de México"}
        self.assertFalse(ov.fuera_del_municipio("Del Valle Centro, Benito Juárez", cdmx))
        self.assertFalse(ov.fuera_del_municipio("Del Valle, CDMX", cdmx))
        self.assertTrue(ov.fuera_del_municipio("Del Valle, San Pedro Garza García", cdmx))


class MismaCasaYEdadTests(unittest.TestCase):
    def test_misma_casa_de_dos_inmobiliarias_en_el_mismo_portal(self):
        a = anuncio(4_735_000, 342, colonia="Chapultepec Oriente", url="https://lamudi.com.mx/detalle/a", portal="Lamudi")
        b = anuncio(4_735_000, 342, colonia="Chapultepec Oriente", url="https://lamudi.com.mx/detalle/b", portal="Lamudi")
        limpios, _ = calc.limpiar(dict(SUJETO, m2_construccion=342), [a, b])
        unicos, quitados = calc.deduplicar(limpios)
        self.assertEqual((len(unicos), quitados), (1, 1))
        self.assertEqual(unicos[0]["tambien_en"], ["otro anuncio en Lamudi"])

    def test_edad_del_anuncio(self):
        self.assertEqual(calc.edad_del_anuncio({"descripcion": "Casa para remodelar en zona céntrica"}), 40)
        self.assertEqual(calc.edad_del_anuncio({"titulo": "Casa nueva a estrenar"}), 0)
        self.assertEqual(calc.edad_del_anuncio({"descripcion": "Construida en 1998, buen estado"}), 28)
        self.assertIsNone(calc.edad_del_anuncio({"titulo": "Casa en venta"}))

    def test_casa_de_40_anios_contra_anuncios_sin_edad_se_ajusta(self):
        lista = [anuncio(6_000_000 + i * 60_000, 300, url=f"https://x.mx/{i}") for i in range(9)]
        nueva = calc.calcular(dict(SUJETO, m2_construccion=300, edad=None), [dict(x) for x in lista])
        vieja = calc.calcular(dict(SUJETO, m2_construccion=300, edad=40), [dict(x) for x in lista])
        self.assertLess(vieja["valor"], nueva["valor"] * 0.88)


class GemelasTests(unittest.TestCase):
    def test_misma_casa_con_datos_distintos(self):
        a = anuncio(4_735_000, 342, colonia="Chapultepec Oriente", url="https://lamudi.com.mx/detalle/a", portal="Lamudi")
        b = dict(anuncio(4_735_000, 342, colonia="Chapultepec Oriente", url="https://lamudi.com.mx/detalle/b",
                         portal="Lamudi"), recamaras=4, m2_terreno=None)
        limpios, _ = calc.limpiar(dict(SUJETO, m2_construccion=342), [a, b])
        unicos, _ = calc.deduplicar(limpios)
        self.assertEqual(len(unicos), 1)

    def test_misma_liga_dos_veces_no_se_anota_como_otro_anuncio(self):
        a = anuncio(4_000_000, 200, url="https://lamudi.com.mx/detalle/a", portal="Lamudi")
        limpios, _ = calc.limpiar(SUJETO, [a, dict(a)])
        unicos, _ = calc.deduplicar(limpios)
        self.assertEqual(unicos[0].get("tambien_en"), None)


class MismoInmuebleTests(unittest.TestCase):
    def test_el_anuncio_de_la_propia_casa_se_aparta(self):
        s = dict(SUJETO, m2_construccion=342, colonia="Chapultepec Oriente")
        propia = anuncio(4_735_000, 342, colonia="Chapultepec Oriente", url="https://x.mx/propia")
        otras = [anuncio(6_000_000 + i * 90_000, 300 + i * 4, colonia="Chapultepec Oriente", url=f"https://x.mx/{i}")
                 for i in range(9)]
        r = calc.calcular(s, [propia] + otras)
        self.assertEqual([c["url"] for c in r["mismo_inmueble"]], ["https://x.mx/propia"])
        self.assertNotIn("https://x.mx/propia", [c["url"] for c in r["comparables"]])
