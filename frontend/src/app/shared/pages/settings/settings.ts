import { Component, inject } from '@angular/core';
import { SessionService } from '../../services/session.service';
import { roleLabel } from '../../utils/roles';
import { ThemePreference, ThemeService } from '../../services/theme.service';

/**
 * Settings page (theme + account summary).
 *
 * Lets the signed-in user pick the appearance (`light` / `dark` / `system`,
 * persisted by `ThemeService`) and shows a read-only summary of the account.
 * UI in Spanish (RNF-4).
 */
@Component({
  selector: 'app-settings',
  template: `
    <div
      class="mx-auto w-full max-w-2xl space-y-6"
    >
      <div>
        <h1 class="text-xl font-semibold text-slate-900 dark:text-slate-100">
          Ajustes
        </h1>
        <p class="mt-1 text-sm text-slate-500 dark:text-slate-400">
          Personaliza la apariencia y consulta los datos de tu cuenta.
        </p>
      </div>

      <section
        class="rounded-xl border border-slate-200 bg-white p-5 dark:border-slate-700 dark:bg-slate-900"
      >
        <h2
          class="text-sm font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400"
        >
          Apariencia
        </h2>
        <p class="mt-1 text-sm text-slate-500 dark:text-slate-400">
          El tema se guarda en este navegador.
        </p>
        <div class="mt-4 grid gap-3 sm:grid-cols-3">
          @for (opt of opciones; track opt.value) {
            <button
              type="button"
              (click)="elegirTema(opt.value)"
              [class]="
                'rounded-lg border p-3 text-left transition focus:outline-none focus:ring-2 focus:ring-indigo-300 ' +
                tema() === opt.value
                  ? 'border-indigo-500 bg-indigo-50 dark:border-indigo-400 dark:bg-indigo-950'
                  : 'border-slate-200 hover:bg-slate-50 dark:border-slate-700 dark:hover:bg-slate-800'
              "
            >
              <span class="flex h-8 w-8 items-center justify-center rounded-md bg-slate-100 text-slate-500 dark:bg-slate-800 dark:text-slate-300">
                @switch (opt.value) {
                  @case ('light') {
                    <svg viewBox="0 0 24 24" fill="none" class="h-5 w-5" stroke="currentColor" stroke-width="1.7">
                      <path
                        stroke-linecap="round"
                        stroke-linejoin="round"
                        d="M12 3v2.25m6.364.386-1.591 1.591M21 12h-2.25m-.386 6.364-1.591-1.591M12 18.75V21m-4.773-4.227-1.591 1.591M5.25 12H3m4.227-4.773L5.636 5.636M15.75 12a3.75 3.75 0 1 1-7.5 0 3.75 3.75 0 0 1 7.5 0Z"
                      />
                    </svg>
                  }
                  @case ('dark') {
                    <svg viewBox="0 0 24 24" fill="none" class="h-5 w-5" stroke="currentColor" stroke-width="1.7">
                      <path
                        stroke-linecap="round"
                        stroke-linejoin="round"
                        d="M21.752 15.002A9.72 9.72 0 0 1 18 15.75c-5.385 0-9.75-4.365-9.75-9.75 0-1.33.266-2.597.748-3.752A9.753 9.753 0 0 0 3 11.25C3 16.635 7.365 21 12.75 21a9.753 9.753 0 0 0 9.002-5.998Z"
                      />
                    </svg>
                  }
                  @case ('system') {
                    <svg viewBox="0 0 24 24" fill="none" class="h-5 w-5" stroke="currentColor" stroke-width="1.7">
                      <path
                        stroke-linecap="round"
                        stroke-linejoin="round"
                        d="M9 17.25v1.007a3 3 0 0 1-.879 2.122L7.5 21h9l-.621-.621A3 3 0 0 1 15 18.257V17.25m6-12V15a2.25 2.25 0 0 1-2.25 2.25H5.25A2.25 2.25 0 0 1 3 15V5.25m18 0A2.25 2.25 0 0 0 18.75 3H5.25A2.25 2.25 0 0 0 3 5.25m18 0V12a2.25 2.25 0 0 1-2.25 2.25H5.25A2.25 2.25 0 0 1 3 12V5.25"
                      />
                    </svg>
                  }
                }
              </span>
              <span
                class="mt-2 block text-sm font-medium"
                [class]="
                  tema() === opt.value
                    ? 'text-indigo-700 dark:text-indigo-300'
                    : 'text-slate-700 dark:text-slate-200'
                "
                >{{ opt.label }}</span
              >
              <span
                class="mt-0.5 block text-xs"
                [class]="
                  tema() === opt.value
                    ? 'text-indigo-600/70 dark:text-indigo-300/70'
                    : 'text-slate-400 dark:text-slate-500'
                "
                >{{ opt.hint }}</span
              >
            </button>
          }
        </div>
      </section>

      <section
        class="rounded-xl border border-slate-200 bg-white p-5 dark:border-slate-700 dark:bg-slate-900"
      >
        <h2
          class="text-sm font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400"
        >
          Cuenta
        </h2>
        @if (session.usuario(); as user) {
          <dl class="mt-4 divide-y divide-slate-100 text-sm dark:divide-slate-800">
            <div class="flex gap-4 py-2">
              <dt
                class="w-32 shrink-0 text-slate-500 dark:text-slate-400"
                >Nombre</dt
              >
              <dd class="text-slate-800 dark:text-slate-200">{{ user.name }}</dd>
            </div>
            <div class="flex gap-4 py-2">
              <dt
                class="w-32 shrink-0 text-slate-500 dark:text-slate-400"
                >Usuario</dt
              >
              <dd class="text-slate-800 dark:text-slate-200">{{
                user.username
              }}</dd>
            </div>
            <div class="flex gap-4 py-2">
              <dt
                class="w-32 shrink-0 text-slate-500 dark:text-slate-400"
                >Área</dt
              >
              <dd class="text-slate-800 dark:text-slate-200">{{ user.area }}</dd>
            </div>
            <div class="flex gap-4 py-2">
              <dt
                class="w-32 shrink-0 text-slate-500 dark:text-slate-400"
                >Contacto</dt
              >
              <dd class="text-slate-800 dark:text-slate-200">{{
                user.contact
              }}</dd>
            </div>
            <div class="flex gap-4 py-2">
              <dt
                class="w-32 shrink-0 text-slate-500 dark:text-slate-400"
                >Roles</dt
              >
              <dd>
                <div class="flex flex-wrap gap-1">
                  @for (role of user.roles; track role) {
                    <span
                      class="rounded-full bg-slate-100 px-2 py-0.5 text-xs font-medium text-slate-600 dark:bg-slate-800 dark:text-slate-300"
                      >{{ roleLabel(role) }}</span
                    >
                  }
                </div>
              </dd>
            </div>
          </dl>
        }
      </section>
    </div>
  `,
})
export class Settings {
  protected readonly session = inject(SessionService);
  protected readonly themeService = inject(ThemeService);
  protected readonly tema = this.themeService.theme;
  protected readonly roleLabel = roleLabel;

  protected readonly opciones: Array<{
    value: ThemePreference;
    label: string;
    hint: string;
  }> = [
    { value: 'light', label: 'Claro', hint: 'Siempre tema claro' },
    { value: 'dark', label: 'Oscuro', hint: 'Siempre tema oscuro' },
    { value: 'system', label: 'Sistema', hint: 'Sigue el sistema operativo' },
  ];

  protected elegirTema(pref: ThemePreference): void {
    this.themeService.setTheme(pref);
  }
}
