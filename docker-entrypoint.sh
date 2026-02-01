#!/usr/bin/env sh
set -e

project_root="/app/newsApp"
env_file="$project_root/.env"

build_setup_args() {
  setup_args="--non-interactive --db sqlite"

  if [ "${NEWSAPP_CREATE_ADMIN:-}" = "1" ] || \
     [ -n "${NEWSAPP_ADMIN_USERNAME:-}" ] || \
     [ -n "${NEWSAPP_ADMIN_EMAIL:-}" ] || \
     [ -n "${NEWSAPP_ADMIN_PASSWORD:-}" ]; then
    setup_args="$setup_args --create-admin"
    [ -n "${NEWSAPP_ADMIN_USERNAME:-}" ] && setup_args="$setup_args --admin-username ${NEWSAPP_ADMIN_USERNAME}"
    [ -n "${NEWSAPP_ADMIN_EMAIL:-}" ] && setup_args="$setup_args --admin-email ${NEWSAPP_ADMIN_EMAIL}"
    [ -n "${NEWSAPP_ADMIN_PASSWORD:-}" ] && setup_args="$setup_args --admin-password ${NEWSAPP_ADMIN_PASSWORD}"
  fi

  if [ "${NEWSAPP_ENABLE_X_API:-}" = "1" ] || \
     [ -n "${NEWSAPP_X_CLIENT_ID:-}" ] || \
     [ -n "${NEWSAPP_X_CLIENT_SECRET:-}" ] || \
     [ -n "${NEWSAPP_X_REDIRECT_URI:-}" ]; then
    setup_args="$setup_args --enable-x-api"
    [ -n "${NEWSAPP_X_CLIENT_ID:-}" ] && setup_args="$setup_args --x-client-id ${NEWSAPP_X_CLIENT_ID}"
    [ -n "${NEWSAPP_X_CLIENT_SECRET:-}" ] && setup_args="$setup_args --x-client-secret ${NEWSAPP_X_CLIENT_SECRET}"
    [ -n "${NEWSAPP_X_REDIRECT_URI:-}" ] && setup_args="$setup_args --x-redirect-uri ${NEWSAPP_X_REDIRECT_URI}"
    [ -n "${NEWSAPP_X_POST_ON_APPROVAL:-}" ] && setup_args="$setup_args --x-post-on-approval ${NEWSAPP_X_POST_ON_APPROVAL}"
  fi

  echo "$setup_args"
}

run_setup() {
  setup_args=$(build_setup_args)
  python "$project_root/manage.py" setup $setup_args
}

if [ "${NEWSAPP_SKIP_SETUP:-}" = "1" ]; then
  exec "$@"
fi

if [ "${NEWSAPP_RUN_SETUP:-}" = "1" ]; then
  run_setup
  exec "$@"
fi

db_engine=""
db_name=""
if [ -f "$env_file" ]; then
  db_engine=$(grep -E '^DB_ENGINE=' "$env_file" | tail -n1 | cut -d= -f2-)
  db_name=$(grep -E '^DB_NAME=' "$env_file" | tail -n1 | cut -d= -f2-)
fi

case "$db_engine" in
  *mysql*)
    exec "$@"
    ;;
esac

if [ -z "$db_name" ]; then
  db_name="$project_root/db.sqlite3"
fi

if [ ! -f "$db_name" ]; then
  run_setup
fi

exec "$@"
