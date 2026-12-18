"""Facebook Page comments: read, reply and hide/unhide.

Meta permissions used (App Review):
- pages_read_engagement + pages_read_user_content: read the Page's posts and
  the comments people leave on them.
- pages_manage_engagement: reply to a comment as the Page and hide/unhide it.

Every call uses the token of the Page the user connected (or another Page the
user administers, resolved through /me/accounts), so a user can only touch
comments on Pages they manage.
"""
from __future__ import annotations

import re

import httpx
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from core.auth import get_user_id_from_token
from core.facebook_connection_store import get_facebook_meta_row
from core.facebook_graph import _fb_exigir_ok, _fb_paginate, _fb_request

router = APIRouter()

_ID = re.compile(r"^[0-9]+(_[0-9]+){0,2}$")
_PERMISO = (
    "Tu conexión de Facebook no incluye el permiso para administrar comentarios. "
    "Reconecta Facebook desde tu perfil y acepta todos los permisos."
)
_COMMENT_FIELDS = (
    "id,message,created_time,from{id,name},is_hidden,can_hide,can_comment,"
    "comment_count,like_count,permalink_url,parent{id}"
)


class FbCommentReply(BaseModel):
    comment_id: str
    message: str
    page_id: str = ""


class FbCommentHide(BaseModel):
    comment_id: str
    hidden: bool = True
    page_id: str = ""


def _valid_id(value: str, label: str) -> str:
    value = (value or "").strip()
    if not _ID.match(value):
        raise HTTPException(status_code=400, detail=f"{label} no válido")
    return value


async def _page_token(request: Request, page_id: str = "") -> tuple[str, str]:
    """Return (page_id, page_token) for a Page the signed-in user manages."""
    user_id = await get_user_id_from_token(request)
    if not user_id:
        raise HTTPException(status_code=401, detail="No autenticado")
    row = await get_facebook_meta_row(user_id)
    if not row:
        raise HTTPException(status_code=400, detail="Facebook no conectado")
    meta = row.get("meta") or {}
    target = (page_id or meta.get("page_id", "")).strip()
    if not target:
        raise HTTPException(status_code=400, detail="No hay página seleccionada.")
    if target == meta.get("page_id", ""):
        token = row.get("page_token", "")
    else:
        user_token = meta.get("user_token", "")
        if not user_token:
            raise HTTPException(status_code=400, detail="Reconecta tu Facebook.")
        async with httpx.AsyncClient(timeout=10) as client:
            paginas = await _fb_paginate(
                client,
                "me/accounts",
                token=user_token,
                params={"fields": "id,access_token", "limit": "100"},
                prefix="No se pudieron resolver las páginas",
            )
        match = next((p for p in paginas if p.get("id") == target), None)
        if not match:
            raise HTTPException(status_code=400, detail="No administras esa página.")
        token = match.get("access_token", "")
    if not token:
        raise HTTPException(status_code=400, detail="Reconecta tu Facebook.")
    return target, token


def _comment(c: dict) -> dict:
    autor = c.get("from") or {}
    return {
        "id": c.get("id", ""),
        "message": (c.get("message") or "").strip(),
        "created_time": c.get("created_time", ""),
        "autor": autor.get("name") or "Usuario de Facebook",
        "autor_id": autor.get("id", ""),
        "es_pagina": False,
        "is_hidden": bool(c.get("is_hidden")),
        "can_hide": bool(c.get("can_hide", True)),
        "can_comment": bool(c.get("can_comment", True)),
        "respuestas_total": int(c.get("comment_count") or 0),
        "likes": int(c.get("like_count") or 0),
        "permalink": c.get("permalink_url", ""),
    }


def _raise_permission(resp) -> None:
    if resp is not None and resp.status_code in (400, 403):
        text = resp.text or ""
        if any(code in text for code in ('"code":10', '"code":200', '"code":190', "permission")):
            raise HTTPException(status_code=403, detail=_PERMISO)


@router.get("/facebook/page-comments")
async def facebook_page_comments(request: Request, post_id: str = "", page_id: str = ""):
    """Comments on one Page post, newest first, each with its replies."""
    post_id = _valid_id(post_id, "post_id")
    page_id, token = await _page_token(request, page_id)
    async with httpx.AsyncClient(timeout=20) as client:
        resp = await _fb_request(
            client,
            "GET",
            f"{post_id}/comments",
            token=token,
            params={
                "fields": _COMMENT_FIELDS + ",comments.limit(25){" + _COMMENT_FIELDS + "}",
                "filter": "toplevel",
                "order": "reverse_chronological",
                "limit": "50",
            },
        )
        _raise_permission(resp)
        data = _fb_exigir_ok(resp, "No se pudieron leer los comentarios")

    comentarios = []
    for c in data.get("data") or []:
        item = _comment(c)
        item["es_pagina"] = item["autor_id"] == page_id
        respuestas = []
        for r in ((c.get("comments") or {}).get("data") or []):
            reply = _comment(r)
            reply["es_pagina"] = reply["autor_id"] == page_id
            respuestas.append(reply)
        respuestas.sort(key=lambda r: r["created_time"])
        item["respuestas"] = respuestas
        comentarios.append(item)
    return {"post_id": post_id, "page_id": page_id, "comentarios": comentarios}


@router.post("/facebook/page-comments/reply")
async def facebook_page_comment_reply(req: FbCommentReply, request: Request):
    """Reply to a comment as the Page."""
    comment_id = _valid_id(req.comment_id, "comment_id")
    message = (req.message or "").strip()
    if not message:
        raise HTTPException(status_code=400, detail="Escribe una respuesta.")
    if len(message) > 8000:
        raise HTTPException(status_code=400, detail="La respuesta es demasiado larga.")
    page_id, token = await _page_token(request, req.page_id)
    async with httpx.AsyncClient(timeout=20) as client:
        resp = await _fb_request(
            client, "POST", f"{comment_id}/comments", token=token, data={"message": message}
        )
        _raise_permission(resp)
        data = _fb_exigir_ok(resp, "No se pudo publicar la respuesta")
    return {"ok": True, "id": data.get("id", ""), "comment_id": comment_id, "page_id": page_id}


@router.post("/facebook/page-comments/hide")
async def facebook_page_comment_hide(req: FbCommentHide, request: Request):
    """Hide or unhide a comment on the Page (the author still sees it)."""
    comment_id = _valid_id(req.comment_id, "comment_id")
    page_id, token = await _page_token(request, req.page_id)
    async with httpx.AsyncClient(timeout=20) as client:
        resp = await _fb_request(
            client,
            "POST",
            comment_id,
            token=token,
            data={"is_hidden": "true" if req.hidden else "false"},
        )
        _raise_permission(resp)
        _fb_exigir_ok(resp, "No se pudo cambiar el comentario")
    return {"ok": True, "comment_id": comment_id, "is_hidden": req.hidden, "page_id": page_id}
