import asyncio
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from fastapi import FastAPI
from fastapi.testclient import TestClient
from routers import cecil_ui as pilot
from scripts.build_cecil_canary import build
from scripts.build_pages_pilot import package
ROOT = Path(__file__).resolve().parents[1]

# The production builder refuses to run when the checkout differs from its pinned
# base (protection against shipping an outdated design). The staging sync tests
# a main+staging merge, which always differs; it sets this variable and runs
# these two tests separately on the untouched main tree. Quality never sets it.
COMBINED_STAGING_TREE = os.environ.get('CECIL_BUILD_TREE') == 'staging-combined'
SKIP_COMBINED = unittest.skipIf(COMBINED_STAGING_TREE, 'production build guard runs on the main tree, not main+staging')

class PilotTests(unittest.TestCase):
    def setUp(self):
        self.app=FastAPI();self.app.include_router(pilot.router)
        self.client=TestClient(self.app)

    def state(self,enabled=False,ids='',user='owner',todos=False,mudanza=False,equipo=False):
        cfg=SimpleNamespace(cecil_ui_enabled=enabled,cecil_ui_user_ids=ids,cecil_ui_todos=todos,cecil_mudanza=mudanza)
        with patch.object(pilot,'settings',cfg),patch.object(pilot,'require_user_id',AsyncMock(return_value=user)),\
             patch.object(pilot,'es_equipo_de',AsyncMock(side_effect=equipo if isinstance(equipo,Exception) else None,return_value=equipo)):
            return self.client.get('/ui/cecil')

    def test_launch_flags_default_off_and_need_master_switch(self):
        self.assertFalse(self.state(True,'owner').json()['mudanza'])
        self.assertFalse(self.state(False,'',todos=True,mudanza=True).json()['enabled'])
        self.assertFalse(self.state(False,'',todos=True,mudanza=True).json()['mudanza'])

    def test_todos_opens_cecil_to_every_signed_in_account(self):
        r=self.state(True,'',user='cualquier-cuenta',todos=True).json()
        self.assertEqual(r,{'enabled':True,'user_id':'cualquier-cuenta','mudanza':False})
        self.assertTrue(self.state(True,'owner',user='otra',todos=True).json()['enabled'])
        self.assertFalse(self.state(True,'owner',user='otra').json()['enabled'])

    def test_mudanza_only_for_eligible_accounts(self):
        self.assertTrue(self.state(True,'owner',mudanza=True).json()['mudanza'])
        self.assertFalse(self.state(True,'owner',user='otra',mudanza=True).json()['mudanza'])
        self.assertTrue(self.state(True,'',user='otra',todos=True,mudanza=True).json()['mudanza'])

    def test_team_of_a_listed_owner_gets_cecil_too(self):
        r=self.state(True,'owner',user='agente',mudanza=True,equipo=True).json()
        self.assertEqual(r,{'enabled':True,'user_id':'agente','mudanza':True})
        self.assertFalse(self.state(False,'owner',user='agente',equipo=True).json()['enabled'])

    def test_team_lookup_failure_is_unknown_never_revoked(self):
        r=self.state(True,'owner',user='agente',equipo=RuntimeError('db'))
        self.assertEqual(r.status_code,503);self.assertNotIn('enabled',r.json())
        self.assertTrue(self.state(True,'owner',equipo=RuntimeError('db')).json()['enabled'])

    def test_session_handoff_is_inlined_first_in_every_cecil_page(self):
        from scripts.build_cecil_canary import with_llegada, llegada_script, LLEGADA_MARK
        tag=llegada_script()
        self.assertTrue(tag.startswith(LLEGADA_MARK))
        page=with_llegada('<html><head lang="es"><meta charset="utf-8"><script>app()</script></head><body><header></header></body></html>',tag)
        self.assertLess(page.index(LLEGADA_MARK),page.index('app()'))
        self.assertEqual(page.count(LLEGADA_MARK),1)
        with self.assertRaises(ValueError):with_llegada('<html><header></header></html>',tag)

    def check_owner_menu(self,output):
        """Owner's menu (2026-12-23) and what production had and Cecil did not."""
        read=lambda name:(output/name).read_text()
        shell=read('app-shell.js')
        self.assertIn("const MENU = ['whatsapp','opinion-valor','isr','impuestos','contratos','crm','cumplimiento','mi-sitio','image-cleaner','finanzas'];",shell)
        self.assertIn("const MENU_CRM = ['props','contactos','clientes','buzon','buscador','estadisticas'];",shell)
        self.assertNotIn('TOOL_GROUPS',shell)
        self.assertNotIn('>Campañas</a>',shell)
        for key in ('video','firmas','ficha-manual','facebook-ads'):
            self.assertRegex(shell,r"\{ key:'"+key+r"',.*hidden:true")
        cards=re.findall(r'data-tool="([^"]+)"',read('index.html'))
        self.assertEqual(cards,['whatsapp.html','opinion-valor.html','isr.html','contratos.html','crm','cumplimiento.html','mi-sitio.html','image-cleaner.html','finanzas.html'])
        cleaner=read('image-cleaner.html')
        self.assertIn('onclick="useInFicha()"',cleaner)
        self.assertNotIn('onclick="useInVideo()"',cleaner)
        self.assertNotIn('onclick="useInFacebookAds()"',cleaner)
        self.assertIn('href="firmas.html"',read('contratos.html'))
        # Phones open the site's settings, not the public page.
        self.assertIn("window.bkOpenMiSitio = function () { location.href = 'mi-sitio.html'; };",shell)
        self.assertIn('id="pd-del-sub-aviso"',shell)
        self.assertIn('err.detalle',shell)
        self.assertIn('/usuario/eliminar-cuenta/suscripcion',read('guia-agente.html'))
        for name in ('contactos.html','clientes.html','contactos-ficha.js','clientes-ficha.js'):
            self.assertNotIn('wa.me/52',read(name),name)
        self.assertIn('ctCargarCambiosIA(c.id);',read('contactos-ficha.js'))
        self.assertIn('solo a Cecil</div>',read('whatsapp.html'))
        # EasyBroker commission: fixed amounts, sharing and the original date.
        self.assertIn('id="pf-comision"',read('propiedades.html'))
        self.assertIn('bkComision.texto(p)',read('propiedades-ficha.js'))
        # The totals come from the server, which uses the original date.
        self.assertIn('rpc/estadisticas_resumen',read('estadisticas.html'))
        self.assertIn('coalesce(fecha_alta, created_at)',(Path(__file__).resolve().parents[1]/'migracion-agenda-estadisticas.sql').read_text(encoding='utf-8'))
        self.assertIn('value="activa" checked',read('propiedades.html'))
        self.assertIn('cuandoVence(t)',read('tareas.html'))
        self.assertIn('pintarTotal()',read('buzon.js'))
        # Inicio: the rule that a task without time is not late today lives in
        # cecil_pantallas.js and is exercised by tests/check_cecil_pantallas.cjs.
        self.assertIn("CecilVistas?.inicio(document.getElementById('cx-hoy'), disabled)",read('home-design.js'))
        self.assertIn('fecha(t) < hoy',read('cecil-pantallas.js'))
        for name in ('propiedades.html','estadisticas.html'):
            self.assertIn('src="propiedades-comision.js"',read(name),name)
        self.assertTrue((output/'propiedades-comision.js').exists())

    def test_pilot_state_machine_preserves_session(self):
        subprocess.run(['node','tests/check_cecil_pilot_state.cjs'],cwd=Path(__file__).resolve().parents[1],check=True,capture_output=True)

    def test_error_probe_requires_transport_acceptance_and_strips_private_data(self):
        subprocess.run(['node','tests/check_cecil_error_probe.cjs'],cwd=Path(__file__).resolve().parents[1],check=True,capture_output=True)

    def test_default_off_and_empty_list_fail_closed(self):
        self.assertFalse(self.state().json()['enabled'])
        self.assertFalse(self.state(True).json()['enabled'])
        self.assertFalse(self.state(False,'owner').json()['enabled'])

    def test_exact_verified_id_only_and_no_cache(self):
        r=self.state(True,' owner , other ')
        self.assertTrue(r.json()['enabled']);self.assertIn('no-store',r.headers['cache-control'])
        self.assertEqual(r.headers['vary'],'Authorization')
        self.assertFalse(self.state(True,'owner-extra').json()['enabled'])
        self.assertFalse(self.state(True,'owner',user='another-account').json()['enabled'])

    def test_no_session_rejected(self):
        r=self.client.get('/ui/cecil');self.assertEqual(r.status_code,401)

    @SKIP_COMBINED
    def test_pages_artifact_keeps_original_and_excludes_backend(self):
        root=Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as d:
            output=Path(d)/'pages';package(output)
            for page in root.glob('*.html'):
                if not page.name.startswith('_'):
                    self.assertEqual((output/page.name).read_bytes(),page.read_bytes())
            self.assertTrue((output/'cecil/index.html').exists())
            self.assertTrue((output/'ui/cecil-rollout.js').exists())
            self.assertTrue((output/'intro.mp4').exists())
            self.assertFalse((output/'main.py').exists())
            self.assertFalse((output/'core').exists())
            self.assertFalse((output/'tests').exists())
            self.assertFalse(list(output.rglob('*.sql')))
            self.assertFalse((output/'production-pilot-private').exists())

    @SKIP_COMBINED
    def test_build_preserves_real_endpoints_and_excludes_demo(self):
        with tempfile.TemporaryDirectory() as d:
            output=Path(d)/'cecil';build(output)
            self.assertFalse((output/'demo-runtime.js').exists())
            # The tax calculators carry production's yearly values and rules.
            for name in ('impuestos-reglas.js','impuestos-avanzada.js'):
                self.assertIn('2027: 55673',(output/name).read_text())
                self.assertIn("exentoDesde: '2026-01-01'",(output/name).read_text())
            for name in ('impuestos.html','impuestos-avanzada.html'):
                self.assertIn('valoresDelAnio()',(output/name).read_text())
            isr=(output/'isr.html').read_text()
            self.assertIn('TABLA_ANEXO9_VENTA2026',isr)
            self.assertIn('getFactorTablaSAT(mesC, anioC, mesV, anioV);',isr)
            self.assertNotIn('Impuesto cedular',(output/'paises.js').read_text())
            self.assertFalse(list(output.rglob('*.py')))
            self.assertFalse(list(output.rglob('*.sql')))
            for page in output.glob('*.html'):
                text=page.read_text()
                self.assertEqual(text.count('<script data-cecil-llegada>'),1,page.name)
                self.assertLess(text.index('<script data-cecil-llegada>'),text.lower().index('</head>'),page.name)
            landing=(output/'landing.html').read_text()
            self.assertIn('Cecilia se encarga de tu oficina',landing)
            self.assertIn('href="registro.html"',landing)
            self.assertNotIn('data-yt=',landing)
            # Without a session, registro.html goes to the sign-up form, not to the sign-in one.
            self.assertIn("datos.set('crear', '1')",(output/'registro.html').read_text())
            self.assertIn("get('crear')==='1'){setTab('signup')",(output/'login.html').read_text())
            # Every file the landing asks for travels in the build; the clips come straight
            # from GitHub Pages because the cecilapp.co Worker does not forward Range requests.
            medios=set(re.findall(r'(?:https://broquer\.app)?/cecil/landing/([\w-]+\.\w+)',landing))
            self.assertGreater(len(medios),20)
            for name in medios:self.assertTrue((output/'landing'/name).is_file(),name)
            self.assertNotRegex(landing,r'src="/cecil/landing/[\w-]+\.mp4"')
            self.assertIn('.money-wrap>input[data-ui-field]',(output/'ui/cecil-production.css').read_text())
            self.assertIn('placeholder="Mensaje"',(output/'whatsapp.html').read_text())
            self.assertTrue((output/'brand/cecil-recorrido.mp4').is_file())
            self.assertTrue((output/'brand/cecil-recorrido.webp').is_file())
            shell=(output/'app-shell.js').read_text()
            self.assertIn("rollout.src='/ui/cecil-rollout.js'",shell)
            self.assertIn('https://api.broquer.app',shell)
            self.assertNotIn('broquer-demo.invalid',shell)
            self.assertNotIn('user-scalable=no', shell)
            self.assertNotIn('Guarda de escala en iOS', shell)
            css = (output/'mobile-fields.css').read_text()
            self.assertIn('font-size: max(16px, 1rem) !important', css)
            self.assertIn('touch-action: pan-y pinch-zoom !important', css)
            for page in output.glob('*.html'):
                self.assertNotIn('src="demo-runtime.js"',page.read_text())
                self.assertIn('href="/cecil/mobile-fields.css"', page.read_text())
                self.assertNotIn('user-scalable=no', page.read_text())
            self.assertIn('Cecil', (output/'index.html').read_text())
            # Connecting WhatsApp in Cecil uses production's Meta configuration.
            prod_cfg=re.search(r"const WA_CONFIG_ID = '(\d+)';",(ROOT/'whatsapp.html').read_text(encoding='utf-8')).group(1)
            self.assertIn(f"const WA_CONFIG_ID = '{prod_cfg}';",(output/'whatsapp.html').read_text())
            # Production modules the design lacks: shipped, branded and hooked.
            from scripts.build_cecil_canary import MODULOS_PRODUCCION
            for name in MODULOS_PRODUCCION:
                self.assertNotIn('Broquer',(output/name).read_text(),name)
            wa=(output/'whatsapp.html').read_text()
            self.assertEqual(wa.count('<script src="whatsapp-estados.js"></script>'),1)
            self.assertLess(wa.index('whatsapp-estados.js'),wa.index('const API_BASE'))
            self.assertIn('const fallo = w2EstadoMsg(m);',wa)
            for name in re.findall(r"src = '([\w-]+\.js)",(output/'whatsapp-estados.js').read_text()):
                self.assertTrue((output/name).is_file(),name)
            self.assertIn('src="colegas-pendientes.js"',(output/'propiedades.html').read_text())
            self.assertIn("clave: 'ver_whatsapp_equipo'",(output/'equipo.html').read_text())
            self.assertIn("d.tipo === 'colegas_pendientes'",(output/'capacitor-bridge.js').read_text())
            # "12 contactos" (not "12਌ontactos") and the WhatsApp search icon beside the text.
            prod_css=(output/'ui/cecil-production.css').read_text()
            self.assertIn("content:'\\00a0 contactos'",prod_css)
            self.assertIn("content:'\\00a0 clientes'",prod_css)
            self.assertNotIn("content:'\\00a0c",prod_css)
            self.assertIn('.w2-search[data-ui-search=true] svg{position:static',prod_css)
            self.check_owner_menu(output)
            with self.assertRaises(ValueError):build(output)


class CecilDesignTests(unittest.TestCase):
    def test_design_change_stops_the_build(self):
        from scripts import cecil_design
        for name in ('app-shell.js','index.html','contactos-ficha.js','whatsapp.html','mi-sitio.html'):
            with self.assertRaises(ValueError,msg=name):cecil_design.apply(name,'otro diseño')
        self.assertEqual(cecil_design.apply('blog.html','igual'),'igual')


class CecilLegalTests(unittest.TestCase):
    """Contract counterparty stays "Broquer"; clause 14.1 comes from production."""

    class Brand:
        @staticmethod
        def brand_asset(name, text):
            return text.replace('Broquer', 'Cecil')

    def test_contract_is_cecil_and_clause_from_production(self):
        from scripts.build_cecil_canary import cecil_legal, ROOT
        design = ('<p class="doc-date">Última actualización: 1 de enero</p>'
                  '<div id="panel-tyc"><p>Cecil</p><p>14.1. viejo Cecil.</p></div>'
                  '<div id="panel-contrato" class="tab-panel"><p>Contrato con Cecil (en adelante, "Cecil"); asistente Cecilia; hola@cecilapp.co</p></div>'
                  '<div id="panel-privacidad"><p>Cecil</p></div>')
        out = cecil_legal(design, self.Brand)
        a = out.index('<div id="panel-contrato"'); b = out.index('<div id="panel-privacidad"')
        self.assertNotIn('Broquer', out)
        self.assertIn('"Cecil"', out[a:b])
        self.assertIn('Cecilia;', out[a:b])
        self.assertIn('hola@cecilapp.co', out[a:b])
        self.assertIn('Cecil', out[b:])
        prod = (ROOT / 'legal.html').read_text(encoding='utf-8')
        self.assertIn('cancela automáticamente cualquier Suscripción activa', prod)
        self.assertIn('cancela automáticamente cualquier Suscripción activa', out[:a])
        self.assertNotIn('14.1. viejo', out)
        self.assertNotIn('1 de enero', out)
