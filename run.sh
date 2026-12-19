#!/bin/bash
# Starts the site with Gunicorn - the command your host's process manager
# (or you) runs. This server's own settings - where the data lives, https,
# the port - are in server.env next to this script (see server.env.example).

cd "$(dirname "$0")" || exit 1

# Without server.env the site would start a new, empty database in the
# wrong place - so don't start at all
if [ ! -f server.env ]; then
   echo "server.env not found in $(pwd) - copy server.env.example to server.env and fill it in" >&2
   exit 1
fi
set -a                  # every setting in server.env reaches the site
. ./server.env
set +a

VENV=${RECIPE_VENV:-.venv}
LOG_DIR=${RECIPE_LOG_DIR:-${RECIPE_DATA_DIR:-data}/logs}
mkdir -p "$LOG_DIR" || exit 1

export PYTHONPATH=$PYTHONPATH:$(pwd)

# "exec" makes Gunicorn replace this script instead of running as a child,
# so the process manager's restart signal reaches Gunicorn directly and it
# reloads cleanly (no second copy fighting over the port).
# Note: a reload keeps the settings it started with - after changing
# server.env, stop the site and start it again.
#
# Workers and threads: each worker runs several threads, and each thread
# handles one request at a time. With two workers, a slow page (the first
# scaled recipe, a cookbook download) doesn't make everyone wait. Threads
# ("gthread") also stop one idle or slow connection from tying up a whole
# worker, which the plain one-request-per-worker kind ("sync") allows.
# Access log: Gunicorn's usual line plus, at the end, how long the request
# took in seconds - to find slow pages.
exec "$VENV/bin/gunicorn" --log-level info \
   --workers "${RECIPE_WORKERS:-2}" \
   --worker-class gthread --threads "${RECIPE_THREADS:-4}" \
   --error-logfile "$LOG_DIR/error.log" --access-logfile "$LOG_DIR/access.log" \
   --access-logformat '%(h)s %(l)s %(u)s %(t)s "%(r)s" %(s)s %(b)s "%(f)s" "%(a)s" %(L)s' \
   --bind "${RECIPE_BIND:-0.0.0.0:8080}" app:app
