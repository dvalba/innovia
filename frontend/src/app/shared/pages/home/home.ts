import { Component, computed, inject } from '@angular/core';
import { RouterLink } from '@angular/router';

import {
  ROLE_ADMIN,
  ROLE_PROPOSER,
  ROLE_VALIDATOR,
} from '../../types/models';
import { SessionService } from '../../services/session.service';

/**
 * Home page (T-004, shell) — role-aware quick actions.
 *
 * Greets the signed-in user and surfaces the sections their roles allow
 * (RNF-7): proposers get capture + my-ideas, validators get the review
 * queue, admins get the admin area; the public catalog is visible to all.
 * UI in Spanish (RNF-4).
 */
@Component({
  selector: 'app-home',
  imports: [RouterLink],
  templateUrl: './home.html',
})
export class Home {
  private readonly session = inject(SessionService);

  /** Display name: `name` when present, falling back to the username. */
  protected readonly nombre = computed(
    () =>
      this.session.usuario()?.name || this.session.usuario()?.username || '',
  );

  protected readonly isProposer = computed(() =>
    this.session.tieneRol(ROLE_PROPOSER),
  );
  protected readonly isValidator = computed(() =>
    this.session.tieneRol(ROLE_VALIDATOR),
  );
  protected readonly isAdmin = computed(() => this.session.tieneRol(ROLE_ADMIN));
}
