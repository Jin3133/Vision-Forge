import LearningJourney from '../components/learning/LearningJourney.jsx'
import { accountStorageKey } from '../accountStorage.js'
import React, { useState, useRef, useEffect, useMemo } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { RadarChart, PolarGrid, PolarAngleAxis, PolarRadiusAxis, Radar, ResponsiveContainer, RadialBarChart, RadialBar, AreaChart, Area } from 'recharts'
import { useLearn } from '../LearnContext.jsx'
import { useAuth } from '../AuthContext.jsx'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { streamResourcesFromLearning } from '../api.js'
import { findLatestConceptExplanation, findOriginalScenario } from '../utils/chatMessageContext.js'

export default function Home() {
  const { user, token } = useAuth()
  return <AccountHome key={`${user?.username}:${token}`} />
}

function AccountHome() {
  const learn = useLearn()
  const { user, token, initialized: authInitialized } = useAuth()
  const navigate = useNavigate()
  const [searchParams] = useSearchParams()
  const [journey, setJourney] = useState(null)

  /* ═══════════════ state ═══════════════ */
  const [messages, setMessagesRaw] = useState(() => {
    // 从 localStorage 恢复消息历史（按 session 隔离，切页面不丢失）
    const sid = searchParams.get('learn') || localStorage.getItem(accountStorageKey('vf_session_id', user?.username))
    if (sid) {
      const saved = localStorage.getItem(accountStorageKey(`vf_messages_${sid}`, user?.username))
      if (saved) {
        try { return JSON.parse(saved) } catch (_) {}
      }
    }
    return [{
      role: 'assistant',
      text: '你好！你可以直接描述一个想让计算机看懂的现实场景。你不需要先知道分类、检测或分割，我会先理解你的目标，再结合你的情况一步一步讲清楚。',
      agent: 'system',
      time: formatTime(new Date()),
    }]
  })

  // 封装 setMessages，每次更新自动同步到 localStorage + 更新对话索引
  const setMessages = (valOrFn) => {
    setMessagesRaw(prev => {
      const next = typeof valOrFn === 'function' ? valOrFn(prev) : valOrFn
      const sid = sessionIdRef.current
      try {
        localStorage.setItem(accountStorageKey(`vf_messages_${sid}`, user?.username), JSON.stringify(next))
        const list = getConversations()
        const existing = list.find(c => c.sessionId === sid)
        const title = existing?.title || (next.some(m => m.text?.includes('叶片照片中找出病斑'))
          ? '叶片病斑：认识视觉任务'
          : next.find(m => m.role === 'user')?.text.slice(0, 20) || '新对话')
        saveConversations([
          { sessionId: sid, title, createdAt: existing?.createdAt || new Date().toISOString(), messageCount: next.length },
          ...list.filter(c => c.sessionId !== sid),
        ])
      } catch (_) {}
      return next
    })
  }
  const sessionIdRef = useRef(null)
  const [input, setInput] = useState(() => {
    try {
      const pending = localStorage.getItem('vf_pending_scenario') || ''
      if (pending) localStorage.removeItem('vf_pending_scenario')
      return pending
    } catch (_) { return '' }
  })
  const [attachments, setAttachments] = useState([]) // { name, type, size, dataUrl }
  const [isTyping, setIsTyping] = useState(false)
  const [streamText, setStreamText] = useState('')
  const [currentAgent, setCurrentAgent] = useState(null)
  const [agentStage, setAgentStage] = useState(0)
  const [showHistory, setShowHistory] = useState(false)
  const [showQuickStart, setShowQuickStart] = useState(false)
  // 会话 ID 管理（支持开启新对话）
  const [sessionId, setSessionIdRaw] = useState(() => {
    const saved = searchParams.get('learn') || localStorage.getItem(accountStorageKey('vf_session_id', user?.username))
    if (saved) { localStorage.setItem(accountStorageKey('vf_session_id', user?.username), saved); return saved }
    return newSessionId()
  })
  if (!sessionIdRef.current) sessionIdRef.current = sessionId
  const [scenarioLearning, setScenarioLearning] = useState(null)
  const [scenarioLoading, setScenarioLoading] = useState(true)
  const [scenarioError, setScenarioError] = useState('')
  const [scenarioResources, setScenarioResources] = useState([])
  const [learningContext, setLearningContext] = useState(null)
  const [conversationList, setConversationList] = useState(() => getConversations())

  const authHeaders = token ? { Authorization: `Bearer ${token}` } : {}

  // 服务端是登录账号的对话真源；本地记录仅用于旧数据兼容和离线缓存。
  useEffect(() => {
    if (!authInitialized || !token) return
    let cancelled = false
    Promise.all([
      fetch('/api/conversations', { headers: authHeaders }),
      fetch(`/api/conversations/${encodeURIComponent(sessionId)}`, { headers: authHeaders }),
    ]).then(async ([listResponse, currentResponse]) => {
      if (listResponse.ok) {
        const data = await listResponse.json()
        const list = (data.conversations || []).map(item => ({
          sessionId: item.session_id,
          title: item.title,
          messageCount: item.message_count,
        }))
        if (!cancelled) {
          setConversationList(list)
          saveConversations(list)
        }
      }
      if ([401, 403, 404].includes(currentResponse.status) && !cancelled) {
        localStorage.removeItem(accountStorageKey(`vf_messages_${sessionId}`, user?.username))
        setMessagesRaw([])
        setLearningContext(null)
      }
      if (currentResponse.ok) {
        const data = await currentResponse.json()
        if (!cancelled && data.messages?.length) {
          const restored = data.messages.map(message => ({
            ...message,
            time: message.time || '',
          }))
          setMessagesRaw(restored)
          setConversationTitle(data.title || '历史对话')
          setLearningContext(data.learning_context || null)
          if (data.learner_profile) learn.replaceLearnerPortrait?.(data.learner_profile)
          try { localStorage.setItem(accountStorageKey(`vf_messages_${sessionId}`, user?.username), JSON.stringify(restored)) } catch (_) {}
        }
      }
    }).catch(() => {})
    return () => { cancelled = true }
  }, [authInitialized, token, sessionId])
  useEffect(() => {
    let cancelled = false
    setScenarioLoading(true)
    fetch(`/api/learning-sessions/${encodeURIComponent(sessionId)}`, { headers: authHeaders })
      .then(async response => {
        if (!response.ok) throw new Error(`HTTP ${response.status}`)
        return response.json()
      })
      .then(data => {
        if (!cancelled) {
          setScenarioLearning(data.learning || null)
          if (data.learning_context) setLearningContext(data.learning_context)
          setScenarioError('')
        }
      })
      .catch(() => { if (!cancelled) setScenarioError('学习进度暂时无法加载，请检查后端服务。') })
      .finally(() => { if (!cancelled) setScenarioLoading(false) })
    return () => { cancelled = true }
  }, [sessionId, token])
  useEffect(() => {
    if (!scenarioLearning?.scenario_id) {
      setScenarioResources([])
      return
    }
    let cancelled = false
    fetch(`/api/learning-sessions/${encodeURIComponent(sessionId)}/resources`, { headers: authHeaders })
      .then(async response => {
        if (!response.ok) throw new Error(`HTTP ${response.status}`)
        return response.json()
      })
      .then(data => { if (!cancelled) setScenarioResources(data.resources || []) })
      .catch(() => { if (!cancelled) setScenarioError('教学资源暂时无法加载，请稍后重试。') })
    return () => { cancelled = true }
  }, [sessionId, scenarioLearning?.scenario_id, token])
  function newSessionId() {
    const id = 'session_' + Date.now().toString(36) + '_' + Math.random().toString(36).slice(2, 8)
    localStorage.setItem(accountStorageKey('vf_session_id', user?.username), id)
    return id
  }

  // 对话索引管理
  function getConversations() {
    try { return JSON.parse(localStorage.getItem(accountStorageKey('vf_conversations', user?.username)) || '[]') } catch (_) { return [] }
  }
  function saveConversations(list) {
    try { localStorage.setItem(accountStorageKey('vf_conversations', user?.username), JSON.stringify(list)) } catch (_) {}
  }

  useEffect(() => {
    setConversationList(getConversations())
  }, [messages, sessionId])

  // 当前会话标题（取第一条用户消息的前 20 字）
  const [conversationTitle, setConversationTitle] = useState(() => {
    const list = getConversations()
    const cur = list.find(c => c.sessionId === sessionId)
    return cur?.title || '新对话'
  })
  const messagesEndRef = useRef(null)
  const historyRef = useRef(null)
  /* historyRef 现在挂在对话 Tab 顶部的"📜 历史"按钮上 */

  /* 注：源码阅读已迁移到模型工坊（详见 Canvas.jsx 的 SourceCodeDrawer），首页只剩对话，不再需要 Tab 切换 */

  /* 画像评估状态（保留原逻辑） */
  const [portraitStep, setPortraitStep] = useState(0)
  const [portraitAnswers, setPortraitAnswers] = useState([])
  const portraitQuestions = [
    '🎯 第1/6问：你对计算机视觉领域的整体了解程度如何？（初学者/有基础/较深入）',
    '🎯 第2/6问：你更偏好的学习方式是什么？（看视频/读论文/动手实践/听课）',
    '🎯 第3/6问：你在深度学习框架（PyTorch/TensorFlow）上的熟练度如何？',
    '🎯 第4/6问：你对注意力机制（Attention）的理解程度如何？',
    '🎯 第5/6问：你每周能投入多少小时进行模型相关的学习？',
    '🎯 第6/6问：你最希望掌握的技能是什么？（模型设计/调参优化/论文复现/工程部署）',
  ]

  /* 今日 PBL 学习任务（升级：可勾选 / 标阶段） */
  const [tasks, setTasks] = useState(() => {
    const saved = localStorage.getItem('vf_tasks')
    return saved ? JSON.parse(saved) : [
      { id: 1, text: '理解卷积运算原理', stage: '理论', done: true },
      { id: 2, text: '阅读 SAM 论文摘要', stage: '阅读', done: true },
      { id: 3, text: '搭建第一个 Encoder-Decoder', stage: '实践', done: false },
      { id: 4, text: '完成本周实验记录', stage: '复盘', done: false },
    ]
  })

  useEffect(() => {
    localStorage.setItem('vf_tasks', JSON.stringify(tasks))
  }, [tasks])

  const toggleTask = (id) => {
    setTasks(prev => prev.map(t => t.id === id ? { ...t, done: !t.done } : t))
  }

  /* 智能体配置 */
  const agents = [
    { id: 'architect', name: '架构引导', icon: '🏗️', color: '#3b82f6', desc: '引导模型设计' },
    { id: 'tutor', name: '算法教研', icon: '📖', color: '#10b981', desc: '讲解算法原理' },
    { id: 'generator', name: '资源生成', icon: '📝', color: '#f59e0b', desc: '生成学习资料' },
    { id: 'evaluator', name: '学情评估', icon: '📈', color: '#8b5cf6', desc: '评估学习效果' },
  ]

  /* 6 维画像（学习驾驶舱核心数据） */
  const portrait = useMemo(() => {
    const dims = learn.learnerPortrait?.dimensions || {}
    const colorMap = { '知识掌握': '#3b82f6', '代码能力': '#06b6d4', '认知风格': '#22c55e', '学习节奏': '#eab308', '兴趣程度': '#a855f7', '易错点': '#ef4444' }
    const iconMap = { '知识掌握': '📚', '代码能力': '💻', '认知风格': '🧠', '学习节奏': '⏱️', '兴趣程度': '⭐', '易错点': '⚠️' }
    return Object.entries(dims).map(([key, d]) => ({ key, value: d.value || 0, color: colorMap[key] || '#3b82f6', icon: iconMap[key] || '📊' }))
  }, [learn.learnerPortrait])
  const portraitAvg = Math.round(portrait.reduce((s, d) => s + d.value, 0) / Math.max(1, portrait.length))

  /* ═══════════════ Dashboard 数据（从 LearnContext 动态计算） ═══════════════ */
  const isNewUser = !learn.onboarded || !learn.goal
  const completedStages = learn.mainStages?.filter(s => s.done)?.length || 0
  const totalStages = isNewUser ? 0 : (learn.mainStages?.length || 4)
  const currentStage = learn.mainStages?.find(s => !s.done) || learn.mainStages?.[learn.mainStages?.length - 1] || {}

  /* 最近活动 */
  const recentActivities = useMemo(() => {
    if (isNewUser) return [{ time: '👋', text: '完成首启引导，选择你的学习目标', icon: '🚀', color: '#3b82f6' }]
    const acts = []
    if (learn.goal) acts.push({ time: '今日', text: `学习目标：${learn.goal === '自定义目标' ? (learn.customGoal || '自定义') : learn.goal}`, icon: '🎯', color: '#8b5cf6' })
    if (completedStages > 0) acts.push({ time: '进度', text: `已完成 ${completedStages}/${totalStages} 个学习阶段`, icon: '✅', color: '#10b981' })
    if (learn.weakTopics?.length > 0) acts.push({ time: '待攻克', text: `易错点：${learn.weakTopics[0]}`, icon: '⚠️', color: '#f59e0b' })
    return acts.length > 0 ? acts : [{ time: '💬', text: '在首页与 AI 导师对话开始学习', icon: '💬', color: '#8b5cf6' }]
  }, [isNewUser, learn.goal, learn.customGoal, completedStages, totalStages, learn.weakTopics])

  /* ① 今日学习数据 */
  const todayStats = useMemo(() => ({
    studyMinutes: isNewUser ? 0 : Math.round((learn.learningPace || 0) * 60 / 7),
    studyDays: isNewUser ? 0 : Math.max(1, completedStages),
    completedTasks: completedStages,
    totalTasks: totalStages || '—',
    points: isNewUser ? 0 : (learn.learnerPortrait?.overallScore || 0),
  }), [isNewUser, learn.learningPace, completedStages, totalStages, learn.learnerPortrait])

  /* ⑤ 继续学习 */
  const continueLearning = isNewUser
    ? { title: '欢迎来到 Vision-Forge', type: '新手引导', progress: 0, lastTime: '现在开始', from: '完成首启引导，解锁个性化学习路径' }
    : { title: currentStage.title || '继续学习', type: currentStage.agent || '学习任务', progress: totalStages > 0 ? Math.round((completedStages / totalStages) * 100) : 0, lastTime: '最近活跃', from: `阶段 ${(learn.currentStageIdx || 0) + 1} · ${learn.stage || ''}` }

  /* ② 最近学习（新用户不显示种子数据） */
  const recentLearnings = useMemo(() => {
    if (isNewUser) return []
    const entries = Object.entries(learn.knowledgeMap || {}).filter(([, v]) => v > 0).sort((a, b) => b[1] - a[1]).slice(0, 3)
    const colors = [{ color: '#3b82f6', bg: '#eff6ff', icon: '📖' }, { color: '#8b5cf6', bg: '#faf5ff', icon: '🎬' }, { color: '#10b981', bg: '#f0fdf4', icon: '📄' }]
    return entries.map(([name, val], i) => ({ id: i + 1, type: '知识点', title: `${name}（${val}%）`, meta: val >= 80 ? '已掌握' : '学习中', tag: val >= 80 ? '已掌握' : '学习中', color: colors[i].color, bg: colors[i].bg, icon: colors[i].icon }))
  }, [isNewUser, learn.knowledgeMap])

  /* ③ 最近实验 */
  const recentExperiments = useMemo(() => {
    if (isNewUser) return []
    const saved = (() => { try { return JSON.parse(localStorage.getItem('vf_canvas_snapshots') || '[]') } catch (_) { return [] } })()
    if (saved.length > 0) return saved.slice(0, 3).map((s, i) => ({ id: i + 1, name: s.label || `快照 ${i + 1}`, status: '已保存', score: null, accuracy: `${s.nodes || 0} 节点`, time: s.time || '', color: '#3b82f6', icon: '🧪' }))
    return [{ id: 1, name: '在模型工坊开始首次实验', status: '待开始', score: null, accuracy: '拖拽算子搭建模型', time: '新手指引', color: '#3b82f6', icon: '🧪' }]
  }, [isNewUser])

  /* ④ AI 推荐 */
  const aiRecommendations = useMemo(() => {
    if (isNewUser) return {
      task: { icon: '🎯', tag: '第一步', title: '完成首启引导', desc: '选择学习目标，AI 为你定制专属路径', cta: '去引导页', color: '#3b82f6', bg: '#eff6ff' },
      course: { icon: '🎬', tag: '推荐', title: '《SAM 入门到精通》P1', desc: '新手友好 · 从零理解视觉大模型', cta: '去学习', color: '#8b5cf6', bg: '#faf5ff' },
      resource: { icon: '📚', tag: '必读', title: '5 篇 CV 入门论文', desc: '为新学员精选的入门读物', cta: '去查看', color: '#ec4899', bg: '#fdf2f8' },
    }
    const recs = {}
    if (learn.weakTopics?.length > 0) recs.task = { icon: '🎯', tag: '巩固', title: `攻克：${learn.weakTopics[0]}`, desc: '基于学情分析推荐', cta: '去完成', color: '#3b82f6', bg: '#eff6ff' }
    else recs.task = { icon: '🎯', tag: '推荐', title: '在模型工坊搭建首个模型', desc: '拖拽算子，可视化构建', cta: '去完成', color: '#3b82f6', bg: '#eff6ff' }
    const lowK = Object.entries(learn.knowledgeMap || {}).filter(([, v]) => v > 0 && v < 40).sort((a, b) => a[1] - b[1])[0]
    recs.course = lowK ? { icon: '🎬', tag: '补强', title: `${lowK[0]}（${lowK[1]}%）`, desc: '知识掌握度分析推荐', cta: '去学习', color: '#8b5cf6', bg: '#faf5ff' } : { icon: '🎬', tag: '推荐', title: '《SAM 入门到精通》P3', desc: '模型微调实战', cta: '去学习', color: '#8b5cf6', bg: '#faf5ff' }
    recs.resource = learn.goal ? { icon: '📚', tag: '推荐', title: `${learn.goal} 拓展阅读`, desc: '精选论文与实操', cta: '去查看', color: '#ec4899', bg: '#fdf2f8' } : { icon: '📚', tag: '推荐', title: 'CV 必读论文合集', desc: '编辑精选', cta: '去查看', color: '#ec4899', bg: '#fdf2f8' }
    return recs
  }, [isNewUser, learn.weakTopics, learn.knowledgeMap, learn.goal])

  /* 本周进度 */
  const weekProgress = isNewUser ? 0 : (totalStages > 0 ? Math.round((completedStages / totalStages) * 100) : 0)

  /* 任务阶段 */
  const stages = [
    { id: 1, name: '正在分析学习需求', agentId: 'architect' },
    { id: 2, name: '正在检索源码 / 论文', agentId: 'tutor' },
    { id: 3, name: '正在生成讲义 / 路径', agentId: 'generator' },
    { id: 4, name: '正在评估学习效果', agentId: 'evaluator' },
  ]

  const historyList = learn.goal
    ? [{ id: 1, title: `学习目标：${learn.goal}`, date: new Date().toISOString().slice(0, 10) }]
    : [{ id: 1, title: '欢迎来到 Vision-Forge', date: new Date().toISOString().slice(0, 10) }]

  /* ═══════════════ helpers ═══════════════ */
  function formatTime(d) {
    return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`
  }

  const scrollToBottom = () => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' })
  }

  useEffect(() => { scrollToBottom() }, [messages, streamText])

  useEffect(() => {
    const handleClickOutside = (e) => {
      if (historyRef.current && !historyRef.current.contains(e.target)) {
        setShowHistory(false)
      }
    }
    document.addEventListener('mousedown', handleClickOutside)
    return () => document.removeEventListener('mousedown', handleClickOutside)
  }, [])

  /* 流式打字输出 */
  const typeMessage = (fullText, callback) => {
    let i = 0
    const interval = setInterval(() => {
      callback(fullText.slice(0, i + 1))
      i++
      if (i >= fullText.length) {
        clearInterval(interval)
        callback(null) // 表示结束
      }
    }, 15)
    return () => clearInterval(interval)
  }

  /* AI 输出按 GitHub 风格 Markdown 排版；用户消息保留原始换行。 */
  const renderMessageText = (text, role = 'assistant') => role === 'user'
    ? <span style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>{text}</span>
    : <div className="chat-markdown"><ReactMarkdown remarkPlugins={[remarkGfm]}>{text || ''}</ReactMarkdown></div>

  /* ═══════════════ 发送消息 ═══════════════ */
  const sendMessage = async (overrideText, targetSessionId) => {
    const text = overrideText !== undefined ? overrideText : input
    if (!text.trim() || isTyping) return
    const activeSessionId = targetSessionId || sessionId

    /* 画像评估流程 */
    if (portraitStep > 0) {
      const newAnswers = [...portraitAnswers, text.trim()]
      setPortraitAnswers(newAnswers)
      setMessages(prev => [...prev, { role: 'user', text, time: formatTime(new Date()) }])
      setInput('')

      if (portraitStep < 6) {
        const nextQ = portraitQuestions[portraitStep]
        setPortraitStep(portraitStep + 1)
        setIsTyping(true)
        setStreamText('')
        typeMessage(nextQ, (chunk) => {
          if (chunk === null) {
            setMessages(prev => [...prev, {
              role: 'assistant', text: nextQ, agent: 'evaluator',
              time: formatTime(new Date()),
            }])
            setStreamText('')
            setIsTyping(false)
          } else {
            setStreamText(chunk)
          }
        })
      } else {
        setPortraitStep(0)
        setPortraitAnswers([])
        // 交给服务端 Evaluator：综合问卷、公开对话、情景作答和画布证据。
        try {
          setIsTyping(true)
          setStreamText('Evaluator 正在结合问卷与学习证据更新画像…')
          const response = await fetch(`/api/learner-profile/${encodeURIComponent(activeSessionId)}/evaluate`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json', ...authHeaders },
            body: JSON.stringify({ answers: newAnswers }),
          })
          const data = await response.json().catch(() => ({}))
          if (!response.ok) throw new Error(data.detail || `HTTP ${response.status}`)
          const portraitData = data.profile
          learn.replaceLearnerPortrait?.(portraitData)
          const report = `✅ Evaluator 已更新学习画像：综合估计 ${portraitData.overallScore} 分。\n\n${portraitData.aiReview?.highlight || ''}\n\n下一步：${portraitData.aiReview?.next || '继续当前学习任务。'}\n\n这是一份带置信度的动态画像，会随新的作答和实践证据继续修正。`
          setMessages(prev => [...prev, {
            role: 'assistant', text: report, agent: 'evaluator',
            time: formatTime(new Date()),
          }])
          setStreamText('')
          setIsTyping(false)
          setInput('')
          return
        } catch (e) {
          console.warn('画像更新失败:', e)
          setMessages(prev => [...prev, {
            role: 'assistant', text: `画像更新失败：${e.message || 'Evaluator 暂时不可用，请稍后重试。'}`, agent: 'evaluator',
            time: formatTime(new Date()),
          }])
          setStreamText('')
          setIsTyping(false)
        }
      }
      return
    }

    setMessages(prev => [...prev, { role: 'user', text, time: formatTime(new Date()) }])
    setInput('')
    setIsTyping(true)
    setStreamText('')
    setAgentStage(1)

    // 发送对话请求（流式接收 SSE，逐段展示打字效果）
    ;(async () => {
      try {
        const asksForComparison = /(对比图|对照图|直观对比|对比材料|对照卡)/.test(text)
        if (asksForComparison) {
          const originalScenario = findOriginalScenario(messages)
          const nearbyConcept = findLatestConceptExplanation(messages)
          const comparisonTopic = /语义分割/.test(nearbyConcept)
            ? `${originalScenario}；重点对比“目标检测”和“语义分割”的输出差异`
            : (learningContext?.topic || originalScenario || '当前计算机视觉情景')
          const generated = await streamResourcesFromLearning({
            sessionId: activeSessionId,
            materialTypes: ['对照卡'],
            topic: comparisonTopic,
            focus: `${text}\n必须沿用学生原始情景；如果主题指定“目标检测”和“语义分割”，就只比较这两者，不得换成图像分类。相关概念线索：${nearbyConcept.slice(0, 500)}`,
          }, (event) => {
            if (event.event === 'stage' || event.event === 'revision') {
              setCurrentAgent(event.agent || null)
              setStreamText(event.message || '正在生成直观对比材料…')
            }
          })
          const material = generated?.materials?.[0]
          const final = material?.content || '对比材料已经生成，你可以到资源中心继续查看。'
          setMessages(prev => [...prev, {
            role: 'assistant', text: final, agent: 'generator',
            time: formatTime(new Date()), _materialId: material?.id,
          }])
          setAgentStage(0); setCurrentAgent(null); setStreamText(''); setIsTyping(false)
          return
        }

        const resp = await fetch('/api/chat', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', ...authHeaders },
          body: JSON.stringify({
            user_intent: text,
            session_id: activeSessionId,
            conversation_title: conversationTitle,
          }),
        })
        if (!resp.ok) throw new Error(`HTTP ${resp.status}`)

        const reader = resp.body.getReader()
        const decoder = new TextDecoder()
        let buf = ''
        let navEvent = null
        let contentAcc = ''

        while (true) {
          const { done, value } = await reader.read()
          if (done) break
          buf += decoder.decode(value, { stream: true })
          // 解析每个完整的 SSE 事件
          const events = buf.split('\n\n')
          buf = events.pop() || ''
          for (const evt of events) {
            const lines = evt.split('\n')
            for (const line of lines) {
              if (!line.startsWith('data: ')) continue
              let e
              try { e = JSON.parse(line.slice(6)) } catch { continue }
              {
                if (e.event === 'content') {
                  contentAcc += e.text
                  setStreamText(contentAcc)
                } else if (e.event === 'navigate') {
                  navEvent = e
                } else if (e.event === 'done') {
                  const data = e.data || {}
                  const final = contentAcc || data.evaluation_results?.tutor_response || ''
                  setLearningContext(data.learning_context || null)
                  setAgentStage(0); setCurrentAgent(null); setStreamText(''); setIsTyping(false)
                  setMessages(prev => [...prev, {
                    role: 'assistant', text: final, agent: 'system', time: formatTime(new Date()),
                    ...(navEvent?.target === 'canvas' ? { _canvasGuide: true, _sessionId: data.session_id || activeSessionId } : {}),
                  }])
                  return
                } else if (e.event === 'error') {
                  throw new Error(e.message || '智能体执行失败')
                }
              }
            }
          }
        }
        throw new Error('回复连接已中断，请重新发送问题。已保存的练习进度不受影响。')
      } catch (err) {
        setAgentStage(0); setCurrentAgent(null); setStreamText(''); setIsTyping(false)
        setMessages(prev => [...prev, {
          role: 'assistant',
          text: `❌ 这次没有生成可用结果：${err.message}\n\n你可以调整要求后重试；这条错误不会进入后续教学内容。`,
          agent: 'system', kind: 'error', status: 'failed', errorMessage: err.message,
          time: formatTime(new Date()),
        }])
      }
    })()
  }

  /* 生成画像评估报告 */
  const generatePortraitReport = (answers) => {
    return `📈 【学情评估智能体】画像评估报告\n\n基于你的6轮回答，为你生成专属学习画像：\n\n🎯 **学习风格**：${answers[1]?.includes('实践') ? '实践驱动型' : '理论驱动型'}\n📊 **基础水平**：${answers[0]?.includes('深入') ? '进阶' : answers[0]?.includes('基础') ? '中等' : '入门'}\n💻 **代码能力**：${answers[2]?.includes('熟练') ? '熟练' : '待提升'}\n🧠 **核心概念**：${answers[3]?.includes('深入') ? '掌握良好' : '需加强'}\n⏰ **投入时间**：${answers[4]}\n🌟 **目标技能**：${answers[5]}\n\n**个性化建议**：\n1. 推荐从 ${answers[0]?.includes('初学者') ? '理论基础' : '源码阅读'} 开始\n2. 每周保持 ${answers[4]?.match(/\d+/)?.[0] || '5'}h 学习节奏\n3. 重点加强 ${answers[3]?.includes('注意力') ? '注意力机制' : '框架使用'} 练习\n\n已为你生成专属学习方案，可前往「资源中心」查看！`
  }

  /* 加载历史对话 */
  const loadHistory = async (conv) => {
    if (isTyping || scenarioLoading) return
    try {
      let msgs = null
      let restoredContext = null
      if (token) {
        const response = await fetch(`/api/conversations/${encodeURIComponent(conv.sessionId)}`, { headers: authHeaders })
        if ([401, 403, 404].includes(response.status)) throw new Error('对话不存在或无访问权限')
        if (response.ok) {
          const data = await response.json()
          msgs = data.messages
          restoredContext = data.learning_context || null
        }
      }
      if (!msgs) {
        const saved = localStorage.getItem(accountStorageKey(`vf_messages_${conv.sessionId}`, user?.username))
        if (saved) msgs = JSON.parse(saved)
      }
      if (!msgs) throw new Error('conversation not found')
      setMessagesRaw(msgs)
      setLearningContext(restoredContext)
      localStorage.setItem(accountStorageKey('vf_session_id', user?.username), conv.sessionId)
      sessionIdRef.current = conv.sessionId
      setSessionIdRaw(conv.sessionId)
      navigate(`/?learn=${encodeURIComponent(conv.sessionId)}`, { replace: true })
      setScenarioLearning(null)
      setScenarioError('')
      setConversationTitle(conv.title || '历史对话')
    } catch (_) {
      setMessagesRaw([
        { role: 'assistant', text: '无法加载该对话记录', time: formatTime(new Date()), agent: 'system' }
      ])
    }
    setShowHistory(false)
  }

  const startNewConversation = () => {
    if (isTyping || scenarioLoading) return
    const sid = newSessionId()
    sessionIdRef.current = sid
    setSessionIdRaw(sid)
    setMessagesRaw([])
    setConversationTitle('新对话')
    navigate(`/?learn=${encodeURIComponent(sid)}`, { replace: true })
    setShowHistory(false)
    setInput('')
    setScenarioLearning(null)
    setScenarioError('')
    setLearningContext(null)
  }

  const startLeafScenario = async () => {
    if (scenarioLoading || isTyping) return
    const previousSid = sessionId
    const sid = newSessionId()
    setScenarioLoading(true)
    setScenarioError('')
    try {
      const response = await fetch(`/api/learning-sessions/${encodeURIComponent(sid)}/start`, {
        method: 'POST', headers: { 'Content-Type': 'application/json', ...authHeaders },
        body: JSON.stringify({ scenario_id: 'leaf_lesion' }),
      })
      if (!response.ok) throw new Error(`HTTP ${response.status}`)
      const data = await response.json()
      sessionIdRef.current = sid
      setSessionIdRaw(sid)
      setMessagesRaw([])
      setConversationTitle('叶片病斑：认识视觉任务')
      setScenarioLearning(data.learning)
      setLearningContext(data.learning_context || null)
      sendMessage('我想从叶片照片中找出病斑的具体区域。请从最基础的概念开始带我理解，不要求我先训练模型。', sid)
    } catch (_) {
      localStorage.setItem(accountStorageKey('vf_session_id', user?.username), previousSid)
      setScenarioError('学习情景启动失败，请确认后端服务可用。')
    } finally { setScenarioLoading(false) }
  }

  const answerLeafCheck = async (choice) => {
    if (scenarioLoading || isTyping) return
    const labels = { classification: '分类', detection: '目标检测', segmentation: '分割' }
    setScenarioLoading(true)
    setScenarioError('')
    try {
      const response = await fetch(`/api/learning-sessions/${encodeURIComponent(sessionId)}/answer`, {
        method: 'POST', headers: { 'Content-Type': 'application/json', ...authHeaders },
        body: JSON.stringify({ choice }),
      })
      if (!response.ok) throw new Error(`HTTP ${response.status}`)
      const data = await response.json()
      setScenarioLearning(data.learning)
      setLearningContext(data.learning_context || null)
      sendMessage(`我选择「${labels[choice]}」。请结合叶片病斑这个情景解释我的判断，再给我一个适合继续思考的小问题。`)
    } catch (_) { setScenarioError('判断结果保存失败，请重试。') }
    finally { setScenarioLoading(false) }
  }

  const openScenarioResource = async (resourceId) => {
    if (scenarioLoading || isTyping) return
    setScenarioLoading(true)
    setScenarioError('')
    try {
      const response = await fetch(`/api/learning-sessions/${encodeURIComponent(sessionId)}/resources/${resourceId}/open`, { method: 'POST', headers: authHeaders })
      if (!response.ok) throw new Error(`HTTP ${response.status}`)
      const data = await response.json()
      setScenarioLearning(data.learning)
      setLearningContext(data.learning_context || null)
    } catch (_) { setScenarioError('打开教学资源失败，请重试。') }
    finally { setScenarioLoading(false) }
  }

  const answerFollowupPractice = async (choice) => {
    if (scenarioLoading || isTyping) return
    setScenarioLoading(true)
    setScenarioError('')
    try {
      const response = await fetch(`/api/learning-sessions/${encodeURIComponent(sessionId)}/resources/followup_practice/answer`, {
        method: 'POST', headers: { 'Content-Type': 'application/json', ...authHeaders }, body: JSON.stringify({ choice }),
      })
      if (!response.ok) throw new Error(`HTTP ${response.status}`)
      const data = await response.json()
      setScenarioLearning(data.learning)
      setLearningContext(data.learning_context || null)
    } catch (_) { setScenarioError('练习答案保存失败，请重试。') }
    finally { setScenarioLoading(false) }
  }

  /* 开始画像评估 */
  const startPortraitEval = () => {
    setPortraitStep(1)
    setPortraitAnswers([])
    setIsTyping(true)
    setStreamText('')
    const firstQ = portraitQuestions[0]
    typeMessage(firstQ, (chunk) => {
      if (chunk === null) {
        setMessages(prev => [...prev, {
          role: 'assistant', text: firstQ, agent: 'evaluator',
          time: formatTime(new Date()),
        }])
        setStreamText('')
        setIsTyping(false)
      } else {
        setStreamText(chunk)
      }
    })
  }

  const quickQuestions = [
    '请先帮我理清这个场景需要计算机看懂什么，一次只问我一个问题。',
    '我还不了解分类、检测和分割，请结合我的场景用大白话解释。',
    '请为当前最难理解的地方生成一个直观的对比材料。',
    '如果有必要，请告诉我可以通过什么小实验观察这个概念。',
  ]

  /* 开放情景示例：只提供灵感，不预先指定专业任务。 */
  const demoScenarios = [
    { icon: '🍎', name: '水果是否腐坏', tag: '生活', color: '#ef4444', bg: '#fef2f2', prompt: '我想通过照片判断水果是不是坏了。' },
    { icon: '🦺', name: '安全帽识别', tag: '安全', color: '#f59e0b', bg: '#fffbeb', prompt: '我想从施工现场的画面里找出没有戴安全帽的人。' },
    { icon: '🌿', name: '叶片病斑', tag: '农业', color: '#10b981', bg: '#f0fdf4', prompt: '我想从叶片照片中找出病斑的具体区域。' },
    { icon: '🚗', name: '停车场车辆', tag: '交通', color: '#3b82f6', bg: '#eff6ff', prompt: '我想统计停车场画面里有多少辆车，并知道它们的位置。' },
  ]

  /* 主线任务面板：单行紧凑进度条（信息密度+高度平衡） */
  const MainStages = () => {
    const total = learn.mainStages.length || 1
    const doneCount = learn.mainStages.filter(s => s.done).length
    const progress = Math.round((doneCount / total) * 100)
    const cur = learn.mainStages[learn.currentStageIdx]
    const next = learn.mainStages[learn.currentStageIdx + 1]
    const goalShort = learn.goal === '自定义目标'
      ? (learn.customGoal || '自定义')
      : (learn.goal || '尚未选择')
    return (
      <div style={{
        background: 'linear-gradient(90deg, #eff6ff 0%, #f5f3ff 50%, #fef3f8 100%)',
        border: '1px solid #c7d2fe', borderRadius: 10, padding: '6px 12px',
        display: 'flex', alignItems: 'center', gap: 12,
      }}>
        {/* 左侧：图标 + 目标 + 阶段进度 */}
        <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexShrink: 0, minWidth: 0 }}>
          <span style={{ fontSize: 15 }}>🧭</span>
          <div style={{ minWidth: 0 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
              <span style={{
                fontSize: 11, fontWeight: 700, color: '#1e293b',
                whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis',
                maxWidth: 160,
              }} title={goalShort}>
                🎯 {goalShort}
              </span>
              <span style={{
                fontSize: 10, padding: '1px 6px', borderRadius: 4,
                background: '#3b82f6', color: '#fff', fontWeight: 700, flexShrink: 0,
              }}>{progress}%</span>
            </div>
            <div style={{ fontSize: 10, color: '#475569', marginTop: 1 }}>
              {cur
                ? <>阶段 <strong>{learn.currentStageIdx + 1}</strong> · {cur.title}</>
                : <>全部完成 🎉</>}
            </div>
          </div>
        </div>

        {/* 中间：5 个圆点 + 连接线（更醒目） */}
        <div style={{ flex: 1, display: 'flex', alignItems: 'center', position: 'relative', minWidth: 0, padding: '0 4px' }}>
          {/* 进度条背景 */}
          <div style={{
            position: 'absolute', left: 4, right: 4, top: '50%',
            height: 4, background: '#e2e8f0', borderRadius: 3, transform: 'translateY(-50%)',
          }} />
          {/* 已完成部分（更粗更亮） */}
          <div style={{
            position: 'absolute', left: 4, top: '50%',
            width: `calc(${progress}% - 8px)`, maxWidth: 'calc(100% - 8px)',
            height: 4,
            background: 'linear-gradient(90deg, #3b82f6 0%, #6366f1 50%, #8b5cf6 100%)',
            borderRadius: 3, transform: 'translateY(-50%)',
            transition: 'width 0.5s ease',
            boxShadow: '0 0 8px rgba(99,102,241,0.4)',
          }} />
          {learn.mainStages.map((st, idx) => {
            const isDone = st.done
            const isCurrent = idx === learn.currentStageIdx && !isDone
            // 5 阶段对应跳转：理论→资源中心 / 源码（已并入工坊）→模型工坊 / 搭建→模型工坊 / 实验→实验记录 / 复盘→学习画像
            // 注：阶段 2「阅读关键源码」已迁移到模型工坊（点节点自动联动），点击阶段 2 也直接跳工坊
            const stageLinks = [
              '/resources?tab=recommend',     // 阶段1：理解基础概念 → 推荐资源讲义
              '/canvas?tab=workshop',         // 阶段2：阅读源码 + 搭建模型 → 模型工坊
              '/canvas?tab=record',           // 阶段3：完成实验记录 → 实验记录
              '/center?tab=portrait',         // 阶段4：项目实战复盘 → 学习画像（含学习路径时间线）
            ]
            const link = stageLinks[idx] || '/'
            const handleStageClick = (e) => {
              e.stopPropagation()
              window.location.hash = '#' + link
            }
            return (
              <div key={st.id} onClick={handleStageClick} style={{
                flex: 1, display: 'flex', alignItems: 'center', justifyContent: 'center',
                position: 'relative', zIndex: 1, cursor: 'pointer',
              }} title={`阶段${st.id} · ${st.title} — ${st.desc}（点击进入）`}>
                <div style={{
                  width: 16, height: 16, borderRadius: '50%',
                  background: isDone ? '#10b981' : isCurrent ? '#fff' : '#fff',
                  border: isCurrent ? '3px solid #6366f1' : isDone ? '3px solid #10b981' : '3px solid #cbd5e1',
                  display: 'flex', alignItems: 'center', justifyContent: 'center',
                  fontSize: 9, fontWeight: 700,
                  color: isDone ? '#fff' : isCurrent ? '#6366f1' : '#94a3b8',
                  boxShadow: isCurrent ? '0 0 0 4px rgba(99,102,241,0.18)' : 'none',
                  animation: isCurrent ? 'pulse 2s infinite' : 'none',
                }}>
                  {isDone ? '✓' : st.id}
                </div>
              </div>
            )
          })}
        </div>

        {/* 右侧：下一阶段提示 + 完成按钮 */}
        <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexShrink: 0 }}>
          {next ? (
            <span style={{
              fontSize: 10, color: '#94a3b8',
              padding: '4px 8px', borderRadius: 6, background: 'rgba(255,255,255,0.5)',
              whiteSpace: 'nowrap',
            }} title={next.desc}>
              下一站：<strong style={{ color: '#475569' }}>{next.title}</strong>
            </span>
          ) : null}
          {doneCount < learn.mainStages.length ? (
            <button
              onClick={() => learn.advanceStage()}
              style={{
                padding: '4px 10px', fontSize: 10, fontWeight: 700,
                background: '#3b82f6', color: '#fff',
                border: 'none', borderRadius: 6, cursor: 'pointer',
              }}
            >完成 →</button>
          ) : (
            <span style={{
              fontSize: 10, padding: '4px 8px', borderRadius: 6,
              background: '#f0fdf4', color: '#15803d', fontWeight: 700,
            }}>🎉 全部完成</span>
          )}
        </div>

      </div>
    )
  }

  /* 共享黑板面板（美化 JSON） */
  const Blackboard = () => {
    const lines = JSON.stringify(learn.blackboard, null, 2).split('\n')
    return (
      <div style={{
        position: 'absolute', top: 'calc(100% + 8px)', right: 0,
        width: 360, background: '#0f172a', color: '#e2e8f0',
        borderRadius: 12, padding: 14, fontSize: 11,
        fontFamily: '"JetBrains Mono", "Fira Code", "Consolas", monospace',
        boxShadow: '0 10px 40px rgba(0,0,0,0.3)', zIndex: 50,
      }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 }}>
          <span style={{ color: '#94a3b8', fontSize: 11 }}>📓 Task_State.json · 共享黑板</span>
          <span style={{
            fontSize: 9, padding: '2px 6px', borderRadius: 4,
            background: '#10b981', color: '#fff', fontWeight: 600,
          }}>实时</span>
        </div>
        <div style={{ lineHeight: 1.7 }}>
          {lines.map((line, i) => {
            const isKey = line.includes(':') && !line.trim().startsWith('[')
            const indent = (line.match(/^\s*/) || [''])[0].length
            return (
              <div key={i} style={{ paddingLeft: indent * 6 }}>
                <span style={{ color: isKey ? '#7dd3fc' : '#fbbf24' }}>
                  {line}
                </span>
              </div>
            )
          })}
        </div>
        <div style={{
          marginTop: 10, paddingTop: 10, borderTop: '1px solid #1e293b',
          fontSize: 10, color: '#64748b', lineHeight: 1.6,
        }}>
          💡 这就是 4 智能体共用的「中央状态机」：画像 / 资源 / 评估都围绕它在变化。
        </div>
      </div>
    )
  }

  /* ═══════════════ render ═══════════════ */
  return (
    <div className="vf-home" style={{ display: 'flex', flexDirection: 'column', gap: 12, height: 'calc(100vh - 96px)' }}>
      <div style={{ padding: '9px 14px', borderRadius: 12, background: '#ecfdf5', border: '1px solid #a7f3d0', color: '#065f46', fontSize: 13 }}>
        {scenarioLearning ? '🌿 正在学习：如何从叶片照片中找出病斑？' : `💬 ${learn.customGoal ? `当前情景：${learn.customGoal}` : '你想让计算机看懂什么？'}`}
        <span style={{ color: '#475569', marginLeft: 8 }}>先理解问题，再决定是否需要动手实践。</span>
      </div>

      {/* ── 中部：左对话区 + 右 Dashboard ── */}
      <div className="vf-home-columns" style={{ display: 'flex', gap: 12, flex: 1, minHeight: 0 }}>
        {/* ════ 左侧：对话大区（占主要空间） ════ */}
        <div style={{
          flex: 1, background: '#fff', borderRadius: 14, display: 'flex',
          flexDirection: 'column', overflow: 'hidden',
          boxShadow: '0 1px 3px rgba(0,0,0,0.05)',
          minWidth: 0,
        }}>
          {/* 顶部工具栏 */}
          <div style={{
            padding: '6px 16px', borderBottom: '1px solid #e8ecf1',
            background: '#fff', flexShrink: 0,
            display: 'flex', alignItems: 'center', justifyContent: 'flex-end', gap: 4,
          }}>
            <span style={{ fontSize: 10, color: '#94a3b8', marginRight: 'auto' }}>{conversationTitle}</span>
            <button onClick={startNewConversation} title="开启新对话" style={{
              fontSize: 10, padding: '2px 8px', borderRadius: 6,
              background: '#f0fdf4', color: '#059669',
              border: '1px solid #a7f3d0', cursor: 'pointer', fontWeight: 600,
            }}>➕ 新对话</button>
            <div style={{ position: 'relative' }} ref={historyRef}>
              <button onClick={() => setShowHistory(!showHistory)} style={{
                fontSize: 10, padding: '2px 8px', borderRadius: 6,
                background: showHistory ? '#eff6ff' : '#f8fafc',
                color: showHistory ? '#3b82f6' : '#475569',
                border: '1px solid ' + (showHistory ? '#bfdbfe' : '#e2e8f0'),
                cursor: 'pointer', fontWeight: 600,
              }}>📜 历史</button>
              {showHistory && (
                <div style={{
                  position: 'absolute', top: 'calc(100% + 6px)', right: 0,
                  width: 280, background: '#fff', borderRadius: 10, padding: 8,
                  boxShadow: '0 8px 24px rgba(0,0,0,0.15)', zIndex: 30,
                  border: '1px solid #e2e8f0', maxHeight: 360, overflow: 'auto',
                }}>
                  <div style={{ fontSize: 10, color: '#94a3b8', padding: '4px 6px', marginBottom: 4, display: 'flex', justifyContent: 'space-between' }}>
                    <span>📋 历史对话</span>
                    <span style={{ cursor: 'pointer', color: '#ef4444' }} onClick={() => {
                      if (confirm('确定清空所有历史对话？')) {
                        if (token) fetch('/api/conversations', { method: 'DELETE', headers: authHeaders }).catch(() => {})
                        saveConversations([])
                        setConversationList([])
                        setShowHistory(false)
                      }
                    }}>清空</span>
                  </div>
                  {conversationList.length === 0 ? (
                    <div style={{ fontSize: 11, color: '#94a3b8', textAlign: 'center', padding: 12 }}>暂无历史对话</div>
                  ) : conversationList.map(conv => (
                    <div key={conv.sessionId} onClick={() => loadHistory(conv)} style={{
                      padding: '8px 10px', borderRadius: 6,
                      background: conv.sessionId === sessionId ? '#eff6ff' : '#f8fafc',
                      marginBottom: 4, cursor: 'pointer', fontSize: 11,
                      color: conv.sessionId === sessionId ? '#3b82f6' : '#475569', fontWeight: 500,
                      border: conv.sessionId === sessionId ? '1px solid #bfdbfe' : '1px solid transparent',
                    }}>
                      <div style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                        {conv.sessionId === sessionId && <span style={{ fontSize: 8, color: '#3b82f6', marginRight: 4 }}>●</span>}
                        {conv.title || '新对话'}
                      </div>
                      <div style={{ fontSize: 9, color: '#94a3b8', marginTop: 2, display: 'flex', justifyContent: 'space-between' }}>
                        <span>{conv.createdAt ? new Date(conv.createdAt).toLocaleDateString('zh-CN') : ''}</span>
                        <span>{conv.messageCount || 0} 条消息</span>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>

          {/* 消息列表 */}
          <div style={{ flex: 1, overflowY: 'auto', padding: 16, minHeight: 0 }}>
            {scenarioError && <div role="alert" style={{ color: '#b91c1c', background: '#fef2f2', borderRadius: 8, padding: 10, marginBottom: 12, fontSize: 12 }}>{scenarioError}</div>}
            <LearningJourney key={sessionId} sessionId={sessionId}
              suggestedGoal={learningContext?.mode === 'conversation' && learningContext?.topic !== '尚未提出具体问题' ? learningContext?.topic : ''}
              onChange={setJourney} disabled={isTyping || scenarioLoading}
              hideStarter
              onAsk={text => { setInput(text); document.getElementById('home-chat-input')?.focus() }}
              onNew={startNewConversation}
              onResume={item => loadHistory({ sessionId: item.session_id, title: item.title })} />
            {!journey && scenarioLearning && (
              <div style={{ border: '1px solid #c7d2fe', background: '#f8faff', borderRadius: 12, padding: 14, marginBottom: 18 }}>
                <div style={{ fontSize: 13, fontWeight: 700, color: '#334155' }}>想圈出病斑的每一块区域，你会先考虑哪类视觉任务？</div>
                {!scenarioLearning.check_answer ? (
                  <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginTop: 10 }}>
                    {[['classification', '分类'], ['detection', '目标检测'], ['segmentation', '分割']].map(([value, label]) => (
                      <button key={value} onClick={() => answerLeafCheck(value)} disabled={isTyping || scenarioLoading} style={{ padding: '7px 12px', borderRadius: 8, border: '1px solid #c7d2fe', background: '#fff', color: '#4338ca', cursor: 'pointer' }}>{label}</button>
                    ))}
                  </div>
                ) : (
                  <div style={{ marginTop: 9, fontSize: 12, lineHeight: 1.6, color: '#475569' }}>
                    {scenarioLearning.check_answer === 'segmentation' ? '判断正确：分割给出病斑的像素级区域。' : '这次选择还不能标出病斑的精确边界；分割更适合圈出每一块区域。'}
                    <br />分类回答“有没有病斑”，检测回答“大致在哪里”，分割回答“哪些像素属于病斑”。这是一次练习反馈，不代表已经掌握；你可以继续向 AI 提问。
                  </div>
                )}
              </div>
            )}
            {!journey && scenarioLearning && scenarioResources.length > 0 && (
              <div style={{ border: '1px solid #e2e8f0', background: '#fff', borderRadius: 12, padding: 14, marginBottom: 18 }}>
                <div style={{ fontSize: 13, fontWeight: 700, color: '#334155' }}>📚 需要时再打开</div>
                <div style={{ fontSize: 11, color: '#64748b', margin: '4px 0 10px' }}>以下是预先编写的教学内容，不是实时生成，也不是模型运行结果。</div>
                {scenarioResources.map(resource => {
                  const opened = scenarioLearning.opened_resource_ids?.includes(resource.id)
                  const followupAnswer = scenarioLearning.evidence?.find(item => item.kind === 'followup_choice')
                  return (
                    <div key={resource.id} style={{ borderTop: '1px solid #e2e8f0', padding: '10px 0' }}>
                      <button onClick={() => openScenarioResource(resource.id)} disabled={scenarioLoading || isTyping || opened} style={{ padding: '6px 10px', borderRadius: 8, border: '1px solid #cbd5e1', background: opened ? '#f8fafc' : '#fff', color: '#334155', cursor: opened ? 'default' : 'pointer', fontWeight: 600, fontSize: 12 }}>
                        {opened ? '✓ 已打开' : '打开'} · {resource.type}：{resource.title}
                      </button>
                      {!opened && <div style={{ fontSize: 11, color: '#64748b', marginTop: 4 }}>{resource.description}</div>}
                      {opened && resource.sections && (
                        <div style={{ marginTop: 9, display: 'grid', gap: 7 }}>
                          {resource.sections.map(section => (
                            <div key={section.name} style={{ background: '#f8fafc', borderRadius: 8, padding: 9, fontSize: 11, lineHeight: 1.6 }}>
                              <strong>{section.name}</strong> · {section.output}<br />例子：{section.example}<br /><span style={{ color: '#64748b' }}>注意：{section.limit}</span>
                            </div>
                          ))}
                          <div style={{ fontSize: 10, color: '#64748b' }}>{resource.note}</div>
                        </div>
                      )}
                      {opened && resource.question && (
                        <div style={{ marginTop: 9, fontSize: 12, lineHeight: 1.6 }}>
                          <div>{resource.description}</div>
                          <strong>{resource.question}</strong>
                          <div style={{ display: 'flex', gap: 7, marginTop: 8, flexWrap: 'wrap' }}>
                            {resource.options.map(option => (
                              <button key={option.id} onClick={() => answerFollowupPractice(option.id)} disabled={scenarioLoading || isTyping} aria-pressed={followupAnswer?.choice === option.id} style={{ padding: '6px 11px', borderRadius: 8, border: followupAnswer?.choice === option.id ? '1px solid #059669' : '1px solid #cbd5e1', background: followupAnswer?.choice === option.id ? '#ecfdf5' : '#fff', color: '#334155', cursor: 'pointer' }}>{option.label}</button>
                            ))}
                          </div>
                          {followupAnswer && <div style={{ color: '#475569', marginTop: 8 }}>{followupAnswer.correct ? '这次选择符合“数量与大致位置”的需求。' : '这次选择还不贴合需求：目标检测会给出每处病斑的大致位置。'} {resource.note}</div>}
                        </div>
                      )}
                    </div>
                  )
                })}
              </div>
            )}
            {!journey && scenarioLearning?.summary && (
              <div style={{ border: '1px solid #a7f3d0', background: '#f0fdf4', borderRadius: 12, padding: 14, marginBottom: 18, fontSize: 12, lineHeight: 1.7, color: '#334155' }}>
                <div style={{ fontSize: 14, fontWeight: 700, color: '#065f46', marginBottom: 6 }}>📝 本阶段小结</div>
                <div><strong>已观察到：</strong>{scenarioLearning.summary.observed}</div>
                <div><strong>还不确定：</strong>{scenarioLearning.summary.uncertain}</div>
                <div><strong>可选下一步：</strong>{scenarioLearning.summary.suggested}</div>
                <button onClick={() => setInput(scenarioLearning.summary.suggested)} style={{ marginTop: 8, padding: '6px 10px', borderRadius: 8, border: '1px solid #6ee7b7', background: '#fff', color: '#047857', cursor: 'pointer' }}>把下一步填入对话</button>
              </div>
            )}
            {messages.map((m, i) => (
                  <div key={i} style={{
                    marginBottom: 16,
                    display: 'flex',
                    justifyContent: m.role === 'user' ? 'flex-end' : 'flex-start',
                  }}>
                    <div style={{ maxWidth: '85%' }}>
                      <div style={{
                        fontSize: 10, color: '#94a3b8', marginBottom: 4,
                        textAlign: m.role === 'user' ? 'right' : 'left',
                        padding: m.role === 'user' ? '0 4px' : '0 4px',
                      }}>
                        {m.time || ''}
                      </div>
                      <div style={{
                        padding: '10px 14px', borderRadius: 12,
                        background: m.role === 'user' ? '#3b82f6' : '#f1f5f9',
                        color: m.role === 'user' ? '#fff' : '#1e293b',
                        fontSize: 13, lineHeight: 1.6,
                      }}>
                        {renderMessageText(m.text, m.role)}
                        {/* Canvas 引导按钮：苏格拉底对话完成后出现 */}
                        {m._canvasGuide && (
                          <div style={{ marginTop: 12, textAlign: 'center' }}>
                            <button
                              onClick={() => {
                                const sid = m._sessionId || sessionId
                                navigate(`/canvas?tab=workshop&session=${encodeURIComponent(sid)}`)
                              }}
                              style={{
                                padding: '10px 28px',
                                background: 'linear-gradient(135deg, #10b981, #059669)',
                                color: '#fff', border: 'none', borderRadius: 10,
                                fontSize: 14, fontWeight: 700, cursor: 'pointer',
                                boxShadow: '0 4px 14px rgba(16,185,129,0.35)',
                                transition: 'all 0.2s',
                              }}
                              onMouseEnter={e => e.target.style.transform = 'scale(1.03)'}
                              onMouseLeave={e => e.target.style.transform = 'scale(1)'}
                            >
                              🏗️ 前往模型工坊，动手搭建
                            </button>
                            <div style={{ fontSize: 11, color: '#94a3b8', marginTop: 6 }}>
                              拖拽算子节点，亲手搭建你的模型架构 →
                            </div>
                          </div>
                        )}
                      </div>
                    </div>
                  </div>
                ))}

                {isTyping && streamText && (
                  <div style={{ display: 'flex', justifyContent: 'flex-start', marginBottom: 16 }}>
                    <div style={{ maxWidth: '85%' }}>
                      <div style={{ fontSize: 10, color: '#94a3b8', marginBottom: 4, padding: '0 4px' }}>
                        {formatTime(new Date())}
                      </div>
                      <div style={{
                        padding: '10px 14px', borderRadius: 12,
                        background: '#f1f5f9', color: '#1e293b',
                        fontSize: 13, lineHeight: 1.6,
                      }}>
                        {renderMessageText(streamText)}
                        <span className="cursor-blink">▊</span>
                      </div>
                    </div>
                  </div>
                )}

                {isTyping && !streamText && (
                  <div style={{ display: 'flex', justifyContent: 'flex-start' }}>
                    <div style={{ padding: '10px 14px', borderRadius: 12, background: '#f1f5f9' }}>
                      <span className="dot">●</span>
                      <span className="dot">●</span>
                      <span className="dot">●</span>
                    </div>
                  </div>
                )}
                <div ref={messagesEndRef} />
              </div>

              {/* 输入区域 */}
              <div style={{ padding: '10px 16px 14px', borderTop: '1px solid #e8ecf1', flexShrink: 0, background: '#fff' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginBottom: showQuickStart ? 10 : 0, flexWrap: 'wrap' }}>
                  <button
                    onClick={() => setShowQuickStart(!showQuickStart)}
                    style={{
                      padding: '4px 10px', fontSize: 11,
                      background: showQuickStart ? '#eff6ff' : '#f8fafc',
                      color: showQuickStart ? '#3b82f6' : '#64748b',
                      border: '1px solid ' + (showQuickStart ? '#bfdbfe' : '#e2e8f0'),
                      borderRadius: 12, cursor: 'pointer', fontWeight: 500,
                      display: 'inline-flex', alignItems: 'center', gap: 4,
                    }}
                  >✨ 情景灵感 <span style={{ fontSize: 9 }}>{showQuickStart ? '▲' : '▼'}</span></button>
                  <div style={{ position: 'relative' }}>
                    <button onClick={() => { setInput(quickQuestions[0]) }} style={{
                      padding: '4px 10px', fontSize: 11, background: '#f8fafc', color: '#475569',
                      border: '1px solid #e2e8f0', borderRadius: 12, cursor: 'pointer', fontWeight: 500,
                    }}>🧭 帮我理清情景</button>
                  </div>
                  <div style={{ position: 'relative' }}>
                    <button onClick={() => { setInput(quickQuestions[1]) }} style={{
                      padding: '4px 10px', fontSize: 11, background: '#f8fafc', color: '#475569',
                      border: '1px solid #e2e8f0', borderRadius: 12, cursor: 'pointer', fontWeight: 500,
                    }}>📖 用大白话解释</button>
                  </div>
                </div>

                {showQuickStart && (
                  <div style={{
                    padding: 10, marginBottom: 10, borderRadius: 10,
                    background: '#f8fafc', border: '1px dashed #e2e8f0',
                    animation: 'fadeIn 0.2s ease',
                  }}>
                    <div style={{ fontSize: 10, color: '#64748b', marginBottom: 6, fontWeight: 500 }}>从一个现实想法开始</div>
                    <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', marginBottom: 8 }}>
                      {demoScenarios.map((s) => (
                        <div key={s.name} style={{ position: 'relative', display: 'inline-block' }}>
                          <button onClick={() => { setInput(s.prompt); setShowQuickStart(false) }} style={{
                            padding: '4px 9px', fontSize: 11,
                            background: s.bg, color: s.color,
                            border: 'none', borderRadius: 12, cursor: 'pointer', fontWeight: 600,
                            display: 'inline-flex', alignItems: 'center', gap: 4,
                          }}>
                            <span>{s.icon}</span>
                            <span>{s.name}</span>
                            <span style={{
                              fontSize: 9, padding: '1px 4px', borderRadius: 5,
                              background: 'rgba(255,255,255,0.7)', color: s.color, fontWeight: 700,
                            }}>{s.tag}</span>
                          </button>
                        </div>
                      ))}
                    </div>
                    <div style={{ fontSize: 10, color: '#64748b', marginBottom: 6, fontWeight: 500 }}>💬 更多快捷问</div>
                    <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                      {quickQuestions.slice(2).map((q, i) => (
                        <button key={i} onClick={() => { setInput(q); setShowQuickStart(false) }} style={{
                          padding: '4px 10px', fontSize: 11, background: '#fff', color: '#475569',
                          border: '1px solid #e2e8f0', borderRadius: 12, cursor: 'pointer', fontWeight: 500,
                        }}>{q}</button>
                      ))}
                    </div>
                  </div>
                )}

                <div className="chat-composer" style={{ marginTop: showQuickStart ? 0 : 8 }}>
                  <div style={{
                    display: 'inline-flex', alignItems: 'center', gap: 4,
                    padding: '3px 8px', borderRadius: 8,
                    background: 'linear-gradient(90deg, #ede9fe, #dbeafe)',
                    color: '#4f46e5', fontSize: 10, fontWeight: 700, flexShrink: 0,
                    border: '1px solid #c7d2fe',
                  }}>🤖 智能对话</div>
                  <textarea
                    rows={1}
                    id="home-chat-input" aria-label="向 AI 导师提问"
                    style={{
                      flex: 1, minHeight: 42, maxHeight: 140, resize: 'none', padding: '10px 4px',
                      border: 0, background: 'transparent', fontSize: 13, lineHeight: 1.65, outline: 'none',
                      fontFamily: 'inherit', overflowY: 'auto',
                    }}
                    value={input}
                    onChange={e => {
                      setInput(e.target.value)
                      e.target.style.height = '42px'
                      e.target.style.height = `${Math.min(e.target.scrollHeight, 140)}px`
                    }}
                    onKeyDown={e => {
                      if (e.key === 'Enter' && !e.shiftKey) {
                        e.preventDefault()
                        sendMessage()
                      }
                    }}
                    placeholder={portraitStep > 0 ? '请回答上述问题...' : '描述一个你想让计算机看懂的现实场景；Shift + Enter 换行'}
                  />
                  {/* 添加附件按钮 */}
                  <label style={{
                    display: 'flex', alignItems: 'center', justifyContent: 'center',
                    width: 36, height: 36, borderRadius: 10,
                    background: attachments.length > 0 ? '#ede9fe' : '#f8fafc',
                    border: `1.5px solid ${attachments.length > 0 ? '#8b5cf6' : '#e2e8f0'}`,
                    cursor: 'pointer', fontSize: 16, flexShrink: 0, transition: 'all 0.2s',
                    position: 'relative',
                  }} title="添加附件（图片 / Word）">
                    📎
                    {attachments.length > 0 && (
                      <span style={{
                        position: 'absolute', top: -4, right: -4, width: 16, height: 16, borderRadius: '50%',
                        background: '#8b5cf6', color: '#fff', fontSize: 9, fontWeight: 700,
                        display: 'flex', alignItems: 'center', justifyContent: 'center',
                      }}>{attachments.length}</span>
                    )}
                    <input type="file" accept="image/*,.doc,.docx" multiple
                      onChange={e => {
                        const files = Array.from(e.target.files || [])
                        Promise.all(files.map(f => new Promise(res => {
                          const reader = new FileReader()
                          reader.onload = () => res({ name: f.name, type: f.type, size: f.size, dataUrl: reader.result })
                          reader.readAsDataURL(f)
                        }))).then(newFiles => setAttachments(prev => [...prev, ...newFiles]).catch(() => {}))
                        e.target.value = ''
                      }}
                      style={{ display: 'none' }}
                    />
                  </label>
                  <button
                    onClick={() => sendMessage()}
                    disabled={!input.trim() || isTyping}
                    style={{
                      height: 38, padding: '0 18px', borderRadius: 10,
                      background: 'linear-gradient(90deg, #6366f1, #8b5cf6)',
                      color: '#fff', border: 'none', fontWeight: 600,
                      cursor: !input.trim() || isTyping ? 'not-allowed' : 'pointer', fontSize: 13,
                      opacity: !input.trim() || isTyping ? 0.45 : 1,
                      boxShadow: '0 2px 8px rgba(99,102,241,0.3)',
                    }}
                  >发送</button>
                </div>
                <div style={{ margin: '5px 4px 0', fontSize: 10, color: '#94a3b8', textAlign: 'right' }}>Enter 发送 · Shift + Enter 换行 · 支持 Markdown</div>

                {/* 附件预览区 */}
                {attachments.length > 0 && (
                  <div style={{ display: 'flex', gap: 8, marginTop: 8, flexWrap: 'wrap' }}>
                    {attachments.map((f, i) => (
                      <div key={i} style={{
                        display: 'flex', alignItems: 'center', gap: 6,
                        padding: '4px 10px 4px 4px', borderRadius: 8,
                        background: '#f8fafc', border: '1px solid #e2e8f0', fontSize: 11,
                      }}>
                        {f.type?.startsWith('image/') ? (
                          <img src={f.dataUrl} alt="" style={{ width: 28, height: 28, borderRadius: 4, objectFit: 'cover' }} />
                        ) : (
                          <span style={{ fontSize: 18 }}>📄</span>
                        )}
                        <span style={{ color: '#475569', maxWidth: 100, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{f.name}</span>
                        <button onClick={() => setAttachments(prev => prev.filter((_, j) => j !== i))} style={{
                          background: 'none', border: 'none', color: '#94a3b8', cursor: 'pointer', fontSize: 14, padding: '0 2px', lineHeight: 1,
                        }}>×</button>
                      </div>
                    ))}
                  </div>
                )}
              </div>
        </div>

        {/* ════ 右侧：只保留当前目标与一个明确的下一步 ════ */}
        <div className="vf-home-aside" style={{
          width: 250, flexShrink: 0, display: 'flex', flexDirection: 'column', gap: 12,
          height: '100%', overflowY: 'auto', overflowX: 'hidden',
        }}>
          <div style={{
            background: '#fff', borderRadius: 14, padding: 17,
            border: '1px solid #e2e8f0', boxShadow: '0 1px 3px rgba(15,23,42,.04)',
          }}>
            <div style={{ fontSize: 11, fontWeight: 700, color: '#6366f1', letterSpacing: '.08em', marginBottom: 9 }}>当前学习</div>
            <div style={{ fontSize: 15, fontWeight: 750, color: '#1e293b', lineHeight: 1.5 }}>
              {journey ? journey.title : scenarioLearning ? '认识视觉任务' : learningContext?.topic && learningContext.topic !== '尚未提出具体问题' ? learningContext.topic : learn.customGoal || '等待你的情景'}
            </div>
            <div style={{ fontSize: 12, color: '#64748b', marginTop: 7, lineHeight: 1.65 }}>
              {journey?.goal || scenarioLearning?.goal || learningContext?.current_question || learn.customGoal || '在左侧描述一个你想让计算机看懂的现实场景。'}
            </div>
          </div>

          <div style={{
            background: 'linear-gradient(145deg,#f8faff,#eef2ff)', borderRadius: 14, padding: 17,
            border: '1px solid #c7d2fe',
          }}>
            <div style={{ fontSize: 11, fontWeight: 700, color: '#6366f1', letterSpacing: '.08em', marginBottom: 9 }}>建议下一步</div>
            <div style={{ fontSize: 12, color: '#334155', lineHeight: 1.7 }}>{journey ? (journey.paused ? '点击学习卡片中的“继续学习”，从上次停下的位置继续。' : journey.stage === 'completed' ? '本次练习已完成。回看小结，或选择一个新问题继续。' : '在左侧学习卡片完成当前步骤；有疑问可以随时向导师提问。') : scenarioLearning?.next_step || learningContext?.next_step || '先说清楚你想识别什么，以及希望系统给出怎样的结果。'}</div>
            <button onClick={() => journey ? document.querySelector('[aria-label="分步学习"]')?.scrollIntoView({ behavior: 'smooth' }) : setInput(scenarioLearning?.next_step || learningContext?.next_step || '我想让计算机看懂一个现实场景，请先帮我理清需求，一次只问一个关键问题。')} style={{ width: '100%', marginTop: 13, padding: '9px 10px', borderRadius: 9, border: 0, background: '#4f46e5', color: '#fff', fontSize: 12, fontWeight: 700, cursor: 'pointer' }}>{journey ? '回到当前学习步骤' : '放入输入框'}</button>
          </div>

          <button onClick={() => navigate('/center')} style={{ padding: '10px 12px', borderRadius: 10, border: '1px solid #e2e8f0', background: '#fff', color: '#475569', fontSize: 12, cursor: 'pointer' }}>查看学习记录</button>
        </div>
      </div>

      <style>{`
        @media (max-width: 720px) {
          .vf-home { height: calc(100vh - 68px) !important; gap: 8px !important; }
          .vf-home-aside { display: none !important; }
          .vf-home-columns { gap: 0 !important; }
          .chat-composer { gap: 5px !important; }
        }
        .dot {
          display: inline-block;
          width: 6px; height: 6px;
          background: #3b82f6;
          border-radius: 50%;
          margin: 0 2px;
          animation: pulse 1.2s infinite;
        }
        .dot:nth-child(2) { animation-delay: 0.2s; }
        .dot:nth-child(3) { animation-delay: 0.4s; }
        @keyframes pulse {
          0%, 60%, 100% { opacity: 0.3; }
          30% { opacity: 1; }
        }
        .cursor-blink {
          display: inline-block;
          color: #3b82f6;
          font-weight: bold;
          animation: blink 1s step-end infinite;
          margin-left: 1px;
        }
        @keyframes blink {
          0%, 100% { opacity: 1; }
          50% { opacity: 0; }
        }
        @keyframes shimmer {
          0% { transform: translateX(-100%); }
          100% { transform: translateX(100%); }
        }
        @keyframes progressSlide {
          0% { left: -40%; }
          100% { left: 100%; }
        }
      `}</style>
    </div>
  )
}
