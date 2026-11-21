#!/bin/sh
# Backup of the recipe database - run it daily, e.g. from a scheduled task
# or cron:
#   /path/to/the/site/scripts/backup_db.sh
# Makes a safe copy (even while the site is in use), checks it, and keeps
# the last two weeks. Where the database and backups are comes from
# server.env (see server.env.example).

cd "$(dirname "$0")/.." || exit 1
if [ ! -f server.env ]; then
   echo "server.env not found in $(pwd) - copy server.env.example to server.env and fill it in"
   exit 1
fi
set -a
. ./server.env
set +a

DATA=${RECIPE_DATA_DIR:-data}
DB=${RECIPE_DB:-$DATA/recipe.db}
BACKUP_DIR=${RECIPE_BACKUP_DIR:-$DATA/backups}
KEEP_DAYS=${RECIPE_BACKUP_KEEP_DAYS:-14}

[ -f "$DB" ] || { echo "Database not found: $DB"; exit 1; }
mkdir -p "$BACKUP_DIR" || exit 1
TARGET="$BACKUP_DIR/recipe_$(date +%Y-%m-%d).db"

sqlite3 "$DB" ".backup '$TARGET'" || { echo "Backup FAILED"; exit 1; }

# Check the copy is readable before removing old ones
if [ "$(sqlite3 "$TARGET" 'PRAGMA integrity_check;')" != "ok" ]; then
   echo "Backup check FAILED for $TARGET"
   exit 1
fi

find "$BACKUP_DIR" -name 'recipe_*.db' -mtime +"$KEEP_DAYS" -delete
echo "Backed up to $TARGET"
