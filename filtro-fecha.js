// Broquer · Filtro de fecha con periodo a la medida.
//
// Se engancha a cualquier <select data-rango-fecha> de filtros de fecha
// (hoy / esta semana / este mes…) y le agrega "Fecha exacta" y "Elegir
// periodo". Con "Fecha exacta" aparece junto al select un solo campo de
// fecha (un día completo); con "Elegir periodo", dos: Desde y Hasta. Todos
// con el calendario normal (input type="date", el mismo que el periodo de
// Finanzas). Cada cambio dispara el onchange del select, así que la página
// vuelve a pintar como siempre; solo pregunta bkRangoFecha.contiene(select,
// iso) cuando el valor es "dia" o "rango" (bkRangoFecha.esPropio(valor)).

(function () {
  const campos = new WeakMap();   // select → { caja, desde, hasta, dia, cajaDia }

  function enlazar(sel) {
    if (campos.has(sel)) return;
    const optDia = document.createElement('option');
    optDia.value = 'dia';
    optDia.textContent = 'Fecha exacta';
    sel.appendChild(optDia);
    const opt = document.createElement('option');
    opt.value = 'rango';
    opt.textContent = 'Elegir periodo';
    sel.appendChild(opt);

    const cajaDia = document.createElement('span');
    cajaDia.className = 'filtro-fecha-rango';
    cajaDia.hidden = true;
    cajaDia.innerHTML = '<input type="date" class="filtro-select" aria-label="Fecha" title="Fecha"/>';
    sel.insertAdjacentElement('afterend', cajaDia);
    const dia = cajaDia.querySelector('input');
    dia.addEventListener('change', () => sel.dispatchEvent(new Event('change')));

    const caja = document.createElement('span');
    caja.className = 'filtro-fecha-rango';
    caja.hidden = true;
    caja.innerHTML =
      '<input type="date" class="filtro-select" aria-label="Desde" title="Desde"/>' +
      '<span aria-hidden="true">–</span>' +
      '<input type="date" class="filtro-select" aria-label="Hasta" title="Hasta"/>';
    cajaDia.insertAdjacentElement('afterend', caja);
    const [desde, hasta] = caja.querySelectorAll('input');
    campos.set(sel, { caja, desde, hasta, dia, cajaDia });

    const repintar = () => {
      if (desde.value && hasta.value && hasta.value < desde.value) {
        [desde.value, hasta.value] = [hasta.value, desde.value];
      }
      sel.dispatchEvent(new Event('change'));
    };
    desde.addEventListener('change', repintar);
    hasta.addEventListener('change', repintar);

    const abrir = (c, input) => {
      c.hidden = false;
      try { input.showPicker(); } catch { input.focus(); }
    };
    sel.addEventListener('change', () => {
      if (sel.value === 'rango') { if (caja.hidden) abrir(caja, desde); }
      else caja.hidden = true;
      if (sel.value === 'dia') { if (cajaDia.hidden) abrir(cajaDia, dia); }
      else cajaDia.hidden = true;
    });
  }

  // Fecha exacta: el día completo, en la hora local. Periodo: sin fechas
  // puestas no filtra; con solo una, queda abierto de ese lado. Ambos días
  // se incluyen completos.
  function contiene(sel, iso) {
    const el = typeof sel === 'string' ? document.getElementById(sel) : sel;
    const c = campos.get(el);
    if (!c) return true;
    let desde = c.desde.value, hasta = c.hasta.value;
    if (el.value === 'dia') desde = hasta = c.dia.value;
    if (!desde && !hasta) return true;
    if (!iso) return false;
    const d = new Date(iso);
    if (desde && d < new Date(desde + 'T00:00:00')) return false;
    if (hasta) {
      const fin = new Date(hasta + 'T00:00:00');
      fin.setDate(fin.getDate() + 1);
      if (d >= fin) return false;
    }
    return true;
  }
  const esPropio = (v) => v === 'dia' || v === 'rango';

  function enlazarTodos() {
    document.querySelectorAll('select[data-rango-fecha]').forEach(enlazar);
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', enlazarTodos);
  else enlazarTodos();

  window.bkRangoFecha = { enlazar, contiene, esPropio };
})();
