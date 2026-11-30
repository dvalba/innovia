# Grupo 23 — Ampliación v2.6: conversación libre con el asistente + chips de captura sin contexto

**Vertical:** backend: `free_chat_prompt` + use case `free_chat` + `POST /assistant/chat`
(lenguaje natural en español, sin persistencia, contexto de empresa vigente, 503 con reintento
si el asistente cae) + chips de captura sin contexto de empresa (opciones genéricas razonables,
ya resuelto en el prompt de opciones) ↔ frontend: vista `/asistente` (conversación en memoria,
reintento ante 503, limpiar) + ítem de menú. RF-30, RF-5, RF-22, RNF-1, casos 32–33, D16, D24.

## Estado

> ✅ **Completado** — 2/2 tareas. Ampliación de alcance v2.6 autorizada por el propietario del
> producto (spec RF-30/RF-5, casos 32–33, D16/D24): backend `pytest -q` 892 verdes,
> `ruff check .` limpio, `ng build` verde.

## Tareas (orden de ejecución)

- [x] **T-091** _(BE)_ — Conversación libre con el asistente: `free_chat_prompt` en `assistant/domain/prompts.py` (sistema: el asistente responde en **lenguaje natural (español)** a una conversación libre, sin preguntas fijas, campos ni chips; enraizada en el contexto de empresa vigente y en la conversación hasta el momento; sin contexto de empresa → aviso de que no hay contexto definido y **no inventar** datos de la empresa (caso 24, RF-22); salida: texto directo, sin JSON ni marcas); use case `assistant/use_cases/free_chat.py` (validación pura: `messages` lista no vacía ≤ 40, cada `text` no vacío ≤ 2000 y `author` ∈ {`usuario`, `asistente`} → 422 con `details.problems`; asistente `None` / `ping()` falso / `AssistantUnavailable` en `generate` → `AssistantUnavailable` con mensaje en español, 503, RNF-1, caso 32; construye el prompt con el contexto de empresa vigente (wiring en `app/deps.py`: `AssistantClientDep` + contexto de la feature `org`, patrón de las demás operaciones de IA, sin imports cruzados, D12) y la conversación; devuelve `{reply}`); endpoint `POST /assistant/chat` en `assistant/routers/assistant.py` (**cualquier sesión activa**: `SessionDep`, sin guard de rol); **no se persiste nada**: no crea conversación de captura, idea ni borrador (D16). Tests unitarios en `tests/unit/features/assistant/test_free_chat.py` (validación 422: lista vacía, >40, `author` inválido, `text` >2000; 503 con cliente falso caído; el prompt incluye contexto y conversación; contexto vacío → aviso sin inventar; sin persistencia) y API en `tests/api/test_free_chat_api.py` (200 `{reply}` con asistente falso, 422 payload inválido, 503 IA caída, 401 sin sesión); `pytest -q` y `ruff check .` verdes
- [x] **T-092** _(FE)_ — Vista `/asistente`: página `conversacion` en la feature `assistant` con interfaz de chat (burbujas: usuario a la derecha, asistente a la izquierda, con autor y fecha), input de texto con envío (Enter/botón), estado de **carga** durante la llamada, error 503 → aviso en español con botón **Reintentar** que reenvía la última petición **sin perder la conversación**, botón **Limpiar conversación** (con confirmación); la conversación vive **solo en memoria** (signals de Angular): cerrar o recargar la pierde (sin persistencia, D16); `conversacion.service.ts` que llama a `POST /assistant/chat` (array `{author, text}` → `{reply}`); ruta lazy `/asistente` en `app.routes.ts` dentro del shell autenticado (cualquier rol, sin guard de rol); ítem **Asistente** en la navegación principal, visible para todo usuario con sesión; responsive y accesible (teclado/aria, RNF-6); `ng build` verde

## Criterio de salida

* `POST /assistant/chat` con sesión activa devuelve `{reply}` en lenguaje natural (español),
  enraizado en la conversación y en el contexto de empresa vigente (caso 33: sin contexto, sin
  inventar datos).
* El endpoint **no persiste nada**: no crea conversación de captura, idea ni borrador (D16, RF-30).
* Con la IA caída: 503 con mensaje en español; la conversación no se pierde y se reintenta
  (caso 32, RNF-1).
* Los chips de captura siguen ofreciéndose sin contexto de empresa: opciones genéricas y
  razonables coherentes con lo ya capturado; el array vacío solo como degradación de último
  recurso (caso 24, D7).
* La vista `/asistente` es accesible a todo usuario con sesión; al cerrarla o recargarla la
  conversación se pierde.

## Qué no se rompe

* `POST /assistant/turn-options` (RF-5) y el flujo de captura (RF-2/RF-6) no cambian: solo el
  comportamiento del prompt de opciones sin contexto (ya aplicado) y el nuevo endpoint.
* El `@asistant` del debate (RF-25), la evaluación (RF-26) y la inyección de contexto en el resto
  de operaciones (RF-22) se conservan.
* Sin nuevas dependencias, sin nuevos estados de idea ni nuevas tablas (solo stdlib, §6.1).
