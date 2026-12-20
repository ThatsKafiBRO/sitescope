#!/usr/bin/env bash
# Sets SiteScope up on Google Cloud: Cloud SQL, Secret Manager, a service account
# that may only connect to the database, and the Cloud Run service.
#
#   deploy/setup.sh          first run: everything, then deploy
#   deploy/setup.sh deploy   later runs: build and deploy the current checkout only
#
# Run from the repository root with gcloud signed in. Keys are read from the caller's
# environment (GEMINI_API_KEY, ANTHROPIC_API_KEY, PAGESPEED_API_KEY) and never written
# to a file; a key that is not set gets no secret and the feature behind it stays off.
set -euo pipefail

# ---- variables -----------------------------------------------------------------
PROJECT_ID="${PROJECT_ID:?set PROJECT_ID to the Google Cloud project id}"
REGION="${REGION:-europe-west1}"
SERVICE="${SERVICE:-sitescope}"
SERVICE_ACCOUNT="${SERVICE_ACCOUNT:-sitescope-run}"
SQL_INSTANCE="${SQL_INSTANCE:-sitescope-db}"
SQL_VERSION="${SQL_VERSION:-POSTGRES_16}"
SQL_TIER="db-f1-micro"
SQL_STORAGE_GB=10
DB_NAME="${DB_NAME:-sitescope}"
DB_USER="${DB_USER:-sitescope}"
LLM_MODE="${LLM_MODE:-auto}"
# Cloud Run: the values of the architecture document.
CPU=1
MEMORY=2Gi
MIN_INSTANCES=1
MAX_INSTANCES=1
REQUEST_TIMEOUT_SECONDS=900
# --------------------------------------------------------------------------------

SA_EMAIL="${SERVICE_ACCOUNT}@${PROJECT_ID}.iam.gserviceaccount.com"
SQL_CONNECTION="${PROJECT_ID}:${REGION}:${SQL_INSTANCE}"
# Secret name = environment variable the application reads it from.
KEY_SECRETS="GEMINI_API_KEY ANTHROPIC_API_KEY PAGESPEED_API_KEY"
# Sign-in, mail and the allowlist (deploy/settings.md): known only once the service has
# an address, so they are usually created by hand and bound by "setup.sh deploy".
KEY_SECRETS="$KEY_SECRETS PUBLIC_URL ALLOWLIST SMTP_USERNAME SMTP_PASSWORD"
KEY_SECRETS="$KEY_SECRETS GITHUB_CLIENT_ID GITHUB_CLIENT_SECRET GOOGLE_CLIENT_ID GOOGLE_CLIENT_SECRET"

gcloud config set project "$PROJECT_ID"

put_secret() { # name, value: a new secret the service account alone may read
  printf '%s' "$2" | gcloud secrets create "$1" --replication-policy=automatic --data-file=-
  gcloud secrets add-iam-policy-binding "$1" \
    --member="serviceAccount:${SA_EMAIL}" --role=roles/secretmanager.secretAccessor
}

retry() { # command...: IAM needs a moment before it knows a new account
  local attempt
  for attempt in 1 2 3 4 5 6; do
    "$@" && return 0
    echo "Not ready yet (attempt ${attempt} of 6); trying again in 10 seconds." >&2
    sleep 10
  done
  return 1
}

if [ "${1:-all}" = all ]; then
  gcloud services enable run.googleapis.com sqladmin.googleapis.com \
    secretmanager.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com

  # "gcloud run deploy --source" builds as the default Compute Engine account; without
  # this role the build is refused with 403.
  project_number="$(gcloud projects describe "$PROJECT_ID" --format='value(projectNumber)')"
  retry gcloud projects add-iam-policy-binding "$PROJECT_ID" \
    --member="serviceAccount:${project_number}-compute@developer.gserviceaccount.com" \
    --role=roles/run.builder --condition=None

  # The only project-wide role of the account the application runs as. A binding made
  # right after the account fails with "does not exist" until IAM has caught up.
  gcloud iam service-accounts create "$SERVICE_ACCOUNT" --display-name="SiteScope Cloud Run"
  retry gcloud projects add-iam-policy-binding "$PROJECT_ID" \
    --member="serviceAccount:${SA_EMAIL}" --role=roles/cloudsql.client --condition=None

  # Shared-core tiers exist only in the Enterprise edition.
  gcloud sql instances create "$SQL_INSTANCE" --database-version="$SQL_VERSION" \
    --edition=enterprise --tier="$SQL_TIER" --region="$REGION" \
    --storage-type=SSD --storage-size="$SQL_STORAGE_GB"
  gcloud sql databases create "$DB_NAME" --instance="$SQL_INSTANCE"
  # Hex, so the password needs no escaping inside the database address.
  db_password="$(openssl rand -hex 24)"
  gcloud sql users create "$DB_USER" --instance="$SQL_INSTANCE" --password="$db_password"

  # Cloud Run mounts the instance as a Unix socket under /cloudsql.
  put_secret SITESCOPE_DATABASE_URL \
    "postgresql+asyncpg://${DB_USER}:${db_password}@/${DB_NAME}?host=/cloudsql/${SQL_CONNECTION}"
  for key in $KEY_SECRETS; do
    if [ -n "${!key:-}" ]; then put_secret "SITESCOPE_${key}" "${!key}"; fi
  done
fi

# Secrets reach the container as environment variables; only those that exist are bound.
secrets="SITESCOPE_DATABASE_URL=SITESCOPE_DATABASE_URL:latest"
for key in $KEY_SECRETS; do
  if gcloud secrets describe "SITESCOPE_${key}" >/dev/null 2>&1; then
    secrets="${secrets},SITESCOPE_${key}=SITESCOPE_${key}:latest"
  fi
done

# One instance, always on, CPU always allocated: audits and the browser live in memory
# and keep running after the request that started them has gone.
gcloud run deploy "$SERVICE" --source . --region="$REGION" \
  --service-account="$SA_EMAIL" --allow-unauthenticated \
  --cpu="$CPU" --memory="$MEMORY" \
  --min-instances="$MIN_INSTANCES" --max-instances="$MAX_INSTANCES" \
  --no-cpu-throttling --timeout="$REQUEST_TIMEOUT_SECONDS" \
  --add-cloudsql-instances="$SQL_CONNECTION" \
  --set-secrets="$secrets" \
  --set-env-vars="SITESCOPE_LLM=${LLM_MODE},SITESCOPE_BEHIND_PROXY=true"

url="$(gcloud run services describe "$SERVICE" --region="$REGION" --format='value(status.url)')"
echo "Service address: ${url}"
curl --fail --silent --show-error "${url}/health"
echo
