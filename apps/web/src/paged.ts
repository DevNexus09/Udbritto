import { useCallback, useRef, useState } from 'react'
import { ApiError, type Page } from './api/client'

// A cursor-paged list (API `{items, next_cursor}`): `reload()` fetches the first page and
// `more()` appends the next one. `load` must be stable (e.g. `api.browse`). Only the latest
// fetch lands, so switching a filter mid-request can't show the old filter's rows.
export function usePaged<T>(load: (cursor?: string | null) => Promise<Page<T>>) {
  const [items, setItems] = useState<T[] | null>(null)
  const [cursor, setCursor] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const latest = useRef(0)
  const fetchPage = useCallback(
    async (from: string | null) => {
      const n = ++latest.current
      try {
        const page = await load(from)
        if (n !== latest.current) return
        setItems((prev) => (from && prev ? [...prev, ...page.items] : page.items))
        setCursor(page.next_cursor)
        setError(null)
      } catch (e) {
        if (n !== latest.current) return
        setError(e instanceof ApiError ? e.code : 'unknown')
      }
    },
    [load],
  )
  const reload = useCallback(() => fetchPage(null), [fetchPage])
  const more = useCallback(() => fetchPage(cursor), [fetchPage, cursor])
  return { items, setItems, error, reload, more, hasMore: cursor !== null }
}
