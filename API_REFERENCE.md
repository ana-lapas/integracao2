

## 1. Endpoints Eskolare (usar / não usar)

### ✅ Usar

| Endpoint | Uso |
|---|---|
| `GET accounts/customers/` | Lista customers (296) |
| `GET catalog/categories/` | Mapeamento de categorias |
| `GET catalog/products/` | Salvar no banco e verificar possiveis atualizações |
| `GET orders/` | Ainda não testado |
| `GET payments/` | Ainda não testado |

### ❌ NÃO usar

- `basket`, `billing-links`, `shipments`, `withdrawals`,
  `commission-invoices` — fora do escopo.

### Formato (customer)

```json
{
  "uid": "uuid", "email": "string|null",
  "first_name": "string", "last_name": "string",
  "tax_document": "string|null", "phone_number": "string|null",
  "external_id": "string|null", "status": "granted|pending|denied",
  "is_active": true,
  "site": { "uid": "uuid", "subdomain": "string" },
  "date_created": "ISO-8601", "date_updated": "ISO-8601"
}
```