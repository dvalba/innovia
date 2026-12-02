import { HttpClient } from '@angular/common/http';
import { Injectable, inject, signal } from '@angular/core';
import { firstValueFrom } from 'rxjs';

/** One message of the free conversation sent to the backend (RF-30, v2.6). */
export interface MensajeLibre {
  author: 'usuario' | 'asistente';
  text: string;
}

/** `POST /assistant/chat` (RF-30, v2.6) outcome. */
export interface RespuestaChat {
  reply: string;
}

/**
 * Free-conversation API client (T-092, RF-30, v2.6, D24).
 *
 * The single `HttpClient` wrapper for `POST /assistant/chat` (Angular
 * guidelines §5). The conversation is client-side only (nothing is persisted,
 * D24): the screen owns the transcript and sends the whole history with each
 * call; the service just runs the round-trip with the visible loading flag
 * (RNF-3) and lets the 503 (RNF-1, case 32) propagate so the screen can
 * offer the retry.
 */
@Injectable({ providedIn: 'root' })
export class ConversacionService {
  private readonly http = inject(HttpClient);

  /** Visible loading flag while the IA call is in flight (RNF-3). */
  readonly cargando = signal(false);

  /**
   * `POST /assistant/chat` — send the conversation so far and get the
   * assistant's natural-language reply. A 503 (assistant down, RNF-1) is
   * rethrown as-is so the screen can show the backend message and retry.
   */
  enviar(messages: MensajeLibre[]): Promise<RespuestaChat> {
    this.cargando.set(true);
    return firstValueFrom(
      this.http.post<RespuestaChat>('/assistant/chat', { messages }),
    ).finally(() => this.cargando.set(false));
  }
}
