# Innov-IA

Plataforma web para la **captura, estructuración y evaluación automatizada de iniciativas
de innovación** con la ayuda de un servicio de inferencia de IA (cualquier endpoint
compatible con OpenAI: vLLM, Ollama, llama.cpp local o proveedor online).

- **Backend:** FastAPI (Python), arquitectura por features, persistencia en JSON (sin base de datos).
- **Frontend:** Angular + Tailwind CSS, por features, con guards por rol.
- **IA:** cliente agnóstico del motor — cambiar de modelo o de motor es un cambio de
  configuración (`backend/.env`), nunca de código.

## Requisitos

- Python 3.12+ y Node.js 20+ (npm).
- Un servicio de inferencia **solo** para las funciones de IA (captura asistida, mejoras,
  refinamiento, debate, evaluación). Sin él, el sistema degrada a manual.

## Cómo correrlo

```bash
make dev
```

Levanta el backend (puerto 8000) y el frontend (puerto 4200) a la vez; la primera vez crea
`backend/.venv` e instala todo. Ctrl+C detiene ambos.

```bash
make dev-backend    # solo el backend
make dev-frontend   # solo el frontend
make test           # tests del backend (pytest)
make lint           # lint del backend (ruff)
make build          # build de producción del frontend
```

- Puertos alternativos: `BACKEND_PORT=8001 FRONTEND_PORT=4210 make dev`.
- Equivalente sin make: `./run.sh [backend|frontend]`.

## Configuración

Copia `backend/.env.example` a `backend/.env` (plantilla documentada: es la única fuente
de verdad de la configuración) y ajusta:

- `INNOV_ASSISTANT_BASE_URL` y `INNOV_ASSISTANT_MODEL`: el endpoint (local u online) y el modelo.
- `INNOV_ASSISTANT_API_KEY`: solo para proveedores online.
- `INNOV_ADMIN_USERNAME` / `INNOV_ADMIN_PASSWORD`: administrador inicial sembrado en el
  primer arranque (por defecto `admin` / `admin123`; cámbialo).

Los datos persistentes viven en `backend/data/` (ignorada por git).

## Verificar

- `curl http://localhost:8000/health` → `{"status":"ok"}`
- Abre `http://localhost:4200` e inicia sesión con el administrador.

## Estructura

```
backend/    API FastAPI (features/, shared/, tests/)
frontend/   App Angular (src/app/features/, src/app/shared/)
specs/      especificación, plan, tareas y grupos de desarrollo del MVP
docs/       constitution y guías técnicas
```

Especificación y estado: `specs/001-innovation-evaluation-mvp/` (spec.md, plan.md,
tasks.md, groups/).
