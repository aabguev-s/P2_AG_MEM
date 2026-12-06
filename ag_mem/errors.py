"""Errores con la forma del contrato v1.0 y utilidades para no filtrar el token."""
import re

_TOKEN_RE = re.compile(r"access_token=[^&\s'\"]+")


def limpiar_token(texto):
    """Oculta el token en cualquier texto que vaya a logs o mensajes."""
    return _TOKEN_RE.sub("access_token=***", str(texto))


class IGError(Exception):
    """code: TIMEOUT | INVALID_INPUT | DATA_NOT_FOUND | EXTERNAL_API_ERROR ..."""

    def __init__(self, code, message, retryable=False, ig_code=None):
        super().__init__(message)
        self.code, self.message, self.retryable, self.ig_code = code, message, retryable, ig_code

    def to_contract(self):
        return {"code": self.code, "message": self.message, "retryable": self.retryable}
