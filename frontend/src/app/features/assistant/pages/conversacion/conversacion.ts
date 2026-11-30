import {
  Component,
  afterNextRender,
  inject,
  signal,
  viewChild,
} from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ConfirmDialog } from '../../../../shared/components/confirm-dialog/confirm-dialog';
import { errorMessage } from '../../../../shared/interceptors/error.interceptor';
import {
  ConversacionService,
  MensajeLibre,
} from '../../services/conversacion.service';

let secuencia = 0;

/** One row of the client-side free-conversation transcript (T-092, RF-30). */
export interface MensajeUI {
  id: string;
  autor: 'usuario' | 'asistente';
  text: string;
  /** Local time of the message (HH:MM, es-ES). */
  fecha: string;
}

/**
 * Free conversation with the assistant (T-092, RF-30, v2.6, D16).
 *
 * A chat outside the capture flow, reachable from any active session: user and
 * assistant bubbles, a free-text input and the visible loading per IA call
 * (RNF-3). The transcript lives in memory only — nothing is persisted (D16) —
 * so it is lost when the page is closed or reloaded, and "Limpiar
 * conversación" simply empties it. When the assistant is down (503, RNF-1,
 * case 32) the backend message is shown together with the "Reintentar" action,
 * which resends the same conversation.
 */
@Component({
  selector: 'app-conversacion',
  imports: [FormsModule, ConfirmDialog],
  templateUrl: './conversacion.html',
  styleUrl: './conversacion.css',
})
export class Conversacion {
  private readonly chat = inject(ConversacionService);
  private readonly scrollEl = viewChild<HTMLElement>('scroll');

  /** Client-side transcript (in memory only; D16). */
  protected readonly transcript = signal<MensajeUI[]>([]);

  protected readonly cargando = this.chat.cargando;
  protected readonly texto = signal('');
  /** The last failed send's error (503, RNF-1), empty on success. */
  protected readonly errorEnvio = signal('');
  /** Whether the "Limpiar conversación" confirm dialog is open (RNF-6). */
  protected readonly limpiando = signal(false);

  constructor() {
    // Start at the bottom of the transcript.
    afterNextRender(() => this.despues());
  }

  /** Sends the free-text input as the next user message. */
  protected async enviarMensaje(): Promise<void> {
    const mensaje = this.texto().trim();
    if (!mensaje || this.cargando()) return;
    this.texto.set('');
    this.errorEnvio.set('');
    this.empujar('usuario', mensaje);
    await this.llamar();
  }

  /** Resends the whole conversation (the retry after a 503, case 32). */
  protected async reintentar(): Promise<void> {
    if (this.cargando() || this.transcript().length === 0) return;
    this.errorEnvio.set('');
    await this.llamar();
  }

  protected abrirLimpiar(): void {
    if (this.cargando()) return;
    this.limpiando.set(true);
  }

  /** Confirms the clearing of the in-memory conversation (D16). */
  protected confirmarLimpiar(): void {
    this.limpiando.set(false);
    this.transcript.set([]);
    this.texto.set('');
    this.errorEnvio.set('');
    this.despues();
  }

  /** The transcript in the wire shape (`POST /assistant/chat` payload). */
  private mensajes(): MensajeLibre[] {
    return this.transcript().map((m) => ({ author: m.autor, text: m.text }));
  }

  /** Runs the round-trip: appends the assistant reply or surfaces the error. */
  private async llamar(): Promise<void> {
    try {
      const r = await this.chat.enviar(this.mensajes());
      this.empujar('asistente', r.reply);
    } catch (err) {
      this.errorEnvio.set(errorMessage(err));
    }
    this.despues();
  }

  private empujar(autor: MensajeUI['autor'], text: string): void {
    secuencia += 1;
    const msg: MensajeUI = {
      id: `m-${secuencia}`,
      autor,
      text,
      fecha: new Date().toLocaleTimeString('es-ES', {
        hour: '2-digit',
        minute: '2-digit',
      }),
    };
    this.transcript.update((prev) => [...prev, msg]);
    // Scroll as soon as the message is appended so the newest entry is in
    // view without waiting for the round-trip.
    this.ajustarScroll(true);
  }

  private despues(): void {
    this.ajustarScroll(false);
  }

  private ajustarScroll(inmediato: boolean): void {
    const desplazar = (): void => {
      const el = this.scrollEl();
      if (el) el.scrollTop = el.scrollHeight;
    };
    if (inmediato) {
      // Two frames: the first after the current turn, the second once Angular
      // has committed the new bubble to the DOM.
      requestAnimationFrame(() => requestAnimationFrame(desplazar));
    } else {
      setTimeout(desplazar);
    }
  }
}
