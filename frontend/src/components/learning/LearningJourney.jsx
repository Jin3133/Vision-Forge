import React, { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { useAuth } from '../../AuthContext.jsx'
import './learning-journey.css'

const stageLabels = { explain: '理解概念', practice: '练习判断', remediate: '换个例子补学', feedback: '回顾反馈', completed: '阶段小结' }
const headersFor = token => ({ 'Content-Type': 'application/json', Authorization: `Bearer ${token}` })
async function read(response) {
  const data = await response.json()
  if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : '请求未完成，请稍后重试')
  return data
}

export function JourneyHistory({ currentSession, onResume, refresh = 0 }) {
  const { token } = useAuth()
  const navigate = useNavigate()
  const [items, setItems] = useState([])
  const [error, setError] = useState('')
  useEffect(() => {
    let cancelled = false
    fetch('/api/learning-journeys', { headers: headersFor(token) }).then(read).then(data => {
      if (!cancelled) { setItems(data.journeys || []); setError('') }
    }).catch(() => { if (!cancelled) setError('学习记录暂时无法加载') })
    return () => { cancelled = true }
  }, [token, refresh, currentSession])
  const recent = items.filter(item => item.session_id !== currentSession).slice(0, 5)
  if (!recent.length && !error) return null
  return <section className="journey-history" aria-label="最近分步学习">
    <strong>接着上次学</strong>
    {error && <p role="alert">{error}</p>}
    {recent.map(item => <button key={item.session_id} onClick={() => onResume ? onResume(item) : navigate(`/?learn=${encodeURIComponent(item.session_id)}`)}>
      <span>{item.title}</span><small>{item.stage === 'completed' ? '已完成 · 查看小结' : `${item.paused ? '已暂停 · ' : ''}第 ${item.index + 1}/${item.total} 步 · ${stageLabels[item.stage]}`}</small>
    </button>)}
  </section>
}

export default function LearningJourney({ sessionId, suggestedGoal, onChange, onAsk, onNew, onResume, disabled, hideStarter = false }) {
  const { token } = useAuth()
  const navigate = useNavigate()
  const [journey, setJourney] = useState(null)
  const [goal, setGoal] = useState('')
  const [choice, setChoice] = useState(null)
  const [busy, setBusy] = useState(false)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [loadFailed, setLoadFailed] = useState(false)
  const requestVersion = useRef(0)
  const base = `/api/learning-journeys/${encodeURIComponent(sessionId)}`
  const accept = data => { setJourney(data.journey); onChange(data.journey); setChoice(null) }
  const reload = async () => {
    const version = ++requestVersion.current
    setLoading(true); setError(''); setLoadFailed(false)
    try {
      const data = await fetch(base, { headers: headersFor(token) }).then(read)
      if (version === requestVersion.current) accept(data)
    } catch (e) { if (version === requestVersion.current) { setError(e.message); setLoadFailed(true) } }
    finally { if (version === requestVersion.current) setLoading(false) }
  }
  useEffect(() => {
    onChange(null)
    setJourney(null); setBusy(false); setGoal('')
    reload()
    return () => { requestVersion.current += 1 }
  }, [sessionId, token])
  const post = async (suffix, payload) => {
    if (busy || disabled) return
    const version = ++requestVersion.current
    setBusy(true); setError('')
    try {
      const data = await fetch(`${base}/${suffix}`, { method: 'POST', headers: headersFor(token), body: JSON.stringify(payload) }).then(read)
      if (version === requestVersion.current) accept(data)
    } catch (e) { if (version === requestVersion.current) setError(e.message) }
    finally { if (version === requestVersion.current) setBusy(false) }
  }
  const action = (type, extra = {}) => post('action', { action: type, revision: journey.revision, ...extra })
  const downloadSummary = () => {
    const lines = [`# ${journey.title}`, '', `目标：${journey.goal}`, '', ...journey.summary.observations.map(item => `- ${item.concept}：${item.result}（${item.attempts} 次作答）`), '', journey.summary.boundary, '', `下一步：${journey.summary.next_step}`]
    const url = URL.createObjectURL(new Blob([lines.join('\n')], { type: 'text/markdown;charset=utf-8' }))
    const link = document.createElement('a'); link.href = url; link.download = '学习小结.md'; link.click()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
  }
  const blocked = busy || disabled
  // 首页以开放情景对话为默认入口；已有微课仍然可以恢复和继续。
  if (!loading && !journey && hideStarter && !error) {
    return <JourneyHistory currentSession={sessionId} onResume={onResume} />
  }
  return <section className="learning-journey" aria-label="分步学习">
    <div className="journey-eyebrow">一步一步学 · 用实际作答检查理解</div>
    {error && <div role="alert" className="journey-error">{error} <button onClick={reload} disabled={busy}>重新读取进度</button></div>}
    {loading ? <p role="status">正在恢复学习步骤…</p> : !journey ? <>
      <h3>这次，你想弄懂什么？</h3>
      <p>把一个问题拆成三步：先讲解，再练习；答错时换个例子补学，最后留下可回看的小结。</p>
      <label htmlFor="journey-goal">本次学习目标</label>
      <textarea id="journey-goal" value={goal} maxLength={300} onChange={e => setGoal(e.target.value)} placeholder={suggestedGoal || '例如：为什么训练集准确率很高，验证集却很低？'} rows={2} disabled={blocked} />
      <div className="journey-actions">
        <button className="primary" disabled={blocked || (goal || suggestedGoal || '').trim().length < 2 || loadFailed} onClick={() => post('start', { goal: (goal || suggestedGoal).trim(), source: 'ai' })}>围绕这个目标开始学习</button>
        <button disabled={blocked || loadFailed} onClick={() => post('start', { goal: '根据输出需求区分分类、检测与分割', source: 'curated' })}>先体验：如何选择视觉任务</button>
      </div>
      <small>自定义目标由 AI 编写并审核；体验微课使用预先编写的教学内容。两者都不要求训练模型。</small>
      <JourneyHistory currentSession={sessionId} onResume={onResume} />
    </> : <>
      <h3>{journey.title}</h3>
      <p>{journey.goal}</p>
      <ol className="journey-steps" aria-label="本次学习步骤">
        {journey.steps.map((title, i) => <li key={i} aria-current={i === journey.index && journey.stage !== 'completed' ? 'step' : undefined} className={i < journey.completed_steps ? 'done' : i === journey.index ? 'current' : ''}>
          <span>{i < journey.completed_steps ? '✓' : i + 1}</span>{title}
        </li>)}
      </ol>
      <div className="journey-meta">{journey.source === 'curated' ? '内置教学微课' : 'AI 生成 · 已通过内容审核'} · {journey.stage === 'completed' ? '本次练习已完成' : `第 ${journey.index + 1}/${journey.total} 步 · ${stageLabels[journey.stage]}`}</div>
      {journey.paused ? <div className="journey-feedback">
        <h4>已停在这里，下次接着学</h4><p>讲解位置和已提交答案已保存，不需要重新开始。</p>
        <button className="primary" disabled={blocked} onClick={() => action('resume')}>继续学习</button>
      </div> : journey.stage === 'completed' ? <>
        <h4>本阶段小结</h4>
        <ul>{journey.summary.observations.map(item => <li key={item.concept}><strong>{item.concept}</strong>：{item.result} · {item.attempts} 次作答</li>)}</ul>
        <p>{journey.summary.boundary}</p>
        <p><strong>接下来可以：</strong>{journey.summary.next_step}</p>
        <div className="journey-actions">
          <button onClick={downloadSummary}>下载学习小结</button>
          <button disabled={blocked} onClick={() => onAsk(`我完成了「${journey.title}」的练习。请换一个新场景，让我说明选择理由，先不要公布答案。`)}>换个场景继续思考</button>
          <button disabled={blocked} onClick={() => navigate(`/canvas?session=${encodeURIComponent(sessionId)}`)}>可选：进入模型工坊</button>
          <button disabled={blocked} onClick={onNew}>开始新目标</button>
        </div>
      </> : <>
        {journey.stage === 'explain' && <>
          <h4>{journey.unit.title}</h4><div className="chat-markdown"><ReactMarkdown remarkPlugins={[remarkGfm]}>{journey.unit.explanation}</ReactMarkdown></div>
          <button className="primary" disabled={blocked} onClick={() => action('advance')}>用一道题检验理解</button>
        </>}
        {journey.stage === 'practice' && <>
          <h4>{journey.unit.question}</h4>
          <fieldset className="journey-options" disabled={blocked}><legend>选择最符合需求的一项</legend>
            {journey.unit.options.map((option, i) => <label key={i} className={choice === i ? 'selected' : ''}>
              <input type="radio" name={`journey-choice-${sessionId}`} checked={choice === i} onChange={() => setChoice(i)} />{option}
            </label>)}
          </fieldset>
          <button className="primary" disabled={blocked || choice === null} onClick={() => action('answer', { choice })}>提交判断</button>
          <details><summary>回看本步讲解</summary><p>{journey.unit.explanation}</p></details>
        </>}
        {journey.feedback && <div className={`journey-feedback ${journey.feedback.correct ? 'correct' : ''}`}>
          <h4>{journey.feedback.correct ? (journey.feedback.after_feedback ? '补学后的判断正确' : '这次判断正确') : '先停一下，换个角度看'}</h4>
          <p>你的选择：{journey.unit.options[journey.feedback.choice]}</p><p>{journey.feedback.rationale}</p>
          {journey.feedback.remediation && <><strong>补学例子</strong><p>{journey.feedback.remediation}</p></>}
          <button className="primary" disabled={blocked} onClick={() => action('advance')}>{journey.stage === 'remediate' ? '看过例子，再判断一次' : journey.index + 1 === journey.total ? '形成阶段小结' : '继续下一步'}</button>
        </div>}
        <div className="journey-actions secondary">
          <button disabled={blocked} onClick={() => onAsk(`我正在学习「${journey.unit.concept}」，请换一个更直观的例子解释，先不要直接公布练习答案。`)}>仍有疑问，问导师</button>
          <button disabled={blocked} onClick={() => action('pause')}>保存进度，先学到这里</button>
        </div>
      </>}
    </>}
    {busy && <p role="status">{journey ? '正在保存这一步…' : '正在编写与审核三步微课，请稍候…'}</p>}
  </section>
}
