#!/usr/bin/env sh
set -eu

if [ "${RUN_MIGRATIONS:-true}" = "true" ]; then
  echo "[entrypoint] Running Alembic migrations (flask db upgrade)..."
  flask --app "app:create_app()" db upgrade
fi

if [ "${SEED_DEMO_ON_START:-false}" = "true" ]; then
  echo "[entrypoint] Seeding idempotent demo data (flask seed-demo)..."
  flask --app "app:create_app()" seed-demo
fi

exec "$@"
