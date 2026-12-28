"""Un agente que usa otro correo en EasyBroker sigue siendo la misma cuenta."""
import asyncio
import unittest
from unittest import mock

from core import contact_import


class CorreoEasyBroker(unittest.TestCase):
    def test_el_correo_de_easybroker_gana_a_un_nombre_repetido(self):
        async def filas(tabla, params, **_kw):
            if tabla == "organizacion_miembros":
                return [{"user_id": "u1", "correo_easybroker": "Viejo@x.mx"}, {"user_id": "u2", "correo_easybroker": None},
                        {"user_id": "u3", "correo_easybroker": "dos@x.mx"}]
            return [{"id": "u1", "nombre": "Rodrigo", "email": "nuevo@x.mx"}, {"id": "u2", "nombre": "Rodrigo", "email": "dos@x.mx"}]
        with mock.patch.object(contact_import, "get_rows", filas):
            mapa = asyncio.run(contact_import.map_org_agents("o", "u"))
        # El correo de una cuenta nunca lo toma otra.
        self.assertEqual(mapa["por_email"], {"nuevo@x.mx": "u1", "viejo@x.mx": "u1", "dos@x.mx": "u2"})


if __name__ == "__main__":
    unittest.main()
