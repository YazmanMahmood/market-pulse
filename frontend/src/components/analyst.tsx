"use client";

import { IconExternal, IconSparkle } from "@/components/icons";
import { Badge, Note, SourceLink, Tag } from "@/components/ui";
import { formatDate } from "@/lib/format";
import type { Answer, Citation } from "@/lib/api";

/**
 * Rendering for the AI business analyst.
 *
 * The entire design of this component is one rule: **a reader must be able
 * to tell, without reading carefully, which sentences came from a publisher
 * and which the model worked out.**
 *
 * The API returns them as two arrays for that reason, and this file keeps
 * them in two visually distinct blocks rather than interleaving them into
 * one readable paragraph. Interleaving would read better and would destroy
 * the only thing that lets someone judge the answer. `AnswerBlock` is the
 * boundary marker here, the way `AnalysisBlock` is on the feed.
 *
 * The prose answer sits on top because that is what people read first, but
 * it is explicitly labelled as a summary of the two blocks beneath it, not
 * as a separate claim.
 */

export function CitationLink({ citation }: { citation: Citation }) {
  return (
    <SourceLink href={citation.url} className="inline-flex items-center gap-1">
      {citation.source_name}
      <IconExternal size={10} />
    </SourceLink>
  );
}

/** What the retrieved rows say. Each one points at the row it came from. */
function FactsBlock({ answer }: { answer: Answer }) {
  if (answer.facts.length === 0) {
    // A replayed answer from an earlier thread. The prose and the citations
    // were stored; the fact/estimate split belongs to the live response and
    // is not reconstructed, because reconstructing it would mean guessing
    // which sentence came from which source.
    if (answer.citations.length === 0) return null;
    return (
      <section
        className="rounded-lg border p-3.5"
        style={{ borderColor: "var(--color-hairline)" }}
      >
        <div className="mb-2 flex items-center gap-2">
          <p className="label">Sources cited at the time</p>
          <Badge tone="neutral">from an earlier answer</Badge>
        </div>
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
          {answer.citations.map((citation) => (
            <CitationLink key={citation.url} citation={citation} />
          ))}
        </div>
      </section>
    );
  }
  const byUrl = new Map(answer.citations.map((citation) => [citation.url, citation]));

  return (
    <section
      className="rounded-lg border p-3.5"
      style={{ borderColor: "var(--color-hairline)" }}
    >
      <div className="mb-2.5 flex items-center gap-2">
        <p className="label">From the sources</p>
        <Badge tone="good">collected</Badge>
      </div>
      <ul className="space-y-2.5">
        {answer.facts.map((fact, index) => {
          const citation = byUrl.get(fact.source_url);
          return (
            <li key={`${fact.source_url}-${index}`} className="text-[13px] leading-relaxed">
              <p>{fact.statement}</p>
              <p className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-[11px]">
                {citation ? (
                  <>
                    <CitationLink citation={citation} />
                    {citation.published_on ? (
                      <span style={{ color: "var(--color-ink-muted)" }}>
                        {formatDate(citation.published_on)}
                      </span>
                    ) : null}
                  </>
                ) : (
                  <SourceLink href={fact.source_url}>source</SourceLink>
                )}
              </p>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

/** What the analyst worked out. Never presented as established. */
function EstimatesBlock({ answer }: { answer: Answer }) {
  if (answer.estimates.length === 0) return null;
  return (
    <section
      className="rounded-lg p-3.5"
      style={{ backgroundColor: "var(--color-sunken)" }}
    >
      <div className="mb-2.5 flex items-center gap-2">
        <IconSparkle size={13} />
        <p className="label">Analyst estimate</p>
        <Badge tone="warning">inferred, not collected</Badge>
      </div>
      <ul className="space-y-3">
        {answer.estimates.map((estimate, index) => (
          <li key={index} className="text-[13px] leading-relaxed">
            <p className="font-medium">{estimate.statement}</p>
            <p className="mt-1" style={{ color: "var(--color-ink-soft)" }}>
              {estimate.reasoning}
            </p>
            {estimate.assumptions.length > 0 ? (
              <div className="mt-1.5 flex flex-wrap gap-1.5">
                {estimate.assumptions.map((assumption) => (
                  <Tag key={assumption}>{assumption}</Tag>
                ))}
              </div>
            ) : null}
          </li>
        ))}
      </ul>
    </section>
  );
}

export function AnswerBlock({
  answer,
  onFollowUp,
}: {
  answer: Answer;
  onFollowUp?: (question: string) => void;
}) {
  return (
    <div className="space-y-3">
      <p className="text-[14px] leading-relaxed whitespace-pre-line">{answer.answer}</p>

      {answer.insufficient_evidence ? (
        <div
          className="rounded-lg px-3 py-2.5 text-[12px] leading-relaxed"
          style={{
            backgroundColor: "var(--color-warning-wash)",
            color: "var(--color-warning-ink)",
          }}
        >
          The archive did not hold enough to answer this. That is a statement about what has
          been collected, not about what has happened.
        </div>
      ) : null}

      <FactsBlock answer={answer} />
      <EstimatesBlock answer={answer} />

      {answer.rejected_citations > 0 ? (
        <Note>
          {answer.rejected_citations}{" "}
          {answer.rejected_citations === 1 ? "claim was" : "claims were"} removed for citing
          something this search did not retrieve.
        </Note>
      ) : null}

      <div
        className="flex flex-wrap items-center gap-x-4 gap-y-1.5 border-t pt-2.5 text-[11px]"
        style={{ borderColor: "var(--color-hairline)", color: "var(--color-ink-muted)" }}
      >
        <span>
          {answer.rows_retrieved} {answer.rows_retrieved === 1 ? "row" : "rows"} read ·{" "}
          {answer.tool_calls} {answer.tool_calls === 1 ? "search" : "searches"}
        </span>
        <span className="tnum">
          {answer.prompt_tokens + answer.completion_tokens} tokens
        </span>
        {answer.retrieval_note ? <span>retrieval: {answer.retrieval_note}</span> : null}
      </div>

      {answer.follow_up && onFollowUp ? (
        <button
          type="button"
          className="btn-ghost btn-sm"
          onClick={() => onFollowUp(answer.follow_up as string)}
        >
          Ask: {answer.follow_up}
        </button>
      ) : null}
    </div>
  );
}
