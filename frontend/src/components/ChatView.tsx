import React, { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import {
  ChevronDown,
  ChevronUp,
  Cpu,
  MessageSquarePlus,
  Scale,
  Send,
  ShieldAlert,
  Wrench,
} from 'lucide-react';
import {
  api,
  ChatMessageItem,
  ChatSessionItem,
  LanguageMode,
  LegalGuidanceResponse,
  LLMStatusResponse,
} from '../api/client';

export const ChatView: React.FC<{ caseId: string }> = ({ caseId }) => {
  const { i18n } = useTranslation();
  const isTa = i18n.language === 'ta';

  const [llmStatus, setLlmStatus] = useState<LLMStatusResponse | null>(null);
  const [sessions, setSessions] = useState<ChatSessionItem[]>([]);
  const [activeSession, setActiveSession] = useState<ChatSessionItem | null>(null);
  const [messages, setMessages] = useState<ChatMessageItem[]>([]);
  const [input, setInput] = useState('');
  const [langMode, setLangMode] = useState<LanguageMode>('AUTO');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [openCits, setOpenCits] = useState<Record<string, boolean>>({});
  const [showLegal, setShowLegal] = useState(false);
  const [legalData, setLegalData] = useState<LegalGuidanceResponse | null>(null);
  const [legalBusy, setLegalBusy] = useState(false);

  const loadSessions = async () => {
    const list = await api.listChatSessions(caseId);
    setSessions(list);
    if (list.length > 0 && !activeSession) {
      setActiveSession(list[0]);
      setMessages(await api.listChatMessages(caseId, list[0].id));
    }
  };

  useEffect(() => {
    setActiveSession(null);
    setMessages([]);
    api.getLlmStatus().then(setLlmStatus).catch(() => {});
    loadSessions().catch(() => {});
  }, [caseId]);

  const startNewSession = async () => {
    setError('');
    try {
      const created = await api.createChatSession(
        caseId,
        isTa ? 'விசாரணை அரட்டை' : `Chat ${new Date().toLocaleTimeString()}`,
        langMode
      );
      setSessions((prev) => [created, ...prev]);
      setActiveSession(created);
      setMessages([]);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to create session');
    }
  };

  const selectSession = async (s: ChatSessionItem) => {
    setActiveSession(s);
    setError('');
    try {
      setMessages(await api.listChatMessages(caseId, s.id));
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to load messages');
    }
  };

  const handleSend = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!input.trim() || busy) return;
    setError('');
    setBusy(true);
    try {
      let target = activeSession;
      if (!target) {
        target = await api.createChatSession(
          caseId,
          input.trim().slice(0, 48),
          langMode
        );
        setSessions((prev) => [target!, ...prev]);
        setActiveSession(target);
      }
      const res = await api.sendChatMessage(caseId, target.id, input.trim(), langMode);
      setMessages((prev) => [...prev, res.user_message, res.assistant_message]);
      setInput('');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to send message');
    } finally {
      setBusy(false);
    }
  };

  const openLegalDrawer = async () => {
    setShowLegal(true);
    setLegalBusy(true);
    try {
      const l: 'en' | 'ta' | 'tanglish' =
        langMode === 'ta' || isTa ? 'ta' : langMode === 'tanglish' ? 'tanglish' : 'en';
      setLegalData(await api.getLegalGuidance(caseId, l));
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to fetch legal guidance');
    } finally {
      setLegalBusy(false);
    }
  };

  return (
    <div className="grid gap-4 lg:grid-cols-4">
      {/* Left Sidebar: Sessions & On-Demand Legal Button */}
      <div className="space-y-3 rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
        <button
          type="button"
          onClick={startNewSession}
          className="flex w-full items-center justify-center gap-1.5 rounded-lg bg-tnp-navy px-3 py-2 text-xs font-semibold text-white hover:bg-tnp-slate"
        >
          <MessageSquarePlus className="h-4 w-4" />
          {isTa ? 'புதிய அரட்டை' : 'New Chat Session'}
        </button>

        <button
          type="button"
          onClick={openLegalDrawer}
          className="flex w-full items-center justify-center gap-1.5 rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-xs font-semibold text-amber-900 hover:bg-amber-100"
        >
          <Scale className="h-4 w-4" />
          {isTa ? 'சட்ட வழிகாட்டுதல் (கோரிக்கை)' : 'Legal Guidance (On-Demand)'}
        </button>

        <div className="border-t border-slate-200 pt-2">
          <div className="mb-1.5 text-[11px] font-semibold text-slate-500">
            {isTa ? 'அரட்டை வரலாறு' : 'Case Chat Sessions'}
          </div>
          <div className="max-h-72 space-y-1 overflow-y-auto">
            {sessions.length === 0 ? (
              <div className="text-[11px] text-slate-400">
                {isTa ? 'அரட்டைகள் இல்லை' : 'No sessions yet'}
              </div>
            ) : (
              sessions.map((s) => (
                <button
                  key={s.id}
                  type="button"
                  onClick={() => selectSession(s)}
                  className={`w-full truncate rounded-lg px-2.5 py-2 text-left text-xs ${
                    activeSession?.id === s.id
                      ? 'bg-tnp-navy/10 font-semibold text-tnp-navy'
                      : 'text-slate-700 hover:bg-slate-100'
                  }`}
                >
                  {s.title}
                </button>
              ))
            )}
          </div>
        </div>
      </div>

      {/* Main Chat Window */}
      <div className="flex h-[560px] flex-col rounded-xl border border-slate-200 bg-white shadow-sm lg:col-span-3">
        {/* Top Bar */}
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 px-4 py-2.5">
          <div className="flex items-center gap-2 text-xs">
            <Cpu className="h-4 w-4 text-tnp-navy" />
            <span className="font-semibold text-tnp-navy">
              {isTa ? 'AI இணை-விசாரணையாளர்' : 'AI Co-Investigator'}
            </span>
            <span
              className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                llmStatus?.active_model_installed
                  ? 'bg-emerald-100 text-emerald-800'
                  : 'bg-amber-100 text-amber-800'
              }`}
            >
              {llmStatus?.active_model_installed
                ? `Local LLM Ready (${llmStatus.configured_model})`
                : 'Offline • Deterministic Tool Mode'}
            </span>
          </div>

          <div className="flex items-center gap-1 rounded-lg bg-slate-100 p-0.5 text-[11px] font-medium">
            {(['AUTO', 'en', 'ta', 'tanglish'] as LanguageMode[]).map((m) => (
              <button
                key={m}
                type="button"
                onClick={() => setLangMode(m)}
                className={`rounded px-2 py-1 ${
                  langMode === m ? 'bg-white text-tnp-navy shadow-sm font-semibold' : 'text-slate-600'
                }`}
              >
                {m === 'ta' ? 'தமிழ்' : m === 'en' ? 'EN' : m === 'tanglish' ? 'Tanglish' : 'Auto'}
              </button>
            ))}
          </div>
        </div>

        {/* Messages */}
        <div className="flex-1 space-y-3 overflow-y-auto p-4">
          {messages.length === 0 && (
            <div className="py-12 text-center text-xs text-slate-500">
              <p className="font-medium text-slate-700">
                {isTa
                  ? 'தமிழ், ஆங்கிலம் அல்லது Tanglish-இல் கேள்விகளைக் கேட்கலாம்.'
                  : 'Ask questions in English, Tamil (தமிழ்), or Tanglish.'}
              </p>
              <div className="mt-3 flex flex-wrap justify-center gap-2">
                {[
                  'Summarize CDR top contacts and night calls',
                  'What next steps should I take?',
                  'Cross-case links irukka?',
                  'வங்கி பரிவர்த்தனை சுருக்கம் காட்டு',
                ].map((prompt) => (
                  <button
                    key={prompt}
                    type="button"
                    onClick={() => setInput(prompt)}
                    className="rounded-full border border-slate-300 bg-slate-50 px-3 py-1 text-[11px] text-slate-700 hover:bg-slate-100"
                  >
                    {prompt}
                  </button>
                ))}
              </div>
            </div>
          )}

          {messages.map((m) => {
            const isUser = m.role === 'user';
            const citOpen = Boolean(openCits[m.id]);
            return (
              <div key={m.id} className={`flex ${isUser ? 'justify-end' : 'justify-start'}`}>
                <div
                  className={`max-w-[85%] rounded-2xl px-4 py-2.5 text-xs leading-relaxed ${
                    isUser
                      ? 'bg-tnp-navy text-white'
                      : 'border border-slate-200 bg-slate-50 text-slate-900'
                  }`}
                >
                  <div className="whitespace-pre-wrap">{m.content}</div>

                  {!isUser && (
                    <div className="mt-2 space-y-1.5 border-t border-slate-200/80 pt-2">
                      <div className="flex flex-wrap items-center gap-1.5">
                        {m.tool_trace_json.map((tr, i) => (
                          <span
                            key={i}
                            className="inline-flex items-center gap-1 rounded bg-blue-100 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-blue-800"
                          >
                            <Wrench className="h-2.5 w-2.5" />
                            {tr.tool}
                          </span>
                        ))}
                        {Boolean(m.flags_json?.advisory_legal) && (
                          <span className="rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-semibold text-amber-900">
                            Advisory Legal
                          </span>
                        )}
                        {Boolean(m.flags_json?.refusal) && (
                          <span className="rounded bg-slate-200 px-1.5 py-0.5 text-[10px] font-semibold text-slate-700">
                            Grounded Refusal
                          </span>
                        )}
                        {m.citations_json.length > 0 && (
                          <button
                            type="button"
                            onClick={() => setOpenCits((prev) => ({ ...prev, [m.id]: !prev[m.id] }))}
                            className="inline-flex items-center gap-1 rounded border border-slate-300 bg-white px-2 py-0.5 text-[10px] font-semibold text-slate-700"
                          >
                            {m.citations_json.length} Citations
                            {citOpen ? <ChevronUp className="h-3 w-3" /> : <ChevronDown className="h-3 w-3" />}
                          </button>
                        )}
                      </div>

                      {citOpen && (
                        <div className="space-y-0.5 rounded-lg bg-white p-2 font-mono text-[10px] text-slate-600">
                          {m.citations_json.map((c, idx) => (
                            <div key={idx}>
                              {c.crime_number ? `[${c.crime_number}] ` : ''}
                              {c.table} • {c.file_name} (row/page {c.source_row_or_page ?? '—'})
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  )}
                </div>
              </div>
            );
          })}
          {busy && (
            <div className="text-xs italic text-slate-500">
              {isTa ? 'ஆய்வு செய்கிறது…' : 'Querying deterministic tools & local assistant…'}
            </div>
          )}
        </div>

        {error && (
          <div className="mx-4 mb-2 flex items-center gap-2 rounded-lg bg-red-50 px-3 py-1.5 text-xs text-red-700">
            <ShieldAlert className="h-3.5 w-3.5 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        <form onSubmit={handleSend} className="flex gap-2 border-t border-slate-200 p-3">
          <input
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder={
              isTa
                ? 'வழக்குத் தரவு குறித்து கேட்கவும் (EN / தமிழ் / Tanglish)…'
                : 'Ask about this case in English, Tamil, or Tanglish…'
            }
            className="flex-1 rounded-lg border border-slate-300 px-3 py-2 text-xs focus:border-tnp-accent focus:outline-none"
          />
          <button
            type="submit"
            disabled={busy || !input.trim()}
            className="inline-flex items-center gap-1.5 rounded-lg bg-tnp-accent px-4 py-2 text-xs font-semibold text-white hover:bg-blue-700 disabled:opacity-50"
          >
            <Send className="h-3.5 w-3.5" />
            {isTa ? 'அனுப்பு' : 'Send'}
          </button>
        </form>
      </div>

      {/* On-Demand Legal Guidance Modal / Drawer */}
      {showLegal && (
        <div className="fixed inset-0 z-40 flex items-center justify-center bg-slate-900/60 p-4">
          <div className="max-h-[85vh] w-full max-w-2xl overflow-y-auto rounded-2xl bg-white p-6 shadow-2xl">
            <div className="flex items-center justify-between border-b border-slate-200 pb-3">
              <div className="flex items-center gap-2 text-base font-bold text-tnp-navy">
                <Scale className="h-5 w-5 text-amber-600" />
                {isTa ? 'சட்ட வழிகாட்டுதல் (ஆலோசனைக் குறிப்பு)' : 'On-Demand Legal Reference Guidance'}
              </div>
              <button
                type="button"
                onClick={() => setShowLegal(false)}
                className="rounded-lg border border-slate-300 px-3 py-1 text-xs font-semibold text-slate-700"
              >
                {isTa ? 'மூடு' : 'Close'}
              </button>
            </div>

            {legalBusy ? (
              <div className="py-10 text-center text-xs text-slate-500">Loading offline legal reference…</div>
            ) : legalData ? (
              <div className="mt-4 space-y-3">
                <div className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-xs font-semibold text-amber-900">
                  {legalData.advisory_banner}
                </div>
                {legalData.provisions.map((p, i) => (
                  <div key={i} className="rounded-xl border border-slate-200 bg-slate-50 p-3.5 text-xs">
                    <div className="flex flex-wrap items-center gap-2 font-bold text-tnp-navy">
                      <span>{p.act} — {p.section}</span>
                      {p.legacy_equivalent && (
                        <span className="rounded bg-slate-200 px-1.5 py-0.5 text-[10px] font-medium text-slate-700">
                          Legacy: {p.legacy_equivalent}
                        </span>
                      )}
                    </div>
                    <div className="mt-1 font-semibold text-slate-800">{p.title}</div>
                    <p className="mt-1 text-slate-700">{isTa ? p.description_ta : p.description}</p>
                    <div className="mt-1.5 text-[11px] text-slate-600">
                      <strong>Case Basis:</strong> {p.case_basis}
                    </div>
                    <div className="mt-1 text-[10px] italic text-amber-800">{p.verification_note}</div>
                  </div>
                ))}
              </div>
            ) : null}
          </div>
        </div>
      )}
    </div>
  );
};
