import { HttpInterceptorFn } from '@angular/common/http';
import { catchError, throwError } from 'rxjs';

/** The unified error contract (plan §3.6): the response body. */
export interface InnovErrorBody {
  error: {
    code: string;
    message: string;
    details: Record<string, unknown>;
  };
  /** Some endpoints add top-level keys (e.g. the 503 manual `fallback`). */
  [key: string]: unknown;
}

/** Extracts a human message (Spanish) from a backend error response. */
export function errorMessage(error: unknown): string {
  const e = error as { status?: number; error?: { message?: string } } | undefined;
  const message = e?.error?.message;
  if (typeof message === 'string' && message) return message;
  // No unified body and a 5xx (or no status at all): the backend is down or
  // unreachable — the vite proxy answers 500/502/504 when it cannot reach it.
  if (!e?.status || e.status >= 500) {
    return 'No se pudo conectar con el servidor.';
  }
  return 'Ocurrió un error inesperado.';
}

/**
 * Error interceptor (T-005, plan §3.6).
 *
 * Normalizes any error response so that `error.error` is the inner payload
 * `{ code, message, details }` — the shape `errorMessage()` and the screens
 * read — and promotes the body's extra top-level keys (the 503 `fallback`)
 * to the error root. Unknown bodies (e.g. a 422 validation from FastAPI)
 * fall back to `SIN_CODIGO` + the generic message.
 */
export const errorInterceptor: HttpInterceptorFn = (req, next) => {
  return next(req).pipe(
    catchError((error) => {
      const body = (error?.error ?? undefined) as Partial<InnovErrorBody> | string | undefined;
      const isObjectBody = typeof body === 'object' && body !== null && !Array.isArray(body);
      const inner = isObjectBody ? body.error : undefined;
      const extras = isObjectBody ? (body as Record<string, unknown>) : {};
      const normalized = {
        ...extras,
        ...error,
        error: {
          code: inner?.code ?? 'SIN_CODIGO',
          message: inner?.message ?? errorMessage(error),
          details: inner?.details ?? {},
        },
      };
      return throwError(() => normalized as typeof error);
    })
  );
};
