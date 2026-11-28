"use client";

import { useEffect, useRef, useState } from "react";

import { ErrorNote } from "@/components/ui";
import {
  ai,
  ApiError,
  type OnboardingMessage,
  type OnboardingState,
} from "@/lib/api";

/**
 * The conversational onboarding thread.
 *
 * Three rules this component follows, because the honesty of the setup
 * depends on them:
 *
 * - **A failed turn does not lose the typed answer.** The draft is restored
 *   into the box on error, so a rate-limited call costs a tap, not a reply.
 * - **Progress is shown as answered, not as a percentage of a script.**
 *   `missing` comes from the server and shrinks as fields are filled, and
 *   skipping counts as finished, because it is a decision.
 * - **The assistant is never the only way through.** Whenever it fails, the
 *   caller's `onFallback` is offered, which switches to the step-by-step
 *   form that needs no model at all.
 */

const FIELD_LABELS: Record<string, string> = {
  name: "Business name",
  industry: "Industry",
  sub_industry: "Sub-industry",
  description: "What it does",
  operating_cities: "Cities",
  operating_regions: "Regions",
  products_services: "Products & services",
  suppliers: "Suppliers",
  competitors: "Competitors",
  major_expenses: "Main expenses",
  revenue_range: "Revenue range",
  historical_revenue: "Past revenue",
  risks: "Risks",
  goals: "Goals",
  market_dependencies: "Market dependencies",
};

function renderValue(value: unknown): string {
  if (Array.isArray(value)) return value.map(String).join(", ");
  return String(value ?? "");
}

export function AiOnboardingChat({
  onComplete,
  onFallback,
}: {
  onComplete: (result: { businessId: string; note: string | null }) => void;
  onFallback: () => void;
}) {
  const [state, setState] = useState<OnboardingState | null>(null);
  const [messages, setMessages] = useState<OnboardingMessage[]>([]);
  const [suggestions, setSuggestions] = useState<string[]>([]);
  const [draft, setDraft] = useState("");
  const [sending, setSending] = useState(false);
  const [finishing, setFinishing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [unavailable, setUnavailable] = useState(false);
  const endRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    void ai
      .startOnboarding()
      .then((opened) => {
        setState(opened);
        setMessages(opened.messages);
      })
      .catch((caught: Error) => {
        setError(caught.message);
        setUnavailable(true);
      });
  }, []);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages, sending]);

  async function send(text: string) {
    const message = text.trim();
    if (!message || sending || !state) return;

    setSending(true);
    setError(null);
    setSuggestions([]);
    setDraft("");
    setMessages((current) => [...current, { role: "user", content: message }]);

    try {
      const turn = await ai.sendOnboardingMessage(message);
      setMessages((current) => [...current, { role: "assistant", content: turn.reply }]);
      setSuggestions(turn.suggestions);
      setState({
        ...state,
        collected: turn.collected,
        skipped: turn.skipped,
        missing: turn.missing,
        completeness: turn.completeness,
        can_complete: turn.can_complete,
        turns: turn.turns,
      });
    } catch (caught) {
      // Put the answer back in the box. Losing what someone typed because an
      // inference endpoint was busy is the product's fault, not theirs.
      setMessages((current) => current.slice(0, -1));
      setDraft(message);
      const status = caught instanceof ApiError ? caught.status : 0;
      setError(
        caught instanceof ApiError ? caught.message : "The assistant did not answer. Try again.",
      );
      if (status === 503) setUnavailable(true);
    } finally {
      setSending(false);
    }
  }

  async function finish() {
    setFinishing(true);
    setError(null);
    try {
      const result = await ai.completeOnboarding();
      onComplete({ businessId: result.business_id, note: result.note });
    } catch (caught) {
      setError(
        caught instanceof ApiError ? caught.message : "Could not finish setup. Try again.",
      );
      setFinishing(false);
    }
  }

  const collected = Object.entries(state?.collected ?? {});
  const answered = collected.length + (state?.skipped.length ?? 0);
  const total = answered + (state?.missing.length ?? 0);

  return (
    <div className="grid gap-4 lg:grid-cols-[1fr_280px]">
      <section className="card flex min-h-[460px] flex-col p-0">
        <div className="flex-1 space-y-3 overflow-y-auto px-5 py-5">
          {messages.map((message, index) => (
            <Bubble key={index} role={message.role} content={message.content} />
          ))}
          {sending ? <Bubble role="assistant" content="..." muted /> : null}
          <div ref={endRef} />
        </div>

        {suggestions.length > 0 && !sending ? (
          <div className="flex flex-wrap gap-1.5 px-5 pb-3">
            {suggestions.map((suggestion) => (
              <button
                key={suggestion}
                type="button"
                onClick={() => void send(suggestion)}
                className="rounded-full border px-3 py-1 text-[12px] transition-colors"
                style={{
                  borderColor: "var(--color-hairline)",
                  color: "var(--color-ink-soft)",
                }}
              >
                {suggestion}
              </button>
            ))}
          </div>
        ) : null}

        <div
          className="flex items-end gap-2 border-t px-4 py-3"
          style={{ borderColor: "var(--color-hairline)" }}
        >
          <textarea
            value={draft}
            rows={2}
            disabled={sending || unavailable}
            placeholder="Type your answer, or say 'skip'"
            onChange={(event) => setDraft(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter" && !event.shiftKey) {
                event.preventDefault();
                void send(draft);
              }
            }}
            className="input min-h-[44px] flex-1 resize-none"
            aria-label="Your answer"
          />
          <button
            type="button"
            disabled={sending || unavailable || !draft.trim()}
            onClick={() => void send(draft)}
            className="btn-primary"
          >
            Send
          </button>
        </div>
      </section>

      <aside className="space-y-3">
        <div className="card p-4">
          <p className="label">Profile</p>
          <p className="tnum mt-2 text-[26px] leading-none font-semibold tracking-[-0.02em]">
            {answered}
            <span className="text-[15px]" style={{ color: "var(--color-ink-muted)" }}>
              /{total || 15}
            </span>
          </p>
          <p className="mt-1.5 text-[11px]" style={{ color: "var(--color-ink-muted)" }}>
            answered or skipped
          </p>

          {collected.length > 0 ? (
            <dl className="mt-4 space-y-2.5">
              {collected.map(([key, value]) => (
                <div key={key}>
                  <dt className="text-[11px]" style={{ color: "var(--color-ink-muted)" }}>
                    {FIELD_LABELS[key] ?? key}
                  </dt>
                  <dd className="text-[12px] leading-snug">{renderValue(value)}</dd>
                </div>
              ))}
            </dl>
          ) : (
            <p className="mt-4 text-[12px]" style={{ color: "var(--color-ink-muted)" }}>
              Nothing recorded yet. Only what you say is stored.
            </p>
          )}

          {(state?.skipped.length ?? 0) > 0 ? (
            <p className="mt-3 text-[11px]" style={{ color: "var(--color-ink-muted)" }}>
              Skipped: {state?.skipped.map((key) => FIELD_LABELS[key] ?? key).join(", ")}. You can
              add these later on your profile.
            </p>
          ) : null}
        </div>

        <button
          type="button"
          disabled={!state?.can_complete || finishing}
          onClick={() => void finish()}
          className="btn-primary w-full"
        >
          {finishing ? "Setting up..." : "Finish setup"}
        </button>
        {!state?.can_complete ? (
          <p className="text-[11px]" style={{ color: "var(--color-ink-muted)" }}>
            Your name, industry and at least one city are needed before we can start monitoring.
          </p>
        ) : null}

        <button type="button" onClick={onFallback} className="btn-ghost w-full">
          Use the step-by-step form
        </button>
      </aside>

      {error ? (
        <div className="lg:col-span-2">
          <ErrorNote>
            {error}
            {unavailable ? " The step-by-step form works without the assistant." : ""}
          </ErrorNote>
        </div>
      ) : null}
    </div>
  );
}

function Bubble({
  role,
  content,
  muted,
}: {
  role: "user" | "assistant";
  content: string;
  muted?: boolean;
}) {
  const isUser = role === "user";
  return (
    <div className={isUser ? "flex justify-end" : "flex justify-start"}>
      <p
        className="max-w-[85%] rounded-xl px-3.5 py-2.5 text-[13px] leading-relaxed whitespace-pre-wrap"
        style={
          isUser
            ? {
                backgroundColor: "var(--color-accent-wash)",
                color: "var(--color-accent-strong)",
              }
            : {
                backgroundColor: "var(--color-sunken)",
                color: muted ? "var(--color-ink-muted)" : "var(--color-ink)",
              }
        }
      >
        {content}
      </p>
    </div>
  );
}
