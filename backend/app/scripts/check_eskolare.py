"""Smoke test: valida token + slug contra a API real da Eskolare.
Uso: python -m app.scripts.check_eskolare
"""
import json
import logging

from app.integrations.eskolare import EskolareAPIError, EskolareAuthError, EskolareClient, EskolareSettings

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")


def main() -> int:
    settings = EskolareSettings()
    print(f"Ambiente: {settings.env} | slug: {settings.institution_slug}")

    with EskolareClient(settings) as client:
        try:
            # Endpoint que EXISTE na doc: List Customers
            data = client.get("accounts/customers/", params={"limit": 1})
            print(json.dumps(data, indent=2, ensure_ascii=False)[:1000])
        except EskolareAuthError as exc:
            print(f"❌ Auth: {exc}")
            return 1
        except EskolareAPIError as exc:
            print(f"❌ API {exc.status_code}: {exc}")
            return 1

    print("✅ Token + slug válidos")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())