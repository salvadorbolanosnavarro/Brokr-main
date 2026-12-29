// fotos-ligeras.js · Las listas usan una versión ligera de cada foto (720 px,
// WebP). bkFoto(url) da su dirección; si aún no existe, el servidor la hace en
// ese momento (core/fotos_ligeras.py) y, si no puede, se ve la original.
(function () {
  'use strict';
  var FOTO = /^(https:\/\/[a-z0-9]+\.supabase\.co\/storage\/v1\/object\/public\/fotos-propiedades\/)([A-Za-z0-9._-]{5,160}\.(?:jpe?g|png|webp))$/i;
  window.bkFoto = function (u) { var m = FOTO.exec(u || ''); return m ? m[1] + 'mini/' + m[2] + '.webp' : (u || ''); };
  // En captura: antes que el onerror de la propia imagen («Sin foto»).
  document.addEventListener('error', function (e) {
    var i = e.target; if (!i || i.tagName !== 'IMG') return;
    var m = /^(.*\/fotos-propiedades\/)mini\/(.+)\.webp$/.exec(i.src), original = i.dataset.original;
    if (m) { i.dataset.original = m[1] + m[2]; i.src = 'https://api.broquer.app/fotos/mini/' + m[2]; }
    else if (original && i.src !== original && /\/fotos\/mini\//.test(i.src)) i.src = original;
    else return;
    e.stopImmediatePropagation();
  }, true);
})();
