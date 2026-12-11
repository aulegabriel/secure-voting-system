#!/usr/bin/env bash
# Render build script
set -o errexit
pip install -r requirements.txt
python manage.py collectstatic --noinput
python manage.py migrate --noinput

# Create the administrator from env vars (DJANGO_SUPERUSER_VOTER_CODE / _EMAIL / _PASSWORD).
# Ignored if the admin already exists.
if [ -n "$DJANGO_SUPERUSER_PASSWORD" ]; then
  python manage.py createsuperuser --noinput || true
fi

# Optional demo voters + sample election (SEED_DEMO=True). Safe to run repeatedly.
if [ "$SEED_DEMO" = "True" ]; then
  python manage.py seed_demo --open --no-admin
fi
