"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { AnswerBlock } from "@/components/analyst";
import { AppShell } from "@/components/app-shell";
import { IconSparkle } from "@/components/icons";
import {
  Banner,
  EmptyState,
  ErrorNote,
  Note,
  PageHeader,
  Panel,
  SkeletonCards,
  StateView,
} from "@/components/ui";
import {
  analyst,
  ApiError,
  type Answer,
  type ConversationDetail,
  type ConversationTurn,
} from "@/lib/api";
import { relativeTime } from "@/lib/format";
import { useAsync } from "@/lib/use-async";
import { useWorkspace } from "@/lib/workspace";

/**
 * Ask the analyst.
 *
 * A question goes through the same retrieval the monitoring agent uses —
 * same tool registry, same tenant filter, same ledger — and the answer
 * comes back split into what the sources said and what the analyst worked
 * out. This page never merges those two.
 *
 * Two deliberate absences:
 *
 * - **No streaming.** The answer is only safe to show once its citations
 *   have been checked against the ledger, and a token stream would put
 *   unverified text on screen first. A spinner that says what it is doing
 *   is the honest version.
 * - **No suggested-question carousel that pretends to be personalised.**
 *   The prompts below are generic starting points and are labelled as
 *   examples, not as things the platform has noticed.
 */

const EXAMPLES = [
  "What has happened to my main input costs in the last month?",
  "Which government decisions this quarter affect how I operate?",
  "What are my competitors doing that I should know about?",
  "Is anything threatening my supply chain right now?",
];

export default function AskPage() {
  return (
    <AppShell>
      <AskBody />
    </AppShell>
  );
}

/**
 * The shell owns the workspace context, so everything that reads it has to
 * live inside the shell rather than beside it.
 */
function AskBody() {
  const { aiStatus } = useWorkspace();
  const [question, setQuestion] = useState("");
  const [conversationId, setConversationId] = useState<string | null>(null);
  const [turns, setTurns] = useState<Array<{ question: string; answer: Answer }>>([]);
  const [asking, setAsking] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const endRef = useRef<HTMLDivElement>(null);

  const threads = useAsync(() => analyst.conversations(), []);
  const modelReady = aiStatus?.llm_enabled ?? false;

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [turns.length, asking]);

  const send = useCallback(
    async (text: string) => {
      const trimmed = text.trim();
      if (!trimmed || asking) return;
      setAsking(true);
      setError(null);
      try {
        const answer = await analyst.ask(trimmed, conversationId ?? undefined);
        setConversationId(answer.conversation_id);
        setTurns((current) => [...current, { question: trimmed, answer }]);
        setQuestion("");
        threads.reload();
      } catch (caught) {
        // The typed question is deliberately left in the box. A failed turn
        // should cost a tap, not a retyped paragraph.
        setError(
          caught instanceof ApiError ? caught.message : "The analyst could not be reached.",
        );
      } finally {
        setAsking(false);
      }
    },
    [asking, conversationId, threads],
  );

  const openThread = useCallback(async (id: string) => {
    setError(null);
    try {
      const detail = await analyst.conversation(id);
      setConversationId(detail.id);
      setTurns(replayThread(detail));
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "Could not open that thread.");
    }
  }, []);

  return (
    <>
      <PageHeader
        title="Ask the analyst"
        description="Questions about your business, your market and your competitors, answered from what the platform has collected"
        actions={
          turns.length > 0 ? (
            <button
              type="button"
              className="btn-ghost btn-sm"
              onClick={() => {
                setConversationId(null);
                setTurns([]);
                setError(null);
              }}
            >
              New question
            </button>
          ) : null
        }
      />

      {!modelReady ? (
        <Banner tone="warning">
          No language model is configured, so the analyst cannot answer. Search, the feed and
          alerts all work without one.
        </Banner>
      ) : null}

      <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_15rem]">
        <div className="space-y-4">
          {turns.length === 0 && !asking ? (
            <EmptyState
              icon={<IconSparkle size={20} />}
              title="Ask a question"
              detail="Every answer is built from stories the platform actually collected, and says which came from a publisher and which it worked out. If nothing was collected on the subject, it will say so rather than guess."
            />
          ) : null}

          {turns.map((turn, index) => (
            <Panel key={index} title={turn.question}>
              <div className="p-4">
                <AnswerBlock answer={turn.answer} onFollowUp={send} />
              </div>
            </Panel>
          ))}

          {asking ? (
            <Panel title={question.trim() || "Working…"}>
              <div className="space-y-2 p-4">
                <Note>Searching the archive, then reading what it found.</Note>
                <SkeletonCards count={1} lines={3} />
              </div>
            </Panel>
          ) : null}

          {error ? <ErrorNote>{error}</ErrorNote> : null}

          <div ref={endRef} />

          <form
            className="card p-3.5"
            onSubmit={(event) => {
              event.preventDefault();
              void send(question);
            }}
          >
            <label className="label mb-1.5 block" htmlFor="ask-question">
              Your question
            </label>
            <textarea
              id="ask-question"
              className="input min-h-20 w-full resize-y"
              value={question}
              disabled={!modelReady || asking}
              onChange={(event) => setQuestion(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter" && (event.metaKey || event.ctrlKey)) {
                  event.preventDefault();
                  void send(question);
                }
              }}
              placeholder="What has happened to diesel prices in Sindh this month?"
              maxLength={500}
            />
            <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2">
              <Note>
                {question.length}/500 · Ctrl+Enter to send
              </Note>
              <button
                type="submit"
                className="btn-primary btn-sm"
                disabled={!modelReady || asking || question.trim().length < 3}
              >
                {asking ? "Asking…" : "Ask"}
              </button>
            </div>
          </form>

          {turns.length === 0 ? (
            <div className="flex flex-wrap gap-2">
              {EXAMPLES.map((example) => (
                <button
                  key={example}
                  type="button"
                  className="btn-ghost btn-sm"
                  disabled={!modelReady || asking}
                  onClick={() => setQuestion(example)}
                >
                  {example}
                </button>
              ))}
            </div>
          ) : null}
        </div>

        <aside>
          <Panel title="Earlier questions">
            <StateView
              status={threads.status}
              error={threads.error}
              refreshing={threads.refreshing}
              onRetry={threads.reload}
              skeleton={<SkeletonCards count={2} lines={1} />}
              isEmpty={(threads.data ?? []).length === 0}
              empty={
                <p className="p-4 text-[12px]" style={{ color: "var(--color-ink-muted)" }}>
                  Nothing asked yet.
                </p>
              }
            >
              <ul>
                {(threads.data ?? []).map((thread) => (
                  <li
                    key={thread.id}
                    className="not-first:border-t"
                    style={{ borderColor: "var(--color-hairline)" }}
                  >
                    <button
                      type="button"
                      onClick={() => void openThread(thread.id)}
                      className="w-full px-4 py-2.5 text-left"
                    >
                      <span className="block truncate text-[12px] font-medium">
                        {thread.title}
                      </span>
                      <span
                        className="mt-0.5 block text-[11px]"
                        style={{ color: "var(--color-ink-muted)" }}
                      >
                        {thread.message_count}{" "}
                        {thread.message_count === 1 ? "message" : "messages"} ·{" "}
                        {relativeTime(thread.updated_at)}
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            </StateView>
          </Panel>
        </aside>
      </div>
    </>
  );
}

/**
 * Turn a stored thread back into question/answer pairs.
 *
 * What is stored is the prose and the citations, not the facts/estimates
 * split -- the split belongs to the live response. So a replayed answer
 * shows the text and the sources it cited, and says plainly that the
 * breakdown is only on the live one, rather than silently rendering an
 * answer with an empty "from the sources" block.
 */
function replayThread(detail: ConversationDetail): Array<{ question: string; answer: Answer }> {
  const pairs: Array<{ question: string; answer: Answer }> = [];
  let pending: ConversationTurn | null = null;

  for (const message of detail.messages) {
    if (message.role === "user") {
      pending = message;
      continue;
    }
    if (message.role !== "assistant") continue;
    pairs.push({
      question: pending?.content ?? detail.title,
      answer: {
        conversation_id: detail.id,
        message_id: message.id,
        question: pending?.content ?? detail.title,
        answer: message.content,
        facts: [],
        estimates: [],
        citations: message.citations,
        insufficient_evidence: message.insufficient_evidence,
        follow_up: null,
        rows_retrieved: message.citations.length,
        tool_calls: 0,
        rejected_citations: 0,
        prompt_tokens: 0,
        completion_tokens: 0,
        retrieval_note: "",
      },
    });
    pending = null;
  }
  return pairs;
}
