"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { Suspense } from "react";

import { AppShell } from "@/components/app-shell";
import { ReportRenderer } from "@/components/reports/renderers";
import { IconChevronLeft, IconPrint, IconReports } from "@/components/icons";
import {
  InfoNote,
  Note,
  PageHeader,
  SkeletonCards,
  Tag,
} from "@/components/ui";
import { REPORTS, periodLabel, reportByKind, type ReportSpec } from "@/lib/reports";
import { useWorkspace } from "@/lib/workspace";

/**
 * Reports.
 *
 * Each report is generated from the rows the platform already holds, in the
 * browser, when the reader opens it. There is no stored report archive
 * behind this page and no server-side generation step — so a report is
 * always current as of the moment it is opened, and the date on it says so.
 *
 * Export is the browser's print dialogue, which every platform turns into a
 * PDF. The print stylesheet strips the app chrome and leaves the document.
 */

export default function ReportsPage() {
  return (
    <AppShell title="Reports">
      <Suspense fallback={<SkeletonCards count={3} />}>
        <ReportsBody />
      </Suspense>
    </AppShell>
  );
}

function ReportsBody() {
  const router = useRouter();
  const params = useSearchParams();
  const { capabilities } = useWorkspace();

  const spec = reportByKind(params.get("report"));
  const available = REPORTS.filter((report) =>
    report.applies ? report.applies(capabilities) : true,
  );

  if (spec) {
    return <ReportView spec={spec} onBack={() => router.push("/reports")} />;
  }

  return (
    <>
      <PageHeader
        title="Reports"
        description="Briefings assembled from what has actually been collected for your business. Each one is generated when you open it, from live data."
      />

      <div className="stagger grid gap-2.5 sm:grid-cols-2">
        {available.map((report) => (
          <button
            key={report.kind}
            type="button"
            onClick={() => router.push(`/reports?report=${report.kind}`)}
            className="card card-hover p-5 text-left"
          >
            <div className="flex items-start justify-between gap-3">
              <span
                className="grid size-9 shrink-0 place-items-center rounded-lg"
                style={{
                  backgroundColor: "var(--color-accent-wash)",
                  color: "var(--color-accent-ink)",
                }}
              >
                <IconReports size={17} />
              </span>
              <span className="pill">{report.cadence}</span>
            </div>

            <h2 className="mt-3 text-[15px] font-semibold tracking-[-0.01em]">{report.title}</h2>
            <p
              className="mt-1.5 text-[13px] leading-relaxed"
              style={{ color: "var(--color-ink-muted)" }}
            >
              {report.description}
            </p>

            <div className="mt-3 flex flex-wrap gap-1.5">
              {report.draws.map((source) => (
                <Tag key={source}>{source}</Tag>
              ))}
            </div>

            <Note className="mt-3">Covers {periodLabel(report.windowDays)}</Note>
          </button>
        ))}
      </div>

      {available.length < REPORTS.length ? (
        <div className="mt-4">
          <InfoNote>
            {REPORTS.length - available.length} further report
            {REPORTS.length - available.length === 1 ? "" : "s"} become available once the
            sections they draw on are being collected for your business — social intelligence,
            projects and prices each need a source to report on.
          </InfoNote>
        </div>
      ) : null}

      <Note className="mt-5">
        Reports are built in your browser from the same endpoints the rest of the product reads.
        Nothing is stored server-side, so a report always reflects what has been collected as of
        the moment you open it — the generation time is printed on every one.
      </Note>
    </>
  );
}

function ReportView({ spec, onBack }: { spec: ReportSpec; onBack: () => void }) {
  return (
    <>
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3 no-print">
        <button type="button" onClick={onBack} className="btn-quiet px-2">
          <IconChevronLeft size={15} />
          All reports
        </button>

        <div className="flex items-center gap-2">
          <span className="pill">{spec.cadence}</span>
          <button type="button" onClick={() => window.print()} className="btn-primary btn-sm">
            <IconPrint size={14} />
            Export as PDF
          </button>
        </div>
      </div>

      <ReportRenderer spec={spec} />

      <Note className="mt-4 no-print">
        &ldquo;Export as PDF&rdquo; opens your browser&rsquo;s print dialogue — choose
        &ldquo;Save as PDF&rdquo; as the destination. The app chrome is stripped from the printed
        output, leaving the document above.
      </Note>
    </>
  );
}
