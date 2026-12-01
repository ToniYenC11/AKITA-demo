import { useRef, useState } from 'react';
import { AkitaError, AskDone, askStream } from './akita';

export type TurnStatus = 'waiting' | 'streaming' | 'done' | 'error';

export interface ChatTurn {
  id: string;
  question: string;
  status: TurnStatus;
  text: string;
  startedAt: number;
  done?: AskDone;
  error?: { code: string; message: string };
}

export interface Chat {
  turns: ChatTurn[];
  busy: boolean;
  ask(question: string): void;
  retry(turnId: string): void;
  reset(): void;
}

export const MAX_QUESTION = 1000;

// Chat turns, one running answer, abort on reset.
export function useChat(): Chat {
  const [turns, setTurns] = useState<ChatTurn[]>([]);
  const [busy, setBusy] = useState(false);
  const running = useRef<AbortController | null>(null);
  const seq = useRef(0);

  const patch = (id: string, f: (t: ChatTurn) => Partial<ChatTurn>) =>
    setTurns((ts) => ts.map((t) => (t.id === id ? { ...t, ...f(t) } : t)));

  const run = async (id: string, question: string) => {
    const ctrl = new AbortController();
    running.current = ctrl;
    setBusy(true);
    try {
      const done = await askStream(
        question,
        (text) => {
          if (!ctrl.signal.aborted) patch(id, (t) => ({ status: 'streaming', text: t.text + text }));
        },
        ctrl.signal,
      );
      if (!ctrl.signal.aborted) patch(id, () => ({ status: 'done', text: done.answer, done }));
    } catch (e) {
      if (ctrl.signal.aborted) return;
      const error =
        e instanceof AkitaError ? { code: e.code, message: e.message } : { code: 'UNKNOWN', message: String(e) };
      patch(id, () => ({ status: 'error', text: '', error }));
    } finally {
      if (running.current === ctrl) {
        running.current = null;
        setBusy(false);
      }
    }
  };

  const ask = (question: string) => {
    const q = question.trim();
    if (running.current || !q || q.length > MAX_QUESTION) return;
    const id = String(++seq.current);
    setTurns((ts) => [...ts, { id, question: q, status: 'waiting', text: '', startedAt: Date.now() }]);
    void run(id, q);
  };

  const retry = (turnId: string) => {
    const turn = turns.find((t) => t.id === turnId);
    if (running.current || !turn) return;
    patch(turnId, () => ({ status: 'waiting', text: '', startedAt: Date.now(), done: undefined, error: undefined }));
    void run(turnId, turn.question);
  };

  const reset = () => {
    running.current?.abort();
    running.current = null;
    setBusy(false);
    setTurns([]);
  };

  return { turns, busy, ask, retry, reset };
}
