# Innov-IA — tareas de desarrollo (la experiencia "npm run" de este repo).
#
#   make dev          backend (8000) + frontend (4200) a la vez
#   make dev-backend  solo el backend
#   make dev-frontend solo el frontend
#   make setup        venv del backend + node_modules del frontend (idempotente)
#   make test         tests del backend (pytest)
#   make lint         lint del backend (ruff)
#   make build        build de producción del frontend (ng build)
#
# Puertos: BACKEND_PORT=8001 FRONTEND_PORT=4210 make dev
#
# `run.sh` sigue siendo el motor de arranque (crea el entorno si falta y limpia
# los procesos hijos); la lista de dependencias de `setup` debe coincidir con
# `BACKEND_DEPS` de `run.sh`.

# Absoluta: las recetas cambian de directorio (cd backend) a mitad de tarea.
VENV := $(CURDIR)/backend/.venv

.DEFAULT_GOAL := help

.PHONY: help dev dev-backend dev-frontend setup ensure-backend test lint build

help: ## muestra las tareas disponibles
	@grep -E '^[a-zA-Z-]+:.*## ' $(MAKEFILE_LIST) | \
	 awk -F ':.*## ' '{printf "  \033[1;36m%-14s\033[0m %s\n", $$1, $$2}'

dev: ## backend (8000) + frontend (4200); Ctrl+C detiene ambos
	./run.sh

dev-backend: ## solo el backend (uvicorn --reload)
	./run.sh backend

dev-frontend: ## solo el frontend (ng serve)
	./run.sh frontend

setup: ensure-backend ## venv del backend + node_modules del frontend
	@[ -d frontend/node_modules ] || \
	  { echo "[dev] Instalando dependencias del frontend (npm install)..."; \
	    cd frontend && npm install --no-fund --no-audit; }

ensure-backend:
	@[ -x $(VENV)/bin/python ] || \
	  { echo "[dev] Creando el venv del backend ($(VENV))..."; \
	    python3 -m venv $(VENV) && \
	    $(VENV)/bin/pip install -U fastapi pydantic uvicorn pytest ruff httpx; }

test: ensure-backend ## tests del backend (pytest)
	cd backend && $(VENV)/bin/pytest -q

lint: ensure-backend ## lint del backend (ruff)
	cd backend && $(VENV)/bin/ruff check .

build: ## build de producción del frontend (ng build)
	cd frontend && npx --no-install ng build
