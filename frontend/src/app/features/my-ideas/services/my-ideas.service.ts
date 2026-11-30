import { HttpClient, HttpResourceRef, httpResource } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { firstValueFrom } from 'rxjs';
import { InvalidationService } from '../../../shared/services/invalidation.service';
import {
  Decision,
  Idea,
  IdeaDetalle,
  IdeaFields,
  IdeaResumen,
  IdeaState,
  IdeaVersion,
  SolicitudMejora,
} from '../../../shared/types/models';

/** `POST /ideas/{id}/improve` outcome (RF-8): with the IA a pending version;
 * without it the case-10 notice (plan §4.5). */
export type MejoraResultado =
  | { version: IdeaVersion; idea: Idea }
  | { notice: string; improvementRequest: SolicitudMejora };

/** `POST /ideas/{id}/request-reevaluation` outcome (RF-29): the re-entry. */
export interface ReevaluacionResultado {
  state: IdeaState;
  decision: Decision | null;
  note: string;
}

/**
 * "Mis ideas" API client (T-046..T-050, RF-19/RF-9/RF-8/RF-10/RF-16).
 *
 * Reads go through `httpResource` (guideline §5): the list and the per-idea
 * detail. The `/ideas/{id}` mutations (PUT edit, POST improve, POST decide,
 * POST request-publication) are encapsulated with `HttpClient`. This client only
 * consumes the `ideas` (G06) contracts — it never changes them. Errors are
 * rethrown so the screens surface the backend message.
 *
 * The list and detail reads track their scope versions and every mutation
 * invalidates the affected scopes after success, so "Mis ideas", the review
 * queue and the other open tabs stay fresh without a page reload.
 */
@Injectable({ providedIn: 'root' })
export class MyIdeasService {
  private readonly http = inject(HttpClient);
  private readonly invalidacion = inject(InvalidationService);

  /**
   * GET /ideas/me — the proponent's own ideas, newest first (RF-19). Refires
   * whenever the `miLista` scope is invalidated.
   */
  readonly miLista = httpResource<IdeaResumen[]>(() => {
    this.invalidacion.version(InvalidationService.SCOPE.miLista);
    return '/ideas/me';
  });

  /**
   * Builds a reactive `GET /ideas/{id}` resource for a given idea. Used by the
   * detail page, which reads its `:id` once from the route. Refires when the
   * idea's `miDetalle` scope is invalidated.
   */
  ideaDetalle(ideaId: string): HttpResourceRef<IdeaDetalle | undefined> {
    return httpResource<IdeaDetalle>(() => {
      this.invalidacion.version(InvalidationService.SCOPE.miDetalle(ideaId));
      return `/ideas/${ideaId}`;
    });
  }

  /** PUT /ideas/{id} — manual edit of the 6 fields (RF-9); 409 while generating. */
  actualizar(ideaId: string, campos: IdeaFields): Promise<Idea> {
    return firstValueFrom(this.http.put<Idea>(`/ideas/${ideaId}`, campos)).then((idea) => {
      this.invalidacion.invalidar(
        InvalidationService.SCOPE.miDetalle(ideaId),
        InvalidationService.SCOPE.miLista,
      );
      return idea;
    });
  }

  /** POST /ideas/{id}/improve — request an AI improvement (RF-8, case 10). */
  solicitarMejora(ideaId: string, instruction: string): Promise<MejoraResultado> {
    return firstValueFrom(
      this.http.post<MejoraResultado>(`/ideas/${ideaId}/improve`, { instruction }),
    ).then((resultado) => {
      this.invalidacion.invalidar(
        InvalidationService.SCOPE.miDetalle(ideaId),
        InvalidationService.SCOPE.miLista,
      );
      return resultado;
    });
  }

  /** POST /ideas/{id}/versions/{vid}/decide — accept/discard a pending version (RF-8/RF-13). */
  decidirVersion(ideaId: string, versionId: string, decision: 'accept' | 'discard'): Promise<Idea> {
    return firstValueFrom(
      this.http.post<Idea>(`/ideas/${ideaId}/versions/${versionId}/decide`, { decision }),
    ).then((idea) => {
      this.invalidacion.invalidar(
        InvalidationService.SCOPE.miDetalle(ideaId),
        InvalidationService.SCOPE.miLista,
      );
      return idea;
    });
  }

  /** POST /ideas/{id}/request-publication — move to SOLICITANDO_PUBLICACION (RF-10). */
  solicitarPublicacion(ideaId: string): Promise<Idea> {
    return firstValueFrom(this.http.post<Idea>(`/ideas/${ideaId}/request-publication`, {})).then(
      (idea) => {
        this.invalidacion.invalidar(
          InvalidationService.SCOPE.cola,
          InvalidationService.SCOPE.miLista,
          InvalidationService.SCOPE.miDetalle(ideaId),
        );
        return idea;
      },
    );
  }

  /** POST /ideas/{id}/request-reevaluation — send an ARCHIVADA idea back to calibration (RF-29). */
  solicitarReevaluacion(ideaId: string): Promise<ReevaluacionResultado> {
    return firstValueFrom(
      this.http.post<ReevaluacionResultado>(`/ideas/${ideaId}/request-reevaluation`, {}),
    ).then((resultado) => {
      this.invalidacion.invalidar(
        InvalidationService.SCOPE.catalogo,
        InvalidationService.SCOPE.cola,
        InvalidationService.SCOPE.miLista,
        InvalidationService.SCOPE.miDetalle(ideaId),
        InvalidationService.SCOPE.detalle(ideaId),
      );
      return resultado;
    });
  }
}
