#!/usr/bin/env bash
#
# run.sh — levanta el backend (uvicorn --reload) y el frontend (ng serve) a la
# vez, desde la raíz del repositorio.
#
# Uso:
#   ./run.sh             backend (puerto 8000) + frontend (puerto 4200)
#   ./run.sh backend     solo el backend
#   ./run.sh frontend    solo el frontend
#
# Variables de entorno:
#   BACKEND_PORT   puerto del backend   (default: 8000)
#   FRONTEND_PORT  puerto del frontend  (default: 4200)
#
# Las variables del backend (INNOV_ADMIN_PASSWORD, INNOV_ASSISTANT_BASE_URL, …) se
# heredan del entorno o de `backend/.env` — no hace falta exportarlas aquí.
#
# La primera vez crea `backend/.venv` e instala las dependencias, y corre
# `npm install` en `frontend/` si falta `node_modules`.
#
# Nota: el backend se corre SIEMPRE con `backend/` como directorio de
# trabajo: guarda sus stores JSON en `backend/data/` (ruta relativa).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKEND_DIR="$ROOT/backend"
FRONTEND_DIR="$ROOT/frontend"
BACKEND_PORT="${BACKEND_PORT:-8000}"
FRONTEND_PORT="${FRONTEND_PORT:-4200}"
SERVICE="${1:-both}"

BACKEND_DEPS=(fastapi pydantic uvicorn pytest ruff httpx)

c() { printf '\033[%sm%s\033[0m' "$1" "$2"; }
log() { printf '%s %s\n' "$(c '1;34' '[dev]')" "$*"; }
die() { printf '%s %s\n' "$(c '1;31' '[dev]')" "$*" >&2; exit 1; }

command -v python3 >/dev/null 2>&1 || die "Falta python3 en el PATH."
command -v npm >/dev/null 2>&1 || die "Falta npm (Node.js 20+) en el PATH."

ensure_backend() {
  if [ ! -x "$BACKEND_DIR/.venv/bin/python" ]; then
    log "Creando el venv del backend (backend/.venv)..."
    python3 -m venv "$BACKEND_DIR/.venv"
    log "Instalando dependencias del backend: ${BACKEND_DEPS[*]}"
    "$BACKEND_DIR/.venv/bin/pip" install -U "${BACKEND_DEPS[@]}"
  fi
}

ensure_frontend() {
  if [ ! -d "$FRONTEND_DIR/node_modules" ]; then
    log "Instalando dependencias del frontend (npm install)..."
    (cd "$FRONTEND_DIR" && npm install --no-fund --no-audit)
  fi
}

declare -A PIDS=()
declare -a NAMES=()

# start <nombre> <directorio> <comando...>
#
# Corre el comando en su propio grupo de procesos (setsid) para poder matar el
# árbol completo con una sola señal: uvicorn spawnea reloader+worker y
# `ng serve` spawnea el hijo de vite (matar solo el PID wrapper lo huérfanos).
start() {
  local name="$1" dir="$2"
  shift 2
  if command -v setsid >/dev/null 2>&1; then
    (cd "$dir" && exec setsid "$@") &
  else
    (cd "$dir" && exec "$@") &
  fi
  PIDS["$name"]=$!
  NAMES+=("$name")
}

CLEANED_UP=0
cleanup() {
  # Idempotente: puede llegar por la trap INT/TERM y por la llamada explícita.
  [ "$CLEANED_UP" = "1" ] && return 0
  CLEANED_UP=1
  trap - INT TERM EXIT
  log "Deteniendo servicios..."
  local name pid
  for name in "${NAMES[@]}"; do
    pid="${PIDS[$name]}"
    # Con setsid el pgid == pid: -pid mata el grupo completo.
    kill -TERM -- "-$pid" 2>/dev/null || kill -TERM "$pid" 2>/dev/null || true
  done
  wait 2>/dev/null || true
}
trap cleanup INT TERM EXIT

case "$SERVICE" in
  both)
    ensure_backend
    ensure_frontend
    start backend "$BACKEND_DIR" .venv/bin/uvicorn app.main:app --reload --port "$BACKEND_PORT"
    start frontend "$FRONTEND_DIR" npx --no-install ng serve --port "$FRONTEND_PORT"
    log "Backend:  http://127.0.0.1:$BACKEND_PORT  (API docs en /docs)"
    log "Frontend: http://127.0.0.1:$FRONTEND_PORT"
    log "Ctrl+C detiene ambos."
    ;;
  backend)
    ensure_backend
    start backend "$BACKEND_DIR" .venv/bin/uvicorn app.main:app --reload --port "$BACKEND_PORT"
    log "Backend:  http://127.0.0.1:$BACKEND_PORT  (API docs en /docs)"
    log "Ctrl+C detiene el servicio."
    ;;
  frontend)
    ensure_frontend
    start frontend "$FRONTEND_DIR" npx --no-install ng serve --port "$FRONTEND_PORT"
    log "Frontend: http://127.0.0.1:$FRONTEND_PORT"
    log "Ctrl+C detiene el servicio."
    ;;
  *)
    die "Uso: $0 [backend|frontend]"
    ;;
esac

# Si un servicio muere solo, se detiene el otro.
set +e
wait -n
exit_code=$?
set -e
cleanup
exit "$exit_code"
