import logging
import time
from collections.abc import Callable, Iterator
from typing import Any

import httpx

from .exceptions import EskolareAPIError, EskolareAuthError, EskolareError
from .settings import EskolareSettings

logger = logging.getLogger("eskolare")

BASE_URLS = {
    "production": "https://api.eskolare.com",
    "development": "https://api.eskolare-development.com",
}
API_PREFIX = "/api/integrations/eskolare/"
RETRYABLE_STATUS = {429, 500, 502, 503, 504}

# TODO: confirmar o path exato na página "Support > Who Am I" da documentação
WHO_AM_I_PATH = "support/who-am-i/"


class EskolareClient:
    """Cliente HTTP da API de integração da Eskolare.

    Responsabilidades: autenticação Bearer, retry com backoff e paginação.
    Endpoints de negócio (orders, payments) ficam em repositórios/serviços
    que recebem este cliente por injeção.
    """

    def __init__(
        self,
        settings: EskolareSettings,
        *,
        transport: httpx.BaseTransport | None = None,   # injetável nos testes
        sleep: Callable[[float], None] = time.sleep,    # injetável nos testes
    ):
        self._settings = settings
        self._sleep = sleep
        self._base_url = BASE_URLS[settings.env] + API_PREFIX
        self._http = httpx.Client(
            base_url=self._base_url,
            headers={
                "Authorization": f"Bearer {settings.token.get_secret_value()}",
                "Accept": "application/json",
            },
            # Conexão/pool curtos: host fora do ar falha rápido; leitura pode demorar (páginas grandes)
            timeout=httpx.Timeout(connect=5, read=settings.timeout_seconds, write=10, pool=5),
            transport=transport,
        )

    # --- ciclo de vida -----------------------------------------------------
    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> "EskolareClient":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # --- API pública -------------------------------------------------------
    def get(self, path_or_url: str, params: dict | None = None) -> Any:
        return self._request("GET", path_or_url, params=params)

    def paginate(self, path: str, params: dict | None = None) -> Iterator[dict]:
        """Itera todos os itens de endpoints no formato {count,next,previous,results}."""
        url, query = path, params
        while url:
            page = self.get(url, params=query)
            yield from page.get("results", [])
            url, query = page.get("next"), None   # 'next' já traz a query completa
            if url:
                self._ensure_same_host(url)

    # --- internos ----------------------------------------------------------
    def _request(self, method: str, url: str, params: dict | None = None) -> Any:
        attempts = self._settings.max_retries + 1
        for attempt in range(1, attempts + 1):
            started = time.perf_counter()
            try:
                response = self._http.request(method, url, params=params)
            except httpx.TransportError as exc:
                if attempt == attempts:
                    raise EskolareError(f"Falha de rede: {type(exc).__name__}") from exc
                self._backoff(attempt)
                continue

            logger.info(
                "%s %s -> %s (%dms)",
                method, httpx.URL(url).path, response.status_code,
                (time.perf_counter() - started) * 1000,
            )
            if response.status_code in RETRYABLE_STATUS and attempt < attempts:
                self._backoff(attempt, response)
                continue
            return self._parse(response)
        raise AssertionError("inalcançável")

    @staticmethod
    def _parse(response: httpx.Response) -> Any:
        if response.status_code in (401, 403):
            raise EskolareAuthError(
                f"Token recusado pela Eskolare ({response.status_code}). "
                "Confira o token e o ambiente (production/development)."
            )
        if response.status_code >= 400:
            raise EskolareAPIError(response.status_code, response.text[:500])
        return response.json() if response.content else None

    def _backoff(self, attempt: int, response: httpx.Response | None = None) -> None:
        retry_after = response.headers.get("Retry-After") if response else None
        delay = float(retry_after) if retry_after and retry_after.isdigit() \
            else min(0.5 * 2 ** attempt, 8.0)
        logger.warning("Retry %d em %.1fs", attempt, delay)
        self._sleep(delay)

    def _ensure_same_host(self, url: str) -> None:
        # evita enviar o Bearer token para um host diferente via 'next'
        if httpx.URL(url).host != httpx.URL(self._base_url).host:
            raise EskolareError("URL de paginação aponta para outro host; abortado.")