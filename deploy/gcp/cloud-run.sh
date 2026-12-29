#!/bin/bash
# Google Cloud Run + Cloud KMS + Cloud Storage. Not run yet: it needs your project.
#   PROJECT=my-project REGION=us-west1 bash deploy/gcp/cloud-run.sh      (from the project root)
# Cloud Run has no lasting disk and SQLite needs one, so every restart clears sessions, orders and
# the audit log. Good enough for a demo. For real use, move safeotc/store.py to Cloud SQL first.
set -euo pipefail
: "${PROJECT:?}" "${REGION:?}"
image="$REGION-docker.pkg.dev/$PROJECT/safeotc/app:$(date +%Y%m%d%H%M)"
sa="safeotc@$PROJECT.iam.gserviceaccount.com"
key="projects/$PROJECT/locations/$REGION/keyRings/safeotc/cryptoKeys/envelope"
gcloud config set project "$PROJECT"
gcloud services enable run.googleapis.com cloudkms.googleapis.com cloudbuild.googleapis.com \
  artifactregistry.googleapis.com secretmanager.googleapis.com iamcredentials.googleapis.com
gcloud artifacts repositories create safeotc --repository-format=docker --location="$REGION" || true
gcloud iam service-accounts create safeotc || true
gcloud kms keyrings create safeotc --location="$REGION" || true
gcloud kms keys create envelope --keyring=safeotc --location="$REGION" --purpose=encryption || true
gcloud kms keys add-iam-policy-binding envelope --keyring=safeotc --location="$REGION" \
  --member="serviceAccount:$sa" --role=roles/cloudkms.cryptoKeyEncrypterDecrypter
gcloud storage buckets create "gs://$PROJECT-safeotc" --location="$REGION" \
  --uniform-bucket-level-access --public-access-prevention || true
gcloud storage buckets add-iam-policy-binding "gs://$PROJECT-safeotc" \
  --member="serviceAccount:$sa" --role=roles/storage.objectAdmin
gcloud iam service-accounts add-iam-policy-binding "$sa" \
  --member="serviceAccount:$sa" --role=roles/iam.serviceAccountTokenCreator  # signs links
for name in app-secret admin-key; do
  gcloud secrets describe "safeotc-$name" >/dev/null 2>&1 || openssl rand -base64 32 \
    | tr '+/' '-_' | tr -d '=\n' | gcloud secrets create "safeotc-$name" --data-file=-
  gcloud secrets add-iam-policy-binding "safeotc-$name" \
    --member="serviceAccount:$sa" --role=roles/secretmanager.secretAccessor
done
gcloud builds submit --config=/dev/stdin . <<YAML
steps:
- name: gcr.io/cloud-builders/docker
  args: [build, -f, deploy/Dockerfile, --build-arg, CLOUD=gcp, -t, $image, .]
images: [$image]
YAML
# Private: only people with roles/run.invoker can open it.
gcloud run deploy safeotc --image="$image" --region="$REGION" --service-account="$sa" \
  --no-allow-unauthenticated --max-instances=1 --memory=512Mi --port=8000 \
  --set-secrets="SAFEOTC_APP_SECRET=safeotc-app-secret:latest,SAFEOTC_ADMIN_KEY=safeotc-admin-key:latest" \
  --set-env-vars="SAFEOTC_ENV=prod,SAFEOTC_SIMULATE=1,SAFEOTC_KMS=gcp,SAFEOTC_KMS_KEY=$key,SAFEOTC_OBJECTS=gs://$PROJECT-safeotc"
