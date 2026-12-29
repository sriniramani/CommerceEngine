#!/bin/bash
# Azure Container Apps + Key Vault + Blob Storage. Not run yet: it needs your subscription.
#   GROUP=safeotc REGION=westus2 bash deploy/azure/container-app.sh      (from the project root)
# Container Apps has no lasting disk by default, so a restart clears the SQLite data (demo only).
# For a Foundry hosted agent, wrap agents/runtimes/foundry_agent.py as Microsoft's guide describes.
set -euo pipefail
: "${GROUP:?}" "${REGION:?}"
id=$(az account show --query id -o tsv | tr -d - | cut -c1-8)
registry="safeotc$id" vault="safeotc-$id" storage="safeotc$id"
secret() { openssl rand -base64 32 | tr '+/' '-_' | tr -d '=\n'; }
az group create -n "$GROUP" -l "$REGION"
az acr create -g "$GROUP" -n "$registry" --sku Basic
az acr build -r "$registry" -t safeotc:1 -f deploy/Dockerfile --build-arg CLOUD=azure .
az identity create -g "$GROUP" -n safeotc
principal=$(az identity show -g "$GROUP" -n safeotc --query principalId -o tsv)
identity=$(az identity show -g "$GROUP" -n safeotc --query id -o tsv)
client=$(az identity show -g "$GROUP" -n safeotc --query clientId -o tsv)
az keyvault create -g "$GROUP" -n "$vault" --enable-rbac-authorization
az storage account create -g "$GROUP" -n "$storage" --allow-blob-public-access false --min-tls-version TLS1_2
az storage container create --account-name "$storage" -n cards --auth-mode login
grant() { az role assignment create --assignee-object-id "$principal" --assignee-principal-type ServicePrincipal --role "$1" --scope "$2"; }
grant "Key Vault Crypto User" "$(az keyvault show -n "$vault" --query id -o tsv)"
grant "Storage Blob Delegator" "$(az storage account show -n "$storage" --query id -o tsv)"
grant "Storage Blob Data Contributor" "$(az storage account show -n "$storage" --query id -o tsv)"
grant "AcrPull" "$(az acr show -n "$registry" --query id -o tsv)"
az keyvault key create --vault-name "$vault" -n envelope --kty RSA --size 3072
key=$(az keyvault key show --vault-name "$vault" -n envelope --query key.kid -o tsv)
az containerapp env create -g "$GROUP" -n safeotc -l "$REGION"
# Internal: not reachable from the internet until you add your own sign-in.
az containerapp create -g "$GROUP" -n safeotc --environment safeotc --image "$registry.azurecr.io/safeotc:1" \
  --registry-server "$registry.azurecr.io" --registry-identity "$identity" --user-assigned "$identity" \
  --ingress internal --target-port 8000 --min-replicas 1 --max-replicas 1 \
  --secrets "app-secret=$(secret)" "admin-key=$(secret)" \
  --env-vars SAFEOTC_ENV=prod SAFEOTC_SIMULATE=1 SAFEOTC_KMS=azure "SAFEOTC_KMS_KEY=$key" "AZURE_CLIENT_ID=$client" \
  "SAFEOTC_OBJECTS=azure:https://$storage.blob.core.windows.net/cards" SAFEOTC_APP_SECRET=secretref:app-secret SAFEOTC_ADMIN_KEY=secretref:admin-key
