import { useCallback, useEffect, useState } from 'react'
import { toast } from 'sonner'
import { getConfirmations, getParameters, postAssertion, postParameter } from '../api/engine'
import type { Confirmation, ParametersResponse } from '../api/engine'
import { getJob, retryJob } from '../api/jobs'
import { ConfirmDialog } from './ConfirmDialog'

const FIELD = 'bg-white/5 border border-white/10 rounded-lg px-3 py-2 text-sm'
const BUTTON = 'px-3 py-1.5 rounded-lg border border-white/10 text-xs font-medium hover:bg-white/10 disabled:opacity-40 cursor-pointer'
const HEADING = 'text-xs uppercase tracking-wider text-gray-500 mb-2'
const SCOPES = [['all', 'Everything'], ['account', 'One account'], ['region', 'One region'], ['resource', 'One resource']]

const scopeText = (kind: string, id: string) => (kind === 'all' ? 'every bill' : `${kind} ${id}`)
const money = (n: number) => n.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })

export function EnginePanel({ jobId, onApplied }: Readonly<{ jobId: string; onApplied: () => void }>) {
  const [items, setItems] = useState<Confirmation[]>([])
  const [params, setParams] = useState<ParametersResponse | null>(null)
  const [busy, setBusy] = useState(false)
  const [asking, setAsking] = useState<Confirmation | null>(null)
  const [why, setWhy] = useState('')
  const [form, setForm] = useState({ key: '', value: '', scope_kind: 'all', scope_id: '', evidence: '' })

  const load = useCallback(() => Promise.all([getConfirmations(jobId), getParameters()])
    .then(([c, p]) => {
      setItems(c.items)
      setParams(p)
      setForm(f => (f.key ? f : { ...f, key: Object.keys(p.registry)[0] ?? '' }))
    })
    .catch((e: unknown) => { toast.error(e instanceof Error ? e.message : 'Could not load confirmations') }), [jobId])

  useEffect(() => { void load() }, [load])

  // Record one fact, run the bill again, and refresh the page once the engine has finished.
  const apply = async (record: () => Promise<unknown>) => {
    setBusy(true)
    try {
      await record()
      await retryJob(jobId)
      let job = await getJob(jobId)
      while (job.status === 'pending' || job.status === 'running') {
        await new Promise(r => setTimeout(r, 1000))
        job = await getJob(jobId)
      }
      if (job.status !== 'done') throw new Error(job.error || 'The re-run failed')
      await load()
      onApplied()
      toast.success('Recorded, and the bill was run again')
    } catch (e) {
      toast.error(e instanceof Error ? e.message : 'Could not apply')
    } finally {
      setBusy(false)
    }
  }

  const def = params?.registry[form.key]
  const scopeMissing = form.scope_kind !== 'all' && !form.scope_id.trim()

  return (
    <div className="bg-white/[0.02] border border-white/10 rounded-xl p-4 space-y-6 text-sm">
      <div>
        <p className={HEADING}>Waiting on your confirmation</p>
        {items.length === 0 && <p className="text-gray-500 text-xs">Nothing on this bill is waiting on a confirmation.</p>}
        <ul className="space-y-2">
          {items.map(it => (
            <li key={`${it.key}|${it.scope_kind}|${it.scope_id}|${it.upper_bound}`}
              className="flex flex-wrap items-center justify-between gap-2 border-b border-white/5 pb-2">
              <span className="min-w-0 break-words">
                <span className="font-mono">{it.key}</span>
                <span className="text-gray-500 text-xs"> · {scopeText(it.scope_kind, it.scope_id)} · {it.rows} row(s), e.g. {it.example}</span>
              </span>
              <span className="flex items-center gap-3">
                <span className="text-[#00C2BB] tabular-nums text-xs">{it.upper_bound ? 'up to ' : ''}{money(it.saving)}</span>
                <button className={BUTTON} disabled={busy} onClick={() => { setWhy(''); setAsking(it) }}>Confirm</button>
              </span>
            </li>
          ))}
        </ul>
      </div>

      <form className="space-y-2" onSubmit={e => {
        e.preventDefault()
        void apply(() => postParameter({ ...form, scope_id: form.scope_kind === 'all' ? '*' : form.scope_id.trim() }))
      }}>
        <p className={HEADING}>Add an assumption value</p>
        <div className="flex flex-wrap gap-2">
          <select aria-label="Assumption" className={FIELD} value={form.key} onChange={e => setForm({ ...form, key: e.target.value })}>
            {Object.entries(params?.registry ?? {}).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
          </select>
          <input aria-label="Value" className={`${FIELD} w-32`} type="number" step="any" required min={def?.min} max={def?.max}
            placeholder={def ? `${def.min} to ${def.max}` : ''} value={form.value} onChange={e => setForm({ ...form, value: e.target.value })} />
          <select aria-label="Applies to" className={FIELD} value={form.scope_kind} onChange={e => setForm({ ...form, scope_kind: e.target.value })}>
            {SCOPES.map(([k, label]) => <option key={k} value={k}>{label}</option>)}
          </select>
          {form.scope_kind !== 'all' && (
            <input aria-label="Scope id" className={FIELD} required placeholder={`${form.scope_kind} id`} value={form.scope_id}
              onChange={e => setForm({ ...form, scope_id: e.target.value })} />
          )}
        </div>
        <input aria-label="Evidence" className={`${FIELD} w-full`} required placeholder="How was this value obtained?" value={form.evidence}
          onChange={e => setForm({ ...form, evidence: e.target.value })} />
        {def && <p className="text-gray-500 text-xs">{def.meaning}</p>}
        <p className="text-gray-500 text-xs">Values are stored for every bill run here. If two have the same scope, the smaller one is used.</p>
        <button className={BUTTON} type="submit" disabled={busy || scopeMissing}>{busy ? 'Running…' : 'Save and re-run'}</button>
        <ul className="text-xs text-gray-400 space-y-1">
          {params?.parameters.map((v, i) => (
            <li key={i}>{v.key} = {v.value} · {scopeText(v.scope_kind, v.scope_id)} · {v.evidence || 'no evidence given'} ({v.set_at.split('T')[0]})</li>
          ))}
        </ul>
      </form>

      <ConfirmDialog
        open={asking !== null}
        onOpenChange={open => { if (!open) setAsking(null) }}
        title="Record this confirmation?"
        confirmLabel="Record and re-run"
        description={asking && (
          <>
            You are recording that <strong className="font-mono">{asking.key}</strong> is true for {scopeText(asking.scope_kind, asking.scope_id)}.
            It is saved for later runs too, and the app cannot undo it.
            <input aria-label="Who confirmed this, and how" className={`${FIELD} w-full mt-3`} placeholder="Who confirmed this, and how"
              value={why} onChange={e => setWhy(e.target.value)} />
          </>
        )}
        onConfirm={() => {
          const it = asking
          setAsking(null)
          if (it) void apply(() => postAssertion({ key: it.key, value: true, scope_kind: it.scope_kind, scope_id: it.scope_id,
            evidence: why.trim() || 'confirmed in the app' }))
        }}
      />
    </div>
  )
}
