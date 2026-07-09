# CI/CD — GitHub Actions → Azure (dev)

Repo: **sunny-dev007/FinOpsAI** · Environment: **`client-dev`**  
Web App: **`finops0`** → https://finops0.azurewebsites.net

## Workflows

| File | Purpose |
|------|---------|
| `.github/workflows/ci.yml` | pytest + frontend build |
| `.github/workflows/deploy-client-dev.yml` | OIDC deploy + App Settings |

## OIDC setup (one-time)

```bash
APP_NAME="finops-github-oidc"
az ad app create --display-name "$APP_NAME"
APP_ID=$(az ad app list --display-name "$APP_NAME" --query "[0].appId" -o tsv)
az ad sp create --id "$APP_ID"

az ad app federated-credential create --id "$APP_ID" --parameters '{
  "name": "github-client-dev",
  "issuer": "https://token.actions.githubusercontent.com",
  "subject": "repo:sunny-dev007/FinOpsAI:environment:client-dev",
  "audiences": ["api://AzureADTokenExchange"]
}'

SP_OBJECT_ID=$(az ad sp show --id "$APP_ID" --query id -o tsv)
WEBAPP_ID="/subscriptions/aef8d17c-557e-41f2-ad90-e8f4015ddb63/resourceGroups/AZET-RG-Hanover/providers/Microsoft.Web/sites/finops0"

az role assignment create --assignee-object-id "$SP_OBJECT_ID" --assignee-principal-type ServicePrincipal \
  --role "Website Contributor" --scope "$WEBAPP_ID"
```

## GitHub secrets (`client-dev`)

| Secret | Notes |
|--------|-------|
| `AZURE_CLIENT_ID` | OIDC app ID |
| `AZURE_TENANT_ID` | `d7758e8f-1df3-489f-86b5-a2254f55f9cc` |
| `AZURE_SUBSCRIPTION_ID` | `aef8d17c-557e-41f2-ad90-e8f4015ddb63` |
| `SQL_PASSWORD` | `finops_app` login password (from `infra/setup-sql-login.py`) |
| `OPENAI_API_KEY` | Temporary personal Azure OpenAI key |
| `QDRANT_URL` / `QDRANT_API_KEY` | Temporary personal Qdrant |
| `BLOB_STORAGE_CONNECTION_STRING` | `az storage account show-connection-string -g AZET-RG-Hanover -n finops0st -o tsv` |
| `AI_SEARCH_API_KEY` | `az search admin-key show -g AZET-RG-Hanover --service-name finops-search --query primaryKey -o tsv` |

## Order

1. `./infra/cleanup-previous-deploy.sh` (if old names exist)
2. `./infra/deploy-client.sh`
3. GitHub secrets + push branch
4. `./infra/configure-appsettings.sh`
