"""Error único de la API de Cecil: código HTTP + mensaje legible en español."""
from __future__ import annotations

from typing import Any


class ErrorCecil(Exception):
    def __init__(self, status: int, mensaje: str, detalle: Any = None):
        super().__init__(mensaje)
        self.status = int(status)
        self.mensaje = str(mensaje)
        self.detalle = detalle

    def cuerpo(self) -> dict:
        cuerpo = {"error": self.mensaje, "status": self.status}
        if self.detalle not in (None, "", {}, []):
            cuerpo["detalle"] = self.detalle
        return cuerpo


def mensaje_de(payload: Any, por_defecto: str) -> str:
    """Saca un mensaje legible de una respuesta de error (FastAPI o PostgREST)."""
    if isinstance(payload, dict):
        for llave in ("detail", "message", "error", "mensaje"):
            valor = payload.get(llave)
            if isinstance(valor, str) and valor.strip():
                return valor.strip()[:500]
            if isinstance(valor, dict):
                interno = mensaje_de(valor, "")
                if interno:
                    return interno
            if isinstance(valor, list) and valor:
                primero = valor[0]
                if isinstance(primero, dict) and primero.get("msg"):
                    return str(primero["msg"])[:500]
    return por_defecto
