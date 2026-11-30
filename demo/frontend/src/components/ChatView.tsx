import React, { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { AlertCircle, Bot, ChevronDown, ChevronUp, ExternalLink, MessageSquare, RefreshCw, SendHorizontal } from 'lucide-react';
import { pdfUrl, Source } from '../lib/akita';
import { splitCitations } from '../lib/citations';
import { Chat, ChatTurn, MAX_QUESTION } from '../lib/useChat';

const ERROR_TITLES: Record<string, string> = {
  LLM_UNAVAILABLE: 'The language model is offline.',
  LLM_TIMEOUT: 'The model took longer than 180 seconds.',
  EMPTY_LIBRARY: 'The library is empty.',
  NETWORK: 'Cannot reach the AKITA server.',
};
const NEAR_BOTTOM_PX = 120;

// Ask the library: message list plus composer.
export function ChatView(props: Chat): React.JSX.Element {
  const { turns, busy, ask, retry } = props;
  const [draft, setDraft] = useState('');
  const listRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const nearBottom = useRef(true);
  const turnCount = useRef(0);

  const tooLong = draft.length > MAX_QUESTION;
  const canSend = !busy && draft.trim().length > 0 && !tooLong;

  useLayoutEffect(() => {
    const list = listRef.current;
    if (!list) return;
    if (turns.length > turnCount.current || nearBottom.current) list.scrollTop = list.scrollHeight;
    turnCount.current = turns.length;
  }, [turns]);

  useLayoutEffect(() => {
    const el = inputRef.current;
    if (!el) return;
    el.style.height = 'auto';
    el.style.height = `${el.scrollHeight}px`;
  }, [draft]);

  const wasBusy = useRef(busy);
  useEffect(() => {
    if (wasBusy.current && !busy) inputRef.current?.focus();
    wasBusy.current = busy;
  }, [busy]);

  const submit = () => {
    if (!canSend) return;
    ask(draft);
    setDraft('');
  };

  return (
    <div className="flex flex-col h-full min-h-0 scheme-dark">
      <div className="shrink-0 border-b border-slate-800 bg-slate-950 px-4 sm:px-6 lg:px-8 py-5">
        <div className="max-w-3xl mx-auto">
          <h2 className="text-2xl font-black text-white uppercase italic flex items-center gap-2">
            <MessageSquare className="w-6 h-6 text-indigo-400" /> Ask the library
          </h2>
          <p className="text-xs text-slate-400 mt-1 font-medium">
            Answers use only the papers in the AKITA library. Local model, 10 to 60 seconds per answer.
          </p>
        </div>
      </div>

      <div
        ref={listRef}
        aria-live="polite"
        onScroll={(e) => {
          const el = e.currentTarget;
          nearBottom.current = el.scrollHeight - el.scrollTop - el.clientHeight <= NEAR_BOTTOM_PX;
        }}
        className="flex-1 min-h-0 overflow-y-auto px-4 sm:px-6 lg:px-8"
      >
        <div className="max-w-3xl mx-auto py-6 space-y-6">
          {turns.length === 0 ? (
            <div className="text-center py-16 px-6 bg-slate-900 border border-slate-800 rounded-3xl space-y-4 shadow-xl">
              <div className="mx-auto w-14 h-14 bg-indigo-500/10 border border-indigo-500/30 rounded-2xl flex items-center justify-center text-indigo-400">
                <MessageSquare className="w-7 h-7" />
              </div>
              <p className="text-sm font-bold text-slate-300">Ask a question about the papers in the library.</p>
            </div>
          ) : (
            turns.map((t) => <TurnView key={t.id} turn={t} busy={busy} onRetry={() => retry(t.id)} />)
          )}
        </div>
      </div>

      <div className="sticky bottom-0 shrink-0 border-t border-slate-800 bg-slate-950 px-4 sm:px-6 lg:px-8 py-4">
        <form
          className="max-w-3xl mx-auto"
          onSubmit={(e) => {
            e.preventDefault();
            submit();
          }}
        >
          <div className="flex items-end gap-3 p-2 bg-slate-900 border border-slate-800 rounded-2xl focus-within:border-indigo-500 focus-within:ring-2 focus-within:ring-indigo-500/40 transition-colors">
            <textarea
              ref={inputRef}
              rows={1}
              value={draft}
              aria-label="Question"
              placeholder="Ask about the papers in the library…"
              onChange={(e) => setDraft(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
                  e.preventDefault();
                  submit();
                }
              }}
              className="flex-1 resize-none max-h-40 overflow-y-auto bg-transparent px-3 py-2 text-sm leading-6 text-slate-100 placeholder-slate-500 focus:outline-none"
            />
            <button
              type="submit"
              disabled={!canSend}
              aria-label="Send question"
              className="shrink-0 w-10 h-10 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-white flex items-center justify-center shadow-lg shadow-indigo-600/30 transition-all focus:outline-none focus-visible:ring-2 focus-visible:ring-indigo-300 disabled:opacity-40 disabled:shadow-none disabled:cursor-not-allowed"
            >
              {busy ? <RefreshCw className="w-4 h-4 animate-spin" /> : <SendHorizontal className="w-4 h-4" />}
            </button>
          </div>
          <div className="flex justify-between gap-4 mt-2 px-1 text-[10px] font-bold uppercase tracking-wider text-slate-500">
            <span>Enter sends. Shift+Enter adds a new line.</span>
            {draft.length > 800 && (
              <span className={`font-mono ${tooLong ? 'text-red-400' : 'text-slate-400'}`}>
                {draft.length}/{MAX_QUESTION}
              </span>
            )}
          </div>
        </form>
      </div>
    </div>
  );
}

interface TurnViewProps {
  turn: ChatTurn;
  busy: boolean;
  onRetry: () => void;
}

// One question bubble and its answer bubble.
function TurnView({ turn, busy, onRetry }: TurnViewProps) {
  return (
    <div className="space-y-3">
      <div className="flex justify-end">
        <p className="max-w-[85%] bg-indigo-600 text-white rounded-2xl rounded-br-md px-4 py-3 text-sm font-medium leading-6 whitespace-pre-wrap break-words shadow-lg shadow-indigo-600/20">
          {turn.question}
        </p>
      </div>
      <div className="flex items-start gap-3">
        <div className="shrink-0 w-8 h-8 rounded-xl bg-indigo-500/10 border border-indigo-500/30 text-indigo-400 flex items-center justify-center">
          <Bot className="w-4 h-4" />
        </div>
        <div className="min-w-0 flex-1 max-w-[92%] bg-slate-900 border border-slate-800 rounded-2xl rounded-tl-md px-5 py-4 text-sm leading-6 text-slate-200 shadow-xl">
          {turn.status === 'waiting' ? (
            <Waiting startedAt={turn.startedAt} />
          ) : turn.status === 'streaming' ? (
            <p className="whitespace-pre-wrap break-words">{turn.text}</p>
          ) : turn.status === 'error' && turn.error ? (
            <div role="alert" className="space-y-3">
              <div className="flex items-start gap-2 text-red-400">
                <AlertCircle className="w-5 h-5 shrink-0 mt-0.5" />
                <div>
                  <p className="font-black">{ERROR_TITLES[turn.error.code] ?? 'The request failed.'}</p>
                  <p className="text-xs text-slate-400 font-medium mt-0.5 break-words">{turn.error.message}</p>
                </div>
              </div>
              <button
                type="button"
                onClick={onRetry}
                disabled={busy}
                className="px-4 py-2 bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-black uppercase tracking-wider rounded-xl inline-flex items-center gap-2 shadow-lg shadow-indigo-600/30 transition-all focus:outline-none focus-visible:ring-2 focus-visible:ring-indigo-300 disabled:opacity-50 disabled:cursor-not-allowed"
              >
                <RefreshCw className="w-3.5 h-3.5" /> Retry
              </button>
            </div>
          ) : turn.done ? (
            <Answer text={turn.text} sources={turn.done.sources} />
          ) : null}
        </div>
      </div>
    </div>
  );
}

// Spinner with elapsed whole seconds.
function Waiting({ startedAt }: { startedAt: number }) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(id);
  }, []);
  const seconds = Math.max(0, Math.floor((now - startedAt) / 1000));
  return (
    <div className="flex items-start gap-3">
      <RefreshCw className="w-4 h-4 mt-1 shrink-0 animate-spin text-indigo-400" />
      <div>
        <p className="font-bold text-slate-100">
          Reading passages… <span aria-hidden="true" className="tabular-nums text-indigo-300">{seconds} s</span>
        </p>
        <p className="text-xs text-slate-500 font-medium">This can take up to a minute on CPU.</p>
      </div>
    </div>
  );
}

// Done answer with citation buttons and sources.
function Answer({ text, sources }: { text: string; sources: Source[] }) {
  const [showAll, setShowAll] = useState(false);
  const [lit, setLit] = useState<{ n: number; at: number } | null>(null);
  const items = useRef(new Map<number, HTMLLIElement>());
  const byN = new Map(sources.map((s) => [s.n, s]));
  const cited = sources.filter((s) => s.cited);
  const uncited = sources.filter((s) => !s.cited);
  const open = showAll || cited.length === 0; // nothing cited: show what matched

  useEffect(() => {
    if (!lit) return;
    items.current.get(lit.n)?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    const id = setTimeout(() => setLit(null), 2000);
    return () => clearTimeout(id);
  }, [lit]);

  const show = (n: number) => {
    if (!byN.get(n)?.cited) setShowAll(true);
    setLit({ n, at: Date.now() });
  };

  const row = (s: Source) => (
    <li
      key={s.n}
      ref={(el) => {
        if (el) items.current.set(s.n, el);
        else items.current.delete(s.n);
      }}
      className={`p-3 rounded-xl border transition-all duration-300 ${
        lit?.n === s.n
          ? 'border-indigo-500 bg-indigo-950/40 ring-2 ring-indigo-500'
          : 'border-slate-800 bg-slate-950/60'
      }`}
    >
      <p className="text-xs font-bold text-slate-100 break-words">
        <span className="font-mono text-indigo-300">[{s.n}]</span>{' '}
        <a
          href={pdfUrl(s.document_id, s.page)}
          target="_blank"
          rel="noopener noreferrer"
          title="Open the PDF in a new tab"
          className="rounded-sm hover:text-indigo-300 hover:underline underline-offset-2 focus:outline-none focus-visible:ring-2 focus-visible:ring-indigo-400"
        >
          {s.title}
          <ExternalLink aria-hidden="true" className="inline-block w-3 h-3 ml-1 -mt-0.5 opacity-60" />
          <span className="sr-only"> (opens the PDF in a new tab)</span>
        </a>{' '}
        <span className="text-slate-400 font-medium">
          — {s.section ? `${s.section}, ` : ''}p. {s.page}
        </span>
      </p>
      <p className="mt-1 text-xs text-slate-500 leading-5 line-clamp-2 break-words">{s.snippet}</p>
    </li>
  );

  return (
    <div className="space-y-4">
      <p className="whitespace-pre-wrap break-words">
        {splitCitations(text).map((part, i) =>
          typeof part === 'string' ? (
            <React.Fragment key={i}>{part}</React.Fragment>
          ) : byN.has(part) ? (
            <button
              key={i}
              type="button"
              aria-label={`Show source ${part}`}
              onClick={() => show(part)}
              className="inline-flex items-center justify-center mx-0.5 px-1.5 h-5 min-w-6 align-text-bottom rounded-md bg-indigo-500/15 border border-indigo-500/40 text-indigo-300 text-[11px] font-bold font-mono hover:bg-indigo-500/30 hover:text-white transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-indigo-400"
            >
              [{part}]
            </button>
          ) : (
            <React.Fragment key={i}>[{part}]</React.Fragment>
          ),
        )}
      </p>

      <div className="pt-3 border-t border-slate-800 space-y-2">
        <h3 className="text-[10px] font-black uppercase tracking-wider text-slate-400">Sources</h3>
        {cited.length === 0 && (
          <p className="text-xs text-slate-500 font-medium">
            The answer cites no source. These studies match your question best:
          </p>
        )}
        <ul className="space-y-2">
          {cited.map(row)}
          {open && uncited.map(row)}
        </ul>
        {cited.length > 0 && uncited.length > 0 && (
          <button
            type="button"
            aria-expanded={showAll}
            onClick={() => setShowAll((v) => !v)}
            className="inline-flex items-center gap-1 rounded-md text-[11px] font-bold uppercase tracking-wider text-indigo-400 hover:text-indigo-300 focus:outline-none focus-visible:ring-2 focus-visible:ring-indigo-400"
          >
            {showAll ? <ChevronUp className="w-3.5 h-3.5" /> : <ChevronDown className="w-3.5 h-3.5" />}
            {showAll ? 'Hide uncited sources' : `Show all retrieved (${sources.length})`}
          </button>
        )}
      </div>
    </div>
  );
}
