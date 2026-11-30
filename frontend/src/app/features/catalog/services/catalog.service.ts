import { HttpClient, HttpResourceRef, httpResource } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { firstValueFrom } from 'rxjs';
import { InvalidationService } from '../../../shared/services/invalidation.service';
import {
  CatalogoZonas,
  CriterioEvaluacion,
  Debate,
  Idea,
  IdeaDetallePublica,
  MensajeDebate,
} from '../../../shared/types/models';

/**
   * Public catalog API client (T-052, T-077, T-085, RF-20/RF-23/RF-24/RF-25/RF-26).
   *
   * Reads go through `httpResource` (guideline §5): the public catalog by the
   * four zones (RF-20), the per-idea public detail and the per-idea debate. The
   * mutations (`POST .../debate`,
 * `PUT .../debate/deadline`, the two evaluation decisions) are encapsulated
 * with `HttpClient` (guideline §5: mutations never use `httpResource`). The
 * evaluation endpoints live on `/validation` but they belong to this
 * self-contained public detail — kept here so the catalog feature imports no
 * other feature (RNF-2). Errors are rethrown so the screens surface the
 * backend message (RNF-3).
 *
 * Every read tracks its scope's version in the shared {@link InvalidationService}
 * and every mutation invalidates the affected scopes after success, so the
 * catalog, the per-idea detail/debate and the other open tabs stay fresh
 * without a page reload.
 */
/** `POST /catalog/{id}/debate` payload (RF-25): the posted message, the
 * assistant's reply (when a valid `@asistant` invocation) and the debate. */
export interface ResultadoDebate {
  message: MensajeDebate;
  assistantReply: MensajeDebate | null;
  debate: Debate;
}

@Injectable({ providedIn: 'root' })
export class CatalogService {
  private readonly http = inject(HttpClient);
  private readonly invalidacion = inject(InvalidationService);

  /**
   * GET /catalog/public — the four zones (RF-20) as a name -> compact-items map.
   * Read without `?zone=` so one request feeds every tab; the per-zone form
   * (`?zone=…`) is still served by the backend (T-083) for direct use. The
   * version read makes it re-fire whenever the `catalogo` scope is invalidated.
   */
  readonly catalogoZonas = httpResource<CatalogoZonas>(() => {
    this.invalidacion.version(InvalidationService.SCOPE.catalogo);
    return '/catalog/public';
  });

  /**
   * Builds a reactive `GET /catalog/{id}` resource for a given idea (RF-23:
   * 6 fields + evaluations). Used by the detail page, which reads its `:id`
   * once from the route; 404 for unknown/unpublished ids. Re-fires when the
   * idea's `detalle` scope is invalidated.
   */
  detallePublico(ideaId: string): HttpResourceRef<IdeaDetallePublica | undefined> {
    return httpResource<IdeaDetallePublica>(() => {
      this.invalidacion.version(InvalidationService.SCOPE.detalle(ideaId));
      return `/catalog/${ideaId}`;
    });
  }

  /**
   * Builds a reactive `GET /catalog/{id}/debate` resource (RF-24). Used by the
   * detail page; the first read at/after the deadline closes the debate,
   * generates the summary and retries a pending `@asistant` request. Re-fires
   * when the idea's `debate` scope is invalidated.
   */
  debateDe(ideaId: string): HttpResourceRef<Debate | undefined> {
    return httpResource<Debate>(() => {
      this.invalidacion.version(InvalidationService.SCOPE.debate(ideaId));
      return `/catalog/${ideaId}/debate`;
    });
  }

  /**
   * POST /catalog/{id}/debate — posts a message in the open debate (201). A
   * valid `@asistant` invocation may bring the assistant's reply; a closed
   * debate is a 409, a dangling link a 400 (cases 18-20).
   */
  publicarMensaje(
    ideaId: string,
    text: string,
    linkedMessageId: string | null,
  ): Promise<ResultadoDebate> {
    return firstValueFrom(
      this.http.post<ResultadoDebate>(`/catalog/${ideaId}/debate`, { text, linkedMessageId }),
    ).then((resultado) => {
      this.invalidacion.invalidar(InvalidationService.SCOPE.debate(ideaId));
      return resultado;
    });
  }

  /**
   * POST /validation/{id}/evaluation/accept — the AI evaluation becomes the
   * final judgment (`status=ACEPTADA`, case 23); 409 when there is no AI
   * evaluation yet (case 22). Returns the updated idea payload.
   */
  aceptarEvaluacion(ideaId: string): Promise<Idea> {
    return firstValueFrom(this.http.post<Idea>(`/validation/${ideaId}/evaluation/accept`, {})).then(
      (idea) => {
        this.invalidacion.invalidar(
          InvalidationService.SCOPE.detalle(ideaId),
          InvalidationService.SCOPE.miDetalle(ideaId),
          InvalidationService.SCOPE.cola,
        );
        return idea;
      },
    );
  }

  /**
   * POST /validation/{id}/evaluation — replaces the final judgment with the
   * specialist's own (status=SUSTITUIDA, case 23); 422 when the criteria are
   * not exactly the 5 fixed ones. Returns the updated idea payload.
   */
  sustituirEvaluacion(ideaId: string, criteria: CriterioEvaluacion[]): Promise<Idea> {
    return firstValueFrom(this.http.post<Idea>(`/validation/${ideaId}/evaluation`, { criteria })).then(
      (idea) => {
        this.invalidacion.invalidar(
          InvalidationService.SCOPE.detalle(ideaId),
          InvalidationService.SCOPE.miDetalle(ideaId),
          InvalidationService.SCOPE.cola,
        );
        return idea;
      },
    );
  }

  /**
   * POST /catalog/{id}/debate/admin/close — the administrator closes the
   * debate now (the closure pipeline runs: summary + AI evaluation); 409 when
   * it is already closed, 403 for the other roles. Returns the debate payload.
   */
  cerrarDebate(ideaId: string): Promise<Debate> {
    return firstValueFrom(this.http.post<Debate>(`/catalog/${ideaId}/debate/admin/close`, {})).then(
      (debate) => {
        this.invalidacion.invalidar(
          InvalidationService.SCOPE.debate(ideaId),
          InvalidationService.SCOPE.detalle(ideaId),
          InvalidationService.SCOPE.miDetalle(ideaId),
          InvalidationService.SCOPE.cola,
        );
        return debate;
      },
    );
  }

  /**
   * PUT /catalog/{id}/debate/admin/deadline — the administrator schedules a
   * specific closing day for the debate (date-only `YYYY-MM-DD` or ISO; the
   * backend normalizes a date-only to the end of that day); 409 on a closed
   * debate, 422 on a malformed date. Returns the debate payload.
   */
  programarCierre(ideaId: string, deadline: string): Promise<Debate> {
    return firstValueFrom(
      this.http.put<Debate>(`/catalog/${ideaId}/debate/admin/deadline`, { deadline }),
    ).then((debate) => {
      this.invalidacion.invalidar(InvalidationService.SCOPE.debate(ideaId));
      return debate;
    });
  }

  /**
   * POST /catalog/{id}/debate/admin/reopen — the administrator reopens a
   * closed debate (the deadline is kept when still ahead, re-fixed from now
   * with the global days otherwise); 409 when the debate is still open.
   * Returns the debate payload.
   */
  reabrirDebate(ideaId: string): Promise<Debate> {
    return firstValueFrom(this.http.post<Debate>(`/catalog/${ideaId}/debate/admin/reopen`, {})).then(
      (debate) => {
        this.invalidacion.invalidar(InvalidationService.SCOPE.debate(ideaId));
        return debate;
      },
    );
  }
}
