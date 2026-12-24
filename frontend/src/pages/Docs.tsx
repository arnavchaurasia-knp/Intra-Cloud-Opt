import type { ReactNode } from 'react'
import { Layout } from '../components/Layout'
import type { UserInfo } from '../api/auth'
import { useTitle } from '../lib/useTitle'
import { BackButton } from '../components/BackButton'

function Section({ title, children }: Readonly<{ title: string; children: ReactNode }>) {
  return (
    <section className="p-6 rounded-xl border border-[var(--fcp-border-subtle)] bg-[var(--fcp-bg-surface)] shadow-[var(--fcp-card-shadow)]">
      <h2 className="text-base font-bold mb-3 text-[color:var(--fcp-text-primary)]">{title}</h2>
      <div className="space-y-3 text-sm text-[color:var(--fcp-text-secondary)]">{children}</div>
    </section>
  )
}

function Rows({ rows }: Readonly<{ rows: [string, string][] }>) {
  return (
    <dl className="space-y-2">
      {rows.map(([term, meaning]) => (
        <div key={term} className="grid gap-1 sm:grid-cols-[15rem_1fr]">
          <dt className="font-semibold text-[color:var(--fcp-text-primary)] break-words">{term}</dt>
          <dd>{meaning}</dd>
        </div>
      ))}
    </dl>
  )
}

export function Docs({ user }: Readonly<{ user: UserInfo }>) {
  useTitle('Documentation')

  return (
    <Layout user={user}>
      <div className="max-w-5xl mx-auto px-6 py-8 leading-relaxed">
        <BackButton fallback="/dashboard" />
        <div className="mt-2 mb-8">
          <h1 className="text-2xl font-bold tracking-tight text-[color:var(--fcp-text-primary)]">Documentation</h1>
          <p className="text-sm text-[color:var(--fcp-text-secondary)] mt-1">
            This tool reads an AWS bill and reports what could be saved by staying on AWS. It is a rules engine with no AI agent.
          </p>
        </div>

        <div className="space-y-6">
          <Section title="How a bill is processed">
            <Rows rows={[
              ['1. Identify', 'The file type is worked out from its content, never its name. A bill it cannot identify is refused with a reason.'],
              ['2. Price', 'Each line is compared with like-for-like AWS options in its own region, using AWS public On-Demand prices.'],
              ['3. Report', 'Rows reconcile to the bill total. A line with no proven saving stays at its billed cost.'],
            ]} />
          </Section>

          <Section title="Which files are read">
            <p>An unzipped Cost &amp; Usage Report CSV, a Cost Explorer CSV or XLSX export, or an AWS console PDF bill. ZIP, gzip and Parquet files are not read yet. A CUR with resource IDs gives the most findings.</p>
            <p>If a spreadsheet-style bill names no region, choose one when you upload. It applies to every line that names none. If you choose nothing, those lines stay unpriced.</p>
          </Section>

          <Section title="Reading the report">
            <Rows rows={[
              ['Headline saving', 'Provable from the bill, at On-Demand prices. Lines covered by Savings Plans or Reserved Instances are left out.'],
              ['Customer-confirmed', 'Savings that rest on something you have confirmed. Counted separately, never in the headline.'],
              ['If you confirm', 'Savings that need a fact the bill cannot show. Never added to the headline.'],
              ['Upper bound', 'A ceiling, not an estimate. Shown on its own line.'],
              ['Row status', 'optimized, already_optimal, gated (waiting on you or on data) or passthrough (with a named reason).'],
              ['Partial run', 'Too much of the spend could not be priced, so the figures do not cover the whole bill.'],
            ]} />
          </Section>

          <Section title="Confirmations and assumptions">
            <p>Both are on the job page, and both run the bill again. They are saved for every later bill, and the app cannot undo them. One that applies to everything also applies to other customers' bills.</p>
            <p>If two assumption values have the same scope, the smaller one is used.</p>
          </Section>

          <Section title="Not covered">
            <p>Savings Plans and Reserved Instance advice, rightsizing or anything that needs utilisation data, and other clouds.</p>
          </Section>

          <Section title="Local API">
            <p>The server listens on this machine only (127.0.0.1) and has no sign-in.</p>
            <Rows rows={[
              ['POST /api/jobs', 'Upload a bill as multipart form data: file, and optionally prospect_name and region.'],
              ['GET /api/jobs', 'List jobs. Jobs are forgotten when the server restarts.'],
              ['GET /api/jobs/{id}', 'Status of one job.'],
              ['GET /api/jobs/{id}/download', 'The HTML report. Add ?format=xlsx, csv, json, summary or bill. csv gives totals; add level=line-item for rows.'],
              ['GET /api/jobs/{id}/confirmations', 'What is waiting on a confirmation.'],
              ['POST /api/jobs/{id}/retry', 'Run the job again.'],
              ['GET, POST /api/assertions', 'JSON: key, value, scope_kind, scope_id, evidence.'],
              ['GET, POST /api/parameters', 'JSON: key, value, scope_kind, scope_id, evidence.'],
              ['GET /api/regions', 'Regions with a price list loaded.'],
            ]} />
          </Section>
        </div>
      </div>
    </Layout>
  )
}
