import { api } from './api'

// 各业务页共享同一套保存规则。编辑时带回打开记录时的修订号。
export type GrowthRecord<T = Record<string, any>> = {
  id: number
  kind: string
  title: string
  data: T
  revision: number
  updated_at: string
}
type Change = Pick<GrowthRecord<any>, 'kind' | 'title' | 'data'> & { id?: number; revision?: number }

export async function listGrowth<T = Record<string, any>>(kind?: string): Promise<GrowthRecord<T>[]> {
  return (await api('/api/growth', { query: { kind } })).items
}

export async function batchGrowth(items: Change[]): Promise<GrowthRecord[]> {
  const result = await api('/api/growth', { body: { items } })
  return result.items
}

export async function saveGrowth<T>(kind: string, title: string, data: T, existing?: GrowthRecord<any>): Promise<GrowthRecord<T>> {
  const rows = await batchGrowth([{ kind, title, data, id: existing?.id, revision: existing?.revision }])
  return rows[0] as GrowthRecord<T>
}

export async function deleteGrowth(record: GrowthRecord<any>): Promise<void> {
  await api('/api/growth/' + record.id, { method: 'DELETE', body: { revision: record.revision } })
}
