#!/usr/bin/env bash
# macOS / Linux: ./start.sh
set -e
cd "$(dirname "$0")"
[ -x .venv/bin/python ] || python3 -m venv .venv
.venv/bin/python -m pip install -q --disable-pip-version-check -r requirements.txt
.venv/bin/python manage.py migrate -v0
.venv/bin/python manage.py setup_users
.venv/bin/python manage.py collectstatic --noinput -v0
echo "Running on http://localhost:8000 (first-run passwords: data/initial-passwords.txt)"
exec .venv/bin/waitress-serve --listen=0.0.0.0:8000 --threads=8 scu.wsgi:application
