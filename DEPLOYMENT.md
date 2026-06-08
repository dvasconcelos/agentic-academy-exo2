# Manual Deployment on Azure

## Prerequisites

- [Docker](https://docs.docker.com/get-docker/) running locally (or use ACR Tasks to build in the cloud)
- [Azure CLI](https://learn.microsoft.com/en-us/cli/azure/install-azure-cli) installed with the `containerapp` extension

```bash
az login
az extension add --name containerapp --upgrade
```

---

## Variables

Set these once in your shell — every command below reuses them.

```bash
RG=rg-agentic-ai-academy
ACR=acragenticaiacademy
APP=dominique-qna-bot
ENV=cae-agentic-ai-academy
IMAGE_TAG=latest              # bump for each release, e.g. v1.0.0 or a git sha
IMAGE=$ACR.azurecr.io/$APP:$IMAGE_TAG
```

---

## 1. Build and push the Docker image

**Option A — build locally and push:**

```bash
az acr login --name $ACR

docker build -t $IMAGE .
docker push $IMAGE
```

**Option B — build directly in ACR (no local Docker needed):**

```bash
az acr build --registry $ACR --image $APP:$IMAGE_TAG .
```

---

## 2. Create the Container Apps environment (one-time)

```bash
az containerapp env create \
  --name $ENV \
  --resource-group $RG \
  --location westeurope
```

Skip if the environment already exists.

---

## 3. Deploy the app

### First deployment

```bash
ACR_PWD=$(az acr credential show --name $ACR --query "passwords[0].value" -o tsv)

az containerapp create \
  --name $APP \
  --resource-group $RG \
  --environment $ENV \
  --image $IMAGE \
  --registry-server $ACR.azurecr.io \
  --registry-username $ACR \
  --registry-password $ACR_PWD \
  --target-port 8000 \
  --ingress external \
  --min-replicas 1 \
  --max-replicas 1 \
  --cpu 0.5 --memory 1.0Gi \
  --secrets \
      "openai-key=<your-azure-openai-key>" \
      "storage-conn=<your-storage-connection-string>" \
  --env-vars \
      AZURE_OPENAI_ENDPOINT="https://qna-bot-resource.services.ai.azure.com" \
      AZURE_OPENAI_DEPLOYMENT="gpt-4.1-mini" \
      AZURE_OPENAI_API_VERSION="2024-12-01-preview" \
      AZURE_OPENAI_API_KEY=secretref:openai-key \
      AZURE_STORAGE_CONNECTION_STRING=secretref:storage-conn
```

### Subsequent deployments (image update only)

```bash
REV=r$(date +%Y%m%d%H%M%S)   # force a new revision so :latest is re-pulled

az containerapp update \
  --name $APP \
  --resource-group $RG \
  --image $IMAGE \
  --revision-suffix $REV
```

---

## 4. Get the public URL

```bash
az containerapp show \
  --name $APP \
  --resource-group $RG \
  --query properties.configuration.ingress.fqdn \
  -o tsv
```

Then test:

```bash
FQDN=$(az containerapp show --name $APP --resource-group $RG \
  --query properties.configuration.ingress.fqdn -o tsv)

curl --get --data-urlencode "query=When was Dataroots founded?" \
     "https://$FQDN/ask"
```

---

## Updating secrets

```bash
az containerapp secret set \
  --name $APP \
  --resource-group $RG \
  --secrets \
      "openai-key=<new-key>" \
      "storage-conn=<new-conn-str>"

# Restart to pick up the new values
az containerapp revision restart \
  --name $APP \
  --resource-group $RG \
  --revision $(az containerapp revision list --name $APP --resource-group $RG \
                 --query "[?properties.active].name" -o tsv)
```

---

## Useful commands

```bash
# View the running revision
az containerapp revision list --name $APP --resource-group $RG -o table

# Stream logs
az containerapp logs show --name $APP --resource-group $RG --follow

# Scale to zero (stop billing while idle)
az containerapp update --name $APP --resource-group $RG --min-replicas 0

# Delete everything
az containerapp delete --name $APP --resource-group $RG --yes
az containerapp env delete --name $ENV --resource-group $RG --yes
```
