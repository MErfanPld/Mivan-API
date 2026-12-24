#!/bin/sh
# Render free services have no pre-deploy command or durable local disk.
set -eu
[ "${MIVAN_QA_MODE:-0}" = "1" ] && [ "${DJANGO_PRODUCTION:-0}" = "0" ] && [ "${MIVAN_QA_LOCAL_LOOPBACK:-0}" = "0" ] || {
    echo 'Refusing QA start without explicit QA mode.' >&2; exit 1;
}
cd /app
python manage.py qa_guard
python manage.py migrate --noinput
if [ "${MIVAN_QA_PUBLISH_SEED:-0}" = "1" ]; then
    python manage.py bootstrap_qa --publish-seed
else
    python manage.py bootstrap_qa
fi
python manage.py collectstatic --noinput
# One process: locmem throttles are atomic only within a single worker. Two
# threads suffice for this test-only instance; no persistent uploaded files.
exec gunicorn config.wsgi:application --bind "0.0.0.0:${PORT:-10000}" \
    --workers 1 --threads 2 --timeout 120 --access-logfile - --error-logfile -
