"""Per-account visual rollout. Does not grant business permissions or change data.

Everything is off unless CECIL_UI_ENABLED is on:
- CECIL_UI_USER_IDS: the accounts that may use Cecil (pilot), plus the active
  members of the companies those accounts own.
- CECIL_UI_TODOS: every signed-in account may use Cecil (launch).
- CECIL_MUDANZA: eligible accounts on broquer.app are moved to cecilapp.co.
"""
from fastapi import APIRouter, HTTPException, Request, Response
from cecil_api.acceso import es_equipo_de
from core.auth import require_user_id
from core.config import settings

router = APIRouter()


@router.get('/ui/cecil')
async def cecil_ui(request: Request, response: Response):
    user_id = await require_user_id(request)
    response.headers['Cache-Control'] = 'private, no-store'
    response.headers['Vary'] = 'Authorization'
    allowed = {item.strip() for item in settings.cecil_ui_user_ids.split(',') if item.strip()}
    todos = getattr(settings, 'cecil_ui_todos', False) is True
    enabled = settings.cecil_ui_enabled is True and (todos or user_id in allowed)
    if settings.cecil_ui_enabled is True and not enabled:
        try:
            enabled = await es_equipo_de(user_id, allowed)
        except Exception as exc:
            # enabled:false means "revoked" and would throw the person out of
            # Cecil; an error means "unknown" and leaves them where they are.
            raise HTTPException(503, 'No se pudo comprobar el acceso a Cecil') from exc
    mudanza = enabled and getattr(settings, 'cecil_mudanza', False) is True
    return {'enabled': enabled, 'user_id': user_id, 'mudanza': mudanza}
