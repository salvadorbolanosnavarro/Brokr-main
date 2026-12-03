"""Assign each WhatsApp chat to a team member.

Rules (owner, 2026-12-03):
  * Whoever can see a chat (owner/admin of the team, or the owner of the
    number) can assign it to any active member of that team, or unassign it.
    The assignee can also hand it to someone else or release it.
  * The assignee sees and answers that chat even when the number isn't
    theirs, and gets a notification when it's assigned and on every new
    message from the client.
  * Assigning does not change the AI: it keeps its current mode.
"""
from __future__ import annotations

from datetime import datetime, timezone


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


async def ids_con_asignado(user_id: str, conversacion_id: str | None, *, _ids_visibles, sb_get) -> list[str]:
    """Visible owners for one chat: the usual ones, plus the number's owner
    when this chat is assigned to the caller."""
    ids = list(await _ids_visibles(user_id))
    if not conversacion_id:
        return ids
    filas = await sb_get("wa2_conversaciones", {"id": f"eq.{conversacion_id}",
                                                "select": "user_id,asignado_a", "limit": "1"})
    if filas and filas[0].get("asignado_a") == user_id and filas[0].get("user_id") not in ids:
        ids.append(filas[0]["user_id"])
    return ids


async def miembros_del_equipo(owner_id: str, *, sb_get, get_org_context) -> list[dict]:
    """Active members of the team that owns the number (or just the owner)."""
    ctx = await get_org_context(owner_id)
    if not ctx or not ctx.get("org_id"):
        perfiles = await sb_get("usuarios", {"id": f"eq.{owner_id}", "select": "id,nombre,email", "limit": "1"})
        p = perfiles[0] if perfiles else {}
        return [{"user_id": owner_id, "nombre": p.get("nombre"), "email": p.get("email")}]
    filas = await sb_get("organizacion_miembros", {"org_id": f"eq.{ctx['org_id']}", "activo": "eq.true",
                                                   "select": "user_id,rol_org"})
    filas = [f for f in filas if f.get("user_id")]
    if filas:
        perfiles = await sb_get("usuarios", {"id": f"in.({','.join(f['user_id'] for f in filas)})",
                                             "select": "id,nombre,email"})
        por_id = {p["id"]: p for p in perfiles}
        for f in filas:
            f.update({k: por_id.get(f["user_id"], {}).get(k) for k in ("nombre", "email")})
    if not any(f["user_id"] == owner_id for f in filas):
        filas.insert(0, {"user_id": owner_id})
    return filas


def nombre_de(miembro: dict | None) -> str:
    if not miembro:
        return "alguien del equipo"
    return (miembro.get("nombre") or (miembro.get("email") or "").split("@")[0] or "alguien del equipo").strip()


async def asignar_core(conversacion_id: str, asignar_a: str | None, request, *, _require_user, _ids_visibles,
                       sb_get, sb_patch, _in_filter, HTTPException, get_org_context, enviar_push,
                       _guardar_nota_sistema=None) -> dict:
    user_id = await _require_user(request)
    ids = await ids_con_asignado(user_id, conversacion_id, _ids_visibles=_ids_visibles, sb_get=sb_get)
    filas = await sb_get("wa2_conversaciones", {"id": f"eq.{conversacion_id}", "user_id": _in_filter(ids),
                                                "select": "id,user_id,contacto_id,asignado_a", "limit": "1"})
    if not filas:
        raise HTTPException(status_code=404, detail="Conversación no encontrada")
    conv = filas[0]
    asignar_a = (asignar_a or "").strip() or None
    miembros = await miembros_del_equipo(conv["user_id"], sb_get=sb_get, get_org_context=get_org_context)
    por_id = {m["user_id"]: m for m in miembros}
    if asignar_a and asignar_a not in por_id:
        raise HTTPException(status_code=400, detail="Esa persona no es parte del equipo.")
    if asignar_a == conv.get("asignado_a"):
        return {"ok": True, "asignado_a": asignar_a, "sin_cambios": True}

    ok = await sb_patch("wa2_conversaciones", {"id": f"eq.{conversacion_id}"},
                        {"asignado_a": asignar_a, "asignado_por": user_id if asignar_a else None,
                         "asignado_at": _now() if asignar_a else None})
    if not ok:
        raise HTTPException(status_code=500,
                            detail="No se pudo asignar. ¿Ya corriste la migración de asignación de chats?")

    contacto = await sb_get("wa2_contactos", {"id": f"eq.{conv['contacto_id']}", "select": "nombre,wa_id",
                                              "limit": "1"})
    cliente = ((contacto[0].get("nombre") or contacto[0].get("wa_id")) if contacto else None) or "un cliente"
    quien = nombre_de(por_id.get(user_id))
    if _guardar_nota_sistema:
        texto = (f"📌 {quien} le asignó este chat a {nombre_de(por_id.get(asignar_a))}."
                 if asignar_a else f"📌 {quien} dejó este chat sin asignar.")
        try:
            await _guardar_nota_sistema(conv["user_id"], conv["contacto_id"], conversacion_id, texto)
        except Exception:
            pass
    if asignar_a and asignar_a != user_id:
        await enviar_push(asignar_a, "Te asignaron un chat",
                          f"{quien} te pasó el chat de {cliente}. Ya lo puedes atender.",
                          datos={"tipo": "whatsapp", "conversation_id": conversacion_id})
    return {"ok": True, "asignado_a": asignar_a}


async def equipo_core(request, numero_id: str | None, *, _require_user, _ids_visibles, sb_get, _in_filter,
                      get_org_context) -> dict:
    """People a chat can be assigned to (the team of the number's owner)."""
    user_id = await _require_user(request)
    owner = user_id
    if numero_id:
        ids = await _ids_visibles(user_id)
        filas = await sb_get("wa2_numeros", {"id": f"eq.{numero_id}", "user_id": _in_filter(ids),
                                             "select": "user_id", "limit": "1"})
        if filas:
            owner = filas[0]["user_id"]
    miembros = await miembros_del_equipo(owner, sb_get=sb_get, get_org_context=get_org_context)
    return {"yo": user_id, "miembros": [{"user_id": m["user_id"], "nombre": nombre_de(m)} for m in miembros]}


async def avisar_asignado(item: dict, owner_id: str, titulo: str, *, sb_get, enviar_push) -> None:
    """New client message on an assigned chat: the assignee hears about it too."""
    try:
        filas = await sb_get("wa2_conversaciones", {"id": f"eq.{item['conversacion_id']}",
                                                    "select": "asignado_a", "limit": "1"})
    except Exception:
        return
    asignado = filas[0].get("asignado_a") if filas else None
    if asignado and asignado != owner_id:
        await enviar_push(asignado, titulo, item.get("texto") or "",
                          datos={"tipo": "whatsapp", "conversation_id": item["conversacion_id"]})
