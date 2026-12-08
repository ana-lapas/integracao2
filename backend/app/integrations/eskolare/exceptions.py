class EskolareError(Exception):
    """Erro base da integração."""


class EskolareAuthError(EskolareError):
    """Token inválido, expirado ou sem permissão (401/403)."""


class EskolareAPIError(EskolareError):
    def __init__(self, status_code: int, body: str):
        super().__init__(f"Eskolare respondeu {status_code}: {body}")
        self.status_code = status_code
        self.body = body