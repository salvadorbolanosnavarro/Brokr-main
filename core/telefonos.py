"""One canonical form for Mexican phone numbers: 52 + 10 digits.

normalize_phone_mx() is the single function every place that stores or looks
up a contact's phone must use (WhatsApp webhook, CRM, imports). The database
applies the same rule with public.normalize_phone_mx() in a trigger on
`contactos`, so rows written by the web app directly are canonical too.

  "+52 1 (443) 227-5275" -> "524432275275"
  "5214432275275"        -> "524432275275"   (old WhatsApp mobile prefix)
  "524432275275"         -> "524432275275"
  "443 227 5275"         -> "524432275275"
  "0444432275275"        -> "524432275275"   (old 044/045 dialing prefix)

Anything that is not recognisably Mexican (other country codes, short or
odd numbers) keeps its digits untouched, and text with letters (e.g. an
extension) is returned as it came, so nothing is ever destroyed.
"""
from __future__ import annotations

import re

_SOLO_FORMATO = re.compile(r"^[\d\s+\-().]*$")


def solo_digitos(valor) -> str:
    return re.sub(r"\D", "", str(valor or ""))


def normalize_phone_mx(valor) -> str:
    """Canonical '52' + 10 digits for Mexican numbers ('' for empty input)."""
    crudo = str(valor or "").strip()
    if not crudo:
        return ""
    if not _SOLO_FORMATO.match(crudo):
        return crudo  # has letters ("ext. 12", "ver notas"): never mangle
    d = solo_digitos(crudo)
    if d.startswith("00"):
        d = d[2:]
    if len(d) == 13 and d.startswith("521"):
        return "52" + d[3:]
    if len(d) == 13 and d[:3] in ("044", "045"):
        return "52" + d[3:]
    if len(d) == 12 and d.startswith("52"):
        return d
    if len(d) == 10:
        return "52" + d
    return d


def clave_telefono(valor) -> str:
    """Matching key: last 10 digits of the canonical number (same as the
    generated tel_norm / wa_norm columns of `contactos`)."""
    return solo_digitos(normalize_phone_mx(valor))[-10:]


def variantes_wa(valor) -> list[str]:
    """Every spelling WhatsApp may use for the same Mexican number.

    Meta sends Mexican mobiles as 521XXXXXXXXXX in some events and
    52XXXXXXXXXX in others; both must find the same contact.
    """
    canon = normalize_phone_mx(valor)
    d = solo_digitos(canon)
    if len(d) == 12 and d.startswith("52"):
        return [d, "521" + d[2:]]
    return [d] if d else []
