"""Limpieza de duplicados (plan puro + aplicación) y armado del reporte."""
from __future__ import annotations

import asyncio
import importlib.util
import unittest
from pathlib import Path
from unittest import mock

from core.contactos_dedupe import llaves, planear
from core.eb_migracion_reporte import a_texto, armar_reporte

RAIZ = Path(__file__).resolve().parents[1]


class Plan(unittest.TestCase):
    def test_transitivo_por_telefono_y_correo(self):
        cs = [
            {"id": "a", "telefono": "+52 1 443 111 2222", "created_at": "2024-01-01T00:00:00+00:00", "etiquetas": ["x"]},
            {"id": "b", "telefono": "4431112222", "email": "Ana@X.mx", "eb_id": "77", "eb_estatus": "Nuevo",
             "created_at": "2025-01-01T00:00:00+00:00", "nombre": "Ana"},
            {"id": "c", "email": "ana@x.mx", "notas": "VIP", "etiquetas": ["y"], "eb_id": "78", "eb_estatus": "Activo",
             "created_at": "2026-01-01T00:00:00+00:00"},
            {"id": "d", "telefono": "4439999999"},
        ]
        plan = planear(cs)
        self.assertEqual((plan["grupos"], plan["a_borrar"]), (1, 2))
        f = plan["fusiones"][0]
        # Se queda uno con eb_id (b es más completo que c); a aporta la fecha y su etiqueta.
        self.assertEqual(f["queda"], "b")
        self.assertEqual(sorted(f["van"]), ["a", "c"])
        self.assertEqual(f["parche"]["created_at"], "2024-01-01T00:00:00+00:00")
        self.assertEqual(sorted(f["parche"]["etiquetas"]), ["x", "y"])
        self.assertEqual(f["parche"]["notas"], "VIP")
        self.assertIn({"contacto_borrado_id": "c", "eb_id": "78", "eb_estatus": "Activo"}, f["fusionados"])

    def test_telefono_de_oficina_no_junta_a_todos(self):
        cs = [{"id": str(i), "telefono": "4430000000"} for i in range(15)]
        plan = planear(cs)
        self.assertEqual(plan["grupos"], 0)
        self.assertEqual(plan["sospechosas"], {"tel:4430000000": 15})

    def test_basura_no_es_llave(self):
        self.assertEqual(llaves({"telefono": "123", "email": "sin correo"}), [])


class Aplicar(unittest.TestCase):
    def test_mueve_referencias_respalda_y_borra(self):
        spec = importlib.util.spec_from_file_location("dedupe_script", RAIZ / "scripts" / "dedupe_contactos_cuenta.py")
        S = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(S)
        db = {"contactos": [{"id": "b", "eb_id": "77"}, {"id": "c", "eb_id": "78", "nombre": "C"}],
              "tareas_contactos": [{"id": "t1", "tarea_id": "T", "contacto_id": "b"},
                                   {"id": "t2", "tarea_id": "T", "contacto_id": "c"},
                                   {"id": "t3", "tarea_id": "U", "contacto_id": "c"}],
              "actividades": [{"id": "n1", "contacto_id": "c"}], "contactos_fusionados": []}
        borrados = []

        def filtra(t, p):
            out = db.get(t, [])
            for k, v in p.items():
                if k in ("select", "limit"):
                    continue
                if v.startswith("eq."):
                    out = [r for r in out if str(r.get(k)) == v[3:]]
                elif v.startswith("in.("):
                    ids = {x.strip('"') for x in v[4:-1].split(",")}
                    out = [r for r in out if str(r.get(k)) in ids]
            return out

        async def get_rows(t, p, **k):
            if t not in db:
                import httpx
                raise httpx.HTTPStatusError("404", request=None, response=mock.Mock(status_code=404))
            return [dict(r) for r in filtra(t, p)]

        async def patch_rows(t, p, d, **k):
            filas = filtra(t, p)
            for r in filas:
                r.update(d)
            return filas

        async def delete_rows(t, p, **k):
            quitar = {id(r) for r in filtra(t, p)}
            borrados.append((t, len(quitar)))
            db[t] = [r for r in db[t] if id(r) not in quitar]

        async def upsert_rows(t, filas, **k):
            db[t].extend(filas)
            return []

        plan = {"fusiones": [{"queda": "b", "van": ["c"], "parche": {"nombre": "C"},
                              "fusionados": [{"contacto_borrado_id": "c", "eb_id": "78", "eb_estatus": "Activo"}]}]}
        with mock.patch.multiple(S.db, get_rows=get_rows, patch_rows=patch_rows, delete_rows=delete_rows,
                                 upsert_rows=upsert_rows):
            r = asyncio.run(S.aplicar(plan, "org"))
            self.assertEqual(r["grupos_aplicados"], 1)
            # Idempotente: la segunda vez no encuentra a quién borrar.
            self.assertEqual(asyncio.run(S.aplicar(plan, "org"))["grupos_aplicados"], 0)
        self.assertEqual([c["id"] for c in db["contactos"]], ["b"])
        self.assertEqual(db["contactos"][0]["nombre"], "C")
        self.assertEqual(sorted((x["tarea_id"], x["contacto_id"]) for x in db["tareas_contactos"]), [("T", "b"), ("U", "b")])
        self.assertEqual(db["actividades"][0]["contacto_id"], "b")
        fus = db["contactos_fusionados"][0]
        self.assertEqual((fus["contacto_id"], fus["eb_id"], fus["datos"]["nombre"]), ("b", "78", "C"))


class Reporte(unittest.TestCase):
    def test_cuadra_solo_si_todo_es_igual(self):
        eb = {("propiedades", "published"): 10, ("tareas", "total"): 5, ("intereses", "total"): 6}
        cecil = {("propiedades", "published"): 10, ("tareas", "total"): 5, ("intereses", "total"): 5}
        paquete = {("tareas", "total"): 5, ("intereses", "total"): 6}
        rep = armar_reporte(eb, cecil, paquete, {("intereses", "total"): 1})
        self.assertTrue(rep["cuadra"], a_texto(rep))
        rep = armar_reporte(eb, {**cecil, ("propiedades", "published"): 9}, paquete, {("intereses", "total"): 1})
        self.assertFalse(rep["cuadra"])
        self.assertEqual(rep["diferencias"][0]["diferencia"], -1)

    def test_paquete_incompleto_o_sin_manifiesto_no_cuadra(self):
        rep = armar_reporte({("tareas", "total"): 5}, {("tareas", "total"): 4}, {("tareas", "total"): 4})
        self.assertFalse(rep["cuadra"])
        rep = armar_reporte({("listas", "total"): None}, {("listas", "total"): 2}, {})
        self.assertFalse(rep["cuadra"])
        self.assertFalse(armar_reporte({}, {}, {})["cuadra"])


if __name__ == "__main__":
    unittest.main()
