// Calls that only the same-cloud engine serves: customer assertions and numeric assumptions.
import { getJSON, sendJSON } from './http'

export const ENGINE_ID = 'intra-cloud-opt-v1'

export interface Confirmation {
  key: string; scope_kind: string; scope_id: string; upper_bound: boolean
  saving: number; rows: number; example: string
}

export interface ParameterDef { label: string; unit: string; min: string; max: string; meaning: string }
export interface ParameterValue { key: string; value: string; scope_kind: string; scope_id: string; evidence: string; set_by: string; set_at: string }
export interface ParametersResponse { registry: Record<string, ParameterDef>; parameters: ParameterValue[] }

export const getConfirmations = (jobId: string) =>
  getJSON<{ items: Confirmation[] }>(`/api/jobs/${encodeURIComponent(jobId)}/confirmations`)

export const getParameters = () => getJSON<ParametersResponse>('/api/parameters')

export const postAssertion = (body: { key: string; value: boolean; scope_kind: string; scope_id: string; evidence: string }) =>
  sendJSON('POST', '/api/assertions', body)

export const postParameter = (body: { key: string; value: string; scope_kind: string; scope_id: string; evidence: string }) =>
  sendJSON('POST', '/api/parameters', body)

/** Regions the engine has price lists for. A server without this route answers with an empty list. */
export async function getRegions(): Promise<string[]> {
  const res = await getJSON<{ regions?: string[] }>('/api/regions')
  return res.regions ?? []
}
