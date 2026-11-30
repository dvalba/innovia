import { Injectable, WritableSignal, signal } from '@angular/core';

/**
 * Shared invalidation bus for cross-view / cross-tab reactivity.
 *
 * Each `httpResource` read is cached per application instance, so a mutation
 * made in one view (or in another open tab) leaves the resources of the other
 * views stale until they are manually reloaded. This service closes that gap
 * with a per-scope version counter built only on native Angular/browser APIs:
 *
 * - Read services call `version(scope)` inside their `httpResource` request
 *   callback. That callback runs in a reactive context (the resource's source
 *   is a `linkedSignal`), so the read is tracked and the resource re-fires —
 *   issuing a fresh HTTP request — whenever the scope's version changes.
 * - Mutation services call `invalidar(...scopes)` after a successful write.
 *   That bumps the local version and broadcasts each scope over a
 *   `BroadcastChannel`, so every other open tab re-fetches as well.
 *
 * Scopes are stable, coarse-grained keys (see `SCOPE`) — never user data — so
 * the map stays bounded and the channel payload is a plain string.
 */
@Injectable({ providedIn: 'root' })
export class InvalidationService {
  /** Stable invalidation scopes (one per logical cache). */
  static readonly SCOPE = {
    /** Public catalog (`GET /catalog/public`). */
    catalogo: 'catalogo',
    /** Public detail of one idea (`GET /catalog/{id}`). */
    detalle: (ideaId: string) => `detalle:${ideaId}`,
    /** Debate of one idea (`GET /catalog/{id}/debate`). */
    debate: (ideaId: string) => `debate:${ideaId}`,
    /** Validation queue (`GET /validation/queue`). */
    cola: 'cola',
    /** "Mis ideas" list (`GET /ideas/me`). */
    miLista: 'miLista',
    /** "Mis ideas" detail of one idea (`GET /ideas/{id}`). */
    miDetalle: (ideaId: string) => `miDetalle:${ideaId}`,
    /** Notification center (`GET /notifications`). */
    notificaciones: 'notificaciones',
    /** Admin calibration thresholds (`GET /admin/calibration-thresholds`). */
    umbrales: 'umbrales',
    /** Admin users (`GET /users`). */
    usuarios: 'usuarios',
    /** Admin debate days (`GET /admin/debate-days`). */
    debateDias: 'debateDias',
    /** Admin company-context document (`GET /admin/contexto`). */
    contexto: 'contexto',
  } as const;

  /** One lazily-created version signal per scope (scope -> counter). */
  private readonly versiones = new Map<string, WritableSignal<number>>();

  /** Cross-tab channel; `null` when the platform lacks `BroadcastChannel`. */
  private readonly canal: BroadcastChannel | null =
    typeof BroadcastChannel !== 'undefined'
      ? new BroadcastChannel('innov-ia:invalidacion')
      : null;

  constructor() {
    this.canal?.addEventListener('message', (evento) => {
      const scope = evento.data as string | null;
      if (typeof scope === 'string') {
        this.señal(scope).update((v) => v + 1);
      }
    });
  }

  /**
   * Current version of a scope. Must be read inside the `httpResource` request
   * callback so the resource tracks it and re-fires on change.
   */
  version(scope: string): number {
    return this.señal(scope)();
  }

  /** Bumps one or more scopes locally and in every other open tab. */
  invalidar(...scopes: string[]): void {
    for (const scope of scopes) {
      this.señal(scope).update((v) => v + 1);
      this.canal?.postMessage(scope);
    }
  }

  /** The (lazily created) version signal of a scope. */
  private señal(scope: string): WritableSignal<number> {
    let version = this.versiones.get(scope);
    if (!version) {
      version = signal(0);
      this.versiones.set(scope, version);
    }
    return version;
  }
}
