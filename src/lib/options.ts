import { useEffect, useState } from 'react'
import { api } from './api'
import type { Source } from '../data/requests'

type Rec = { cells: (string | string[])[]; status: string }

const TTL = 60_000
const cache = new Map<string, { at: number; names: Promise<string[]> }>()

/** Active names from a Constant catalog (Organization > Constant), first column, alphabetical, cached for a minute. */
export function constantNames(id: string, category = ''): Promise<string[]> {
  const cacheKey = category ? `${id}|${category}` : id
  const hit = cache.get(cacheKey)
  if (hit && Date.now() - hit.at < TTL) return hit.names
  const names = (async () => {
    const found = new Set<string>()
    for (let page = 1; ; page += 1) {
      const result = await api<{ items: Rec[]; total: number }>(`/records/constant-${id}?page=${page}&size=200`)
      result.items.filter((row) => row.status !== 'Inactive' && (!category || row.cells[1] === category)).forEach((row) => { const name = String(row.cells[0] ?? '').trim(); if (name) found.add(name) })
      if (page * 200 >= result.total || !result.items.length) break
    }
    return [...found].sort((a, b) => a.localeCompare(b))
  })()
  names.catch(() => cache.delete(cacheKey))
  cache.set(cacheKey, { at: Date.now(), names })
  return names
}

/** Options for several catalogs at once. Missing or unreadable catalogs give an empty list. */
export function useConstants(ids: string[]): Record<string, string[]> {
  const [options, setOptions] = useState<Record<string, string[]>>({})
  const key = ids.join('|')
  useEffect(() => {
    let cancelled = false
    Promise.all(ids.map(async (id) => [id, await constantNames(id).catch(() => [] as string[])] as const))
      .then((pairs) => { if (!cancelled) setOptions(Object.fromEntries(pairs)) })
    return () => { cancelled = true }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key])
  return options
}

const names = (items: { cells: unknown[]; status: string }[]) => items.filter((row) => row.status !== 'Inactive').map((row) => String(row.cells[0] ?? '').trim()).filter(Boolean)

/** First-column names of any catalog screen, or the departments. Cached with the constants. */
export function recordNames(screen: string): Promise<string[]> {
  const id = `~${screen}`
  const hit = cache.get(id)
  if (hit && Date.now() - hit.at < TTL) return hit.names
  const found = (async () => {
    if (screen === 'departments') return (await api<{ name: string }[]>('/departments')).map((item) => item.name).sort((a, b) => a.localeCompare(b))
    const result = await api<{ items: Rec[] }>(`/records/${encodeURIComponent(screen)}?size=200`)
    return [...new Set(names(result.items))].sort((a, b) => a.localeCompare(b))
  })()
  found.catch(() => cache.delete(id))
  cache.set(id, { at: Date.now(), names: found })
  return found
}

/** Options for the constant/record based sources (employee based ones are computed by the caller). */
export function useRemoteSources(sources: (Source | undefined)[]): Record<string, string[]> {
  const [options, setOptions] = useState<Record<string, string[]>>({})
  const wanted = [...new Set(sources.flatMap((source) => (source && !Array.isArray(source) && ('constant' in source || 'records' in source) ? [JSON.stringify(source)] : [])))]
  const key = wanted.join('|')
  useEffect(() => {
    let cancelled = false
    Promise.all(wanted.map(async (raw) => {
      const source = JSON.parse(raw) as { constant?: string; category?: string; records?: string }
      const list = source.constant ? await constantNames(source.constant, source.category) : await recordNames(source.records ?? '')
      return [raw, list] as const
    }).map((job) => job.catch(() => null))).then((pairs) => {
      if (!cancelled) setOptions(Object.fromEntries(pairs.filter((pair): pair is readonly [string, string[]] => pair !== null)))
    })
    return () => { cancelled = true }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key])
  return options
}
