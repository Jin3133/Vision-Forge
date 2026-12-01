import { useEffect, useRef, useState } from 'react'

const EMPTY = { revision: 0, draft: null, versions: [], savedModels: [] }
const URL = '/api/v1/canvases/workspace'
const fingerprint = (nodes, edges, datasetVersion) => JSON.stringify({
  nodes: nodes.map(({ selected, dragging, measured, resizing, ...node }) => node),
  edges: edges.map(({ selected, ...edge }) => edge), datasetVersion,
})

export function useAutosave({ nodes, edges, datasetVersion, username, token, onRestore, onSave, intervalMs = 1500 }) {
  const [status, setStatus] = useState('idle')
  const [error, setError] = useState('')
  const [ready, setReady] = useState(false)
  const [workspace, setWorkspace] = useState(EMPTY)
  const state = useRef(EMPTY)
  const busy = useRef(false)
  const alive = useRef(true)
  const lastFp = useRef('')
  const recovery = useRef(null)
  const callbacks = useRef({ onRestore, onSave })
  callbacks.current = { onRestore, onSave }
  const cacheKey = `vf_canvas_workspace:${username}`
  const headers = { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` }
  const request = async (method, body) => {
    const response = await fetch(URL, { method, headers, ...(body ? { body: JSON.stringify(body) } : {}) })
    const data = await response.json()
    if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : '画布保存失败，请重试')
    return data
  }
  const cache = (value, pending = false) => {
    try { localStorage.setItem(cacheKey, JSON.stringify({ ...value, pending })) } catch { /* 云端保存不依赖缓存容量 */ }
  }

  useEffect(() => {
    alive.current = true
    let cancelled = false
    if (!username || !token) return
    request('GET').then(data => {
      if (cancelled) return
      let cached
      try { cached = JSON.parse(localStorage.getItem(cacheKey) || 'null') } catch {}
      let restored = data
      if (cached?.pending && cached.revision === data.revision) {
        restored = { ...data, draft: cached.draft }
      } else if (cached?.pending) {
        // 保留离线编辑副本，不把未知的新旧顺序转换成覆盖写入。
        recovery.current = cached
        try { localStorage.setItem(`${cacheKey}:recovery`, JSON.stringify(cached)) } catch {}
        setError('云端已有更新，已加载云端画布；本机未同步副本已保留，可下载备份。')
      }
      state.current = restored
      setWorkspace(restored)
      callbacks.current.onRestore?.(restored.draft)
      lastFp.current = data.draft ? fingerprint(data.draft.nodes, data.draft.edges, data.draft.datasetVersion) : fingerprint([], [], 'dsv_builtin_cifar10')
      setReady(true)
    }).catch(() => {
      if (!cancelled) setError('无法读取账号画布，请检查网络后重新加载页面。为避免覆盖已有内容，暂不开放编辑。')
    })
    return () => { cancelled = true; alive.current = false }
  }, [username, token])

  const commit = async (next) => {
    if (!ready || busy.current) return false
    busy.current = true
    setStatus('saving')
    try {
      const result = await request('PUT', next)
      // 保存期间仍可能继续编辑，或已经离开页面。更新缓存基线时保留较新的本机草稿。
      let pending
      try { pending = JSON.parse(localStorage.getItem(cacheKey) || 'null') } catch {}
      const newerLocal = pending?.pending && pending.revision === next.revision && pending.draft &&
        fingerprint(pending.draft.nodes, pending.draft.edges, pending.draft.datasetVersion) !==
        fingerprint(result.draft?.nodes || [], result.draft?.edges || [], result.draft?.datasetVersion || 'dsv_builtin_cifar10')
      cache(newerLocal ? { ...result, draft: pending.draft } : result, Boolean(newerLocal))
      if (!alive.current) return false
      state.current = result
      setWorkspace(result)
      setError('')
      setStatus('saved')
      return true
    } catch (e) {
      if (alive.current) { setStatus('error'); setError(e.message) }
      return false
    } finally { busy.current = false }
  }
  const record = (reason) => ({
    id: globalThis.crypto?.randomUUID?.() || `canvas-${Date.now()}-${Math.random().toString(36).slice(2)}`, savedAt: new Date().toISOString(), reason,
    nodes, edges, nodeCount: nodes.length, edgeCount: edges.length, datasetVersion,
  })
  const saveNow = async (reason = 'manual') => {
    if (!ready || busy.current) return false
    const fp = fingerprint(nodes, edges, datasetVersion)
    if (reason === 'auto' && fp === lastFp.current) return true
    const draft = record(reason)
    cache({ ...state.current, draft }, true)
    const ok = await commit({ ...state.current, draft, versions: [draft, ...state.current.versions].slice(0, 20) })
    if (ok) { lastFp.current = fp; callbacks.current.onSave?.(draft) }
    return ok
  }
  const latestSave = useRef(saveNow)
  latestSave.current = saveNow
  useEffect(() => {
    if (!ready) return
    if (fingerprint(nodes, edges, datasetVersion) === lastFp.current) return
    cache({ ...state.current, draft: record('auto') }, true)
    const timer = setTimeout(() => latestSave.current('auto'), intervalMs)
    return () => clearTimeout(timer)
  }, [nodes, edges, datasetVersion, ready, intervalMs, workspace.revision])
  // 恢复网络时重试本页尚未保存的编辑。
  useEffect(() => {
    const retry = () => latestSave.current('auto')
    window.addEventListener('online', retry)
    return () => window.removeEventListener('online', retry)
  }, [])

  const saveNamed = async () => {
    const draft = { ...record('manual'), name: `画布_${state.current.savedModels.length + 1}` }
    const ok = await commit({ ...state.current, draft, versions: [draft, ...state.current.versions].slice(0, 20), savedModels: [...state.current.savedModels, draft] })
    if (ok) lastFp.current = fingerprint(nodes, edges, datasetVersion)
    return ok
  }
  const downloadBackup = () => {
    const value = recovery.current || { ...state.current, draft: record('manual') }
    const url = globalThis.URL.createObjectURL(new Blob([JSON.stringify(value, null, 2)], { type: 'application/json' }))
    const a = document.createElement('a')
    a.href = url; a.download = '画布备份.json'; a.click()
    setTimeout(() => globalThis.URL.revokeObjectURL(url), 1000)
  }
  return {
    downloadBackup, ready, error, status, lastSavedAt: workspace.draft?.savedAt,
    versions: workspace.versions, savedModels: workspace.savedModels, saveNow, saveNamed,
    restoreVersion: id => workspace.versions.find(v => v.id === id),
    removeVersion: id => commit({ ...state.current, versions: state.current.versions.filter(v => v.id !== id) }),
    removeSaved: id => commit({ ...state.current, savedModels: state.current.savedModels.filter(v => v.id !== id) }),
  }
}
