#!/bin/bash
# Empaqueta Cecil en ios-app/www/ para la app de iOS (bundle com.broquer.app).
#
# La app ya no lleva las páginas de Broquer (raíz del repo): lleva la misma
# construcción de Cecil que se publica en cecilapp.co (scripts/build_cecil_canary.py),
# con la misma forma que le da el Worker cloudflare/cecil-app-worker.js:
#
#   www/                    → la construcción de Cecil (páginas en la raíz)
#   www/cecil/{brand,ui,styles,fonts}, www/cecil/mobile-fields.css
#                           → los mismos archivos, porque la construcción los
#                             pide con rutas absolutas /cecil/...
#   www/ui/cecil-rollout.js, www/ui/cecil-error-probe.js
#                           → los de producción (raíz del repo), igual que en cecilapp.co
set -euo pipefail

SRC="$(cd "$(dirname "$0")/.." && pwd)"
# Destino: ios-app/www (o el que se pase como argumento, para las pruebas).
DEST="${1:-$(cd "$(dirname "$0")" && pwd)/www}"
BUILDER="$SRC/scripts/build_cecil_canary.py"

# La construcción sale de dos commits fijos (DESIGN_REF y BASE_REF). En un clon
# corto (CI) hay que traer la historia para poder leerlos.
if [ "$(git -C "$SRC" rev-parse --is-shallow-repository)" = "true" ]; then
  git -C "$SRC" fetch --quiet --unshallow --no-tags origin
fi
for VAR in DESIGN_REF BASE_REF; do
  REF="$(sed -n "s/^$VAR = '\([0-9a-f]\{40\}\)'.*/\1/p" "$BUILDER")"
  [ -n "$REF" ] || { echo "✖ No encuentro $VAR en $BUILDER" >&2; exit 1; }
  git -C "$SRC" cat-file -e "$REF^{commit}" 2>/dev/null || git -C "$SRC" fetch --quiet --no-tags origin "$REF"
done

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
python3 "$BUILDER" --output "$TMP/cecil"
BUILD="$TMP/cecil"

# La landing es para la web: la app abre en el inicio de sesión y no carga sus videos.
rm -rf "$BUILD/landing"

rm -rf "$DEST"
mkdir -p "$DEST/cecil" "$DEST/ui"
cp -R "$BUILD/." "$DEST/"
for D in brand ui styles fonts; do
  [ -d "$BUILD/$D" ] && cp -R "$BUILD/$D" "$DEST/cecil/$D"
done
cp "$BUILD/mobile-fields.css" "$DEST/cecil/mobile-fields.css"
cp "$SRC/ui/cecil-rollout.js" "$SRC/ui/cecil-error-probe.js" "$DEST/ui/"

[ -f "$DEST/index.html" ] || { echo "✖ La construcción de Cecil no trae index.html" >&2; exit 1; }
grep -q 'data-cecil-llegada' "$DEST/index.html" || { echo "✖ www/index.html no es la construcción de Cecil" >&2; exit 1; }

echo "✔ Cecil empaquetado: $(find "$DEST" -type f | wc -l | tr -d ' ') archivos en www/"
