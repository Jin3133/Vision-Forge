import { useMemo, useState } from 'react'

export function CodeExportDrawer({ open, project, onClose }) {
  const names = useMemo(() => Object.keys(project?.files || {}), [project])
  const [selected, setSelected] = useState('train.py')
  if (!open || !project) return null
  const active = names.includes(selected) ? selected : names[0]
  const download = (name) => {
    const blob = new Blob([project.files[name]], { type: name.endsWith('.ipynb') || name.endsWith('.json') ? 'application/json' : 'text/plain;charset=utf-8' })
    const url = URL.createObjectURL(blob)
    const anchor = document.createElement('a')
    anchor.href = url
    anchor.download = name
    anchor.click()
    URL.revokeObjectURL(url)
  }
  return <>
    <div onClick={onClose} style={{ position: 'fixed', inset: 0, background: 'rgba(15,23,42,.28)', zIndex: 2100 }} />
    <div style={{ position: 'fixed', inset: '5vh 4vw', zIndex: 2110, background: '#fff', borderRadius: 16, boxShadow: '0 24px 80px rgba(15,23,42,.3)', display: 'flex', flexDirection: 'column', overflow: 'hidden' }}>
      <div style={{ padding: '13px 16px', borderBottom: '1px solid #e2e8f0', display: 'flex', alignItems: 'center', gap: 10 }}>
        <strong style={{ color: '#0f172a' }}>🧑‍💻 PyTorch 教学工程</strong>
        <span style={{ fontSize: 11, color: '#64748b' }}>由通过校验的 ExperimentSpec 确定性生成</span>
        <button onClick={() => download('vision_forge_colab.ipynb')} style={{ marginLeft: 'auto', padding: '7px 11px', border: 0, borderRadius: 8, background: '#f59e0b', color: '#fff', cursor: 'pointer', fontWeight: 700 }}>下载 Colab</button>
        <button onClick={() => download(active)} style={{ padding: '7px 11px', border: 0, borderRadius: 8, background: '#2563eb', color: '#fff', cursor: 'pointer' }}>下载当前文件</button>
        <button onClick={onClose} style={{ border: 0, background: '#f1f5f9', borderRadius: 8, width: 30, height: 30, cursor: 'pointer' }}>×</button>
      </div>
      <div style={{ display: 'grid', gridTemplateColumns: '210px 1fr', minHeight: 0, flex: 1 }}>
        <div style={{ borderRight: '1px solid #e2e8f0', padding: 10, overflow: 'auto' }}>{names.map(name => <button key={name} onClick={() => setSelected(name)} style={{ width: '100%', textAlign: 'left', border: 0, borderRadius: 7, padding: '8px 9px', marginBottom: 4, cursor: 'pointer', background: active === name ? '#eff6ff' : 'transparent', color: active === name ? '#1d4ed8' : '#475569', fontSize: 12 }}>{name}</button>)}</div>
        <pre style={{ margin: 0, padding: 18, overflow: 'auto', background: '#0f172a', color: '#dbeafe', fontSize: 12, lineHeight: 1.65 }}><code>{project.files[active]}</code></pre>
      </div>
    </div>
  </>
}
