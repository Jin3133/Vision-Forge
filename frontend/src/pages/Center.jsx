import { JourneyHistory } from '../components/learning/LearningJourney.jsx'
import { accountStorageKey } from '../accountStorage.js'
import React, { useEffect, useMemo } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import {
  RadarChart, PolarGrid, PolarAngleAxis, PolarRadiusAxis, Radar,
  ResponsiveContainer, XAxis, YAxis, CartesianGrid, Tooltip,
  LineChart, Line, Legend, Area, AreaChart,
} from 'recharts';
import LearningStats from '../components/learn/LearningStats.jsx';
import AbilityDelta from '../components/learn/AbilityDelta.jsx';
import MapTab from '../components/learn/MapTab.jsx';
import { useLearn } from '../LearnContext.jsx';

/* ════════════════════════════════════════════════════════════
   PortraitTech —— 六维学习画像（科技感）
   6 模块：① 雷达图  ② 综合评分  ③ 成长趋势  ④ 历史变化
         ⑤ 学习统计  ⑥ 能力变化  ⑦ AI 评价
   数据来源：LearnContext.learnerPortrait（由 Home 6 问评估驱动）。
   ════════════════════════════════════════════════════════════ */

const DIM_COLORS = {
  '知识掌握': '#3b82f6', '认知风格': '#22c55e', '易错点': '#ef4444',
  '学习节奏': '#eab308', '兴趣程度': '#a855f7', '代码能力': '#06b6d4',
}
const DIM_ICONS = {
  '知识掌握': '📚', '认知风格': '🧠', '易错点': '⚠️',
  '学习节奏': '⏱️', '兴趣程度': '⭐', '代码能力': '💻',
}
const DIM_DESC = {
  '知识掌握': '对核心概念、原理性知识的吸收与再现能力。得分越高说明你在该领域的理论基础越扎实。',
  '认知风格': '面对新知识时的信息加工偏好（理论型 / 实践型 / 视觉型）。识别你的偏好能定制更高效的学习路径。',
  '易错点':   '在常见陷阱、典型错误上的暴露频率。得分越低说明盲区越多，需要专项强化训练。',
  '学习节奏': '稳定投入学习的时间分布与持续性。评估你是否能保持长期、不中断的学习节律。',
  '兴趣程度': '对当前主题的好奇心、主动探索意愿与内在驱动力。兴趣是最好的学习燃料。',
  '代码能力': '独立编写、调试、阅读代码的综合能力。深度学习最终要落到代码与工程实践上。',
}
const CONFIDENCE_LABELS = { low: '初步', medium: '较稳定', high: '高置信' }

// 学习画像 —— 与项目其它页面统一的卡片样式
const PT_CARD = {
  background: '#ffffff',
  border: '1px solid #f1f5f9',
  borderRadius: 12,
  padding: 20,
  boxShadow: '0 1px 3px rgba(0,0,0,0.04), 0 4px 12px rgba(0,0,0,0.03)',
}

function PortraitTech() {
  const navigate = useNavigate()
  const learn = useLearn()
  const portrait = learn.learnerPortrait || { dimensions: {}, aiReview: {}, overallScore: 0 }

  useEffect(() => {
    const sessionId = localStorage.getItem(accountStorageKey('vf_session_id'))
    const token = localStorage.getItem('vf_auth_token') || sessionStorage.getItem('vf_auth_token') || ''
    if (!sessionId || !token) return
    let cancelled = false
    fetch(`/api/learner-profile/${encodeURIComponent(sessionId)}`, {
      headers: { Authorization: `Bearer ${token}` },
    }).then(async response => {
      if (!response.ok) throw new Error(`HTTP ${response.status}`)
      return response.json()
    }).then(data => {
      if (!cancelled && data.profile) learn.replaceLearnerPortrait?.(data.profile)
    }).catch(error => console.warn('学习画像加载失败:', error))
    return () => { cancelled = true }
  }, [])

  // 从 LearnContext 构建维度数据
  const dims = useMemo(() => {
    return Object.entries(portrait.dimensions || {}).map(([key, d]) => ({
      key, value: d.value || 0, color: DIM_COLORS[key] || '#3b82f6',
      icon: DIM_ICONS[key] || '📊', trend: d.trend || [], description: d.basis || d.description || DIM_DESC[key] || '',
      confidence: d.confidence || 'low', evidenceCount: d.evidence_count || 0,
    }))
  }, [portrait.dimensions])

  const heroDim = dims[0] || { key: '知识掌握', value: 0, color: '#3b82f6', icon: '📚' }
  const overallNow = portrait.overallScore || Math.round(dims.reduce((s, d) => s + d.value, 0) / Math.max(1, dims.length))
  const overallPrev = dims.length > 0 ? Math.round(dims.reduce((s, d) => s + (d.trend.length >= 2 ? d.trend[d.trend.length - 2] : d.value), 0) / dims.length) : overallNow
  const overallDelta = overallNow - overallPrev

  // 历史变化 - 从 trend 数组构建
  const ptHistory = useMemo(() => {
    if (dims.length === 0) return []
    const maxLen = Math.max(...dims.map(d => d.trend.length), 0)
    return Array.from({ length: maxLen }, (_, w) => {
      const point = { week: `W${w + 1}` }
      dims.forEach(d => { point[d.key] = d.trend[w] ?? null })
      const valid = Object.values(point).filter(v => typeof v === 'number')
      point['均值'] = valid.length > 0 ? Math.round(valid.reduce((s, v) => s + v, 0) / valid.length) : 0
      return point
    })
  }, [dims])

  // AI 评价 - 从 portrait 数据动态生成
  const aiReview = useMemo(() => {
    const sorted = [...dims].sort((a, b) => b.value - a.value)
    const top = sorted[0]
    const bottom = sorted[sorted.length - 1]
    return {
      overall: portrait.aiReview?.overall || (overallNow >= 80 ? 'A' : overallNow >= 60 ? 'B+' : 'B'),
      level: portrait.aiReview?.level || (overallNow >= 80 ? '进阶学习者' : '成长型学习者'),
      highlight: {
        label: '亮点', icon: '✨', color: '#3b82f6', bg: '#eff6ff', border: '#bfdbfe',
        text: portrait.aiReview?.highlight || (top ? `${top.key}维度 ${top.value} 分，是你当前最强的能力维度。继续保持！` : ''),
      },
      weak: {
        label: '短板', icon: '⚠️', color: '#ef4444', bg: '#fef2f2', border: '#fecaca',
        text: portrait.aiReview?.weak || (bottom ? `${bottom.key}维度仅 ${bottom.value} 分，是当前最大瓶颈，建议重点攻克。` : ''),
      },
      next: {
        label: '成长建议', icon: '🎯', color: '#10b981', bg: '#ecfdf5', border: '#a7f3d0',
        text: portrait.aiReview?.next || '继续在首页完成 6 问评估，获取更准确的画像数据和个性化建议。',
      },
    }
  }, [dims, overallNow, portrait.aiReview])

  if (!dims.length) return <div style={{ padding: 24, background: '#fff', borderRadius: 12 }}>
    <h3>还没有足够的学习画像证据</h3>
    <p>先从上方学习记录继续练习。作答表现会保留在每次学习的小结中，画像需要进一步评估。</p>
    <button onClick={() => navigate('/')}>回到分步学习</button>
  </div>

  const sectionTitle = {
    fontSize: 15, fontWeight: 700, color: '#1e293b', margin: '0 0 14px',
  }

  return (
    <div>
      {/* ════════════════════════════════════
          ① 雷达图 + ② 综合评分
          ════════════════════════════════════ */}
      <div style={{ display: 'grid', gridTemplateColumns: '1.4fr 1fr', gap: 16, marginBottom: 20 }}>
        <div style={PT_CARD}>
          <h3 style={sectionTitle}>🎯 六维能力雷达</h3>
          <ResponsiveContainer width="100%" height={300}>
            <RadarChart data={dims.map(d => ({ subject: d.key, A: d.value, fullMark: 100 }))}>
              <PolarGrid stroke="#e2e8f0" />
              <PolarAngleAxis dataKey="subject" tick={{ fontSize: 12, fill: '#475569' }} />
              <PolarRadiusAxis angle={30} domain={[0, 100]} tick={{ fontSize: 10, fill: '#94a3b8' }} stroke="#e2e8f0" />
              <Radar name="能力值" dataKey="A" stroke="#3b82f6" fill="#3b82f6" fillOpacity={0.2} strokeWidth={2} />
            </RadarChart>
          </ResponsiveContainer>
        </div>

        <div style={PT_CARD}>
          <h3 style={sectionTitle}>📊 综合评分</h3>
          <div style={{ display: 'flex', alignItems: 'baseline', gap: 6, marginBottom: 6 }}>
            <span style={{ fontSize: 48, fontWeight: 800, color: '#3b82f6', lineHeight: 1 }}>{overallNow}</span>
            <span style={{ fontSize: 14, color: '#94a3b8' }}>/ 100</span>
            <span style={{
              marginLeft: 8, fontSize: 12, fontWeight: 700,
              color: overallDelta >= 0 ? '#10b981' : '#ef4444',
              padding: '2px 8px', borderRadius: 6,
              background: overallDelta >= 0 ? '#ecfdf5' : '#fef2f2',
            }}>
              {overallDelta >= 0 ? '▲' : '▼'} {Math.abs(overallDelta)}
            </span>
          </div>
          <div style={{ fontSize: 13, color: '#475569', marginBottom: 16 }}>
            等级 <strong style={{ color: '#3b82f6' }}>{aiReview.level}</strong>
          </div>

          {/* 6 维迷你条 */}
          <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
            {dims.map(d => (
              <div key={d.key} title={`${d.description}（${d.evidenceCount} 条证据）`} style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                <span style={{ fontSize: 14, width: 18 }}>{d.icon}</span>
                <span style={{ color: '#475569', fontSize: 12, width: 56 }}>{d.key}</span>
                <div style={{ flex: 1, height: 6, background: '#f1f5f9', borderRadius: 3, overflow: 'hidden' }}>
                  <div style={{
                    width: `${d.value}%`, height: '100%',
                    background: d.color, borderRadius: 3,
                  }} />
                </div>
                <span style={{ color: d.color, fontSize: 12, fontWeight: 700, width: 32, textAlign: 'right' }}>{d.value}</span>
                <span style={{ color: d.confidence === 'high' ? '#047857' : d.confidence === 'medium' ? '#2563eb' : '#92400e', background: d.confidence === 'high' ? '#ecfdf5' : d.confidence === 'medium' ? '#eff6ff' : '#fffbeb', fontSize: 9, padding: '2px 5px', borderRadius: 5, width: 36, textAlign: 'center' }}>{CONFIDENCE_LABELS[d.confidence]}</span>
              </div>
            ))}
          </div>
          <div style={{ marginTop: 14, padding: '9px 10px', borderRadius: 8, background: '#f8fafc', color: '#64748b', fontSize: 11, lineHeight: 1.6 }}>
            分数是 Evaluator 根据现有证据形成的动态估计；“初步”表示后续作答和实践可能带来较大修正。
          </div>
        </div>
      </div>

      <div style={{ ...PT_CARD, marginBottom: 20 }}>
        <h3 style={sectionTitle}>🔎 Evaluator 判断依据</h3>
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, 1fr)', gap: 10 }}>
          {dims.map(d => (
            <div key={d.key} style={{ padding: 12, border: '1px solid #e2e8f0', borderRadius: 10, background: '#f8fafc' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8, marginBottom: 5 }}>
                <strong style={{ fontSize: 12, color: '#334155' }}>{d.icon} {d.key}</strong>
                <span style={{ fontSize: 10, color: '#64748b' }}>{CONFIDENCE_LABELS[d.confidence]} · {d.evidenceCount} 条证据</span>
              </div>
              <div style={{ fontSize: 11, lineHeight: 1.65, color: '#64748b' }}>{d.description}</div>
            </div>
          ))}
        </div>
      </div>

      {/* ════════════════════════════════════
          ③ 成长趋势（主维度近 8 周）
          ════════════════════════════════════ */}
      <div style={{ ...PT_CARD, marginBottom: 20 }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 14 }}>
          <h3 style={{ ...sectionTitle, margin: 0 }}>
            📈 成长趋势
            <span style={{ marginLeft: 10, fontSize: 13, fontWeight: 500, color: heroDim.color }}>
              {heroDim.icon} {heroDim.key}
            </span>
          </h3>
          <span style={{ fontSize: 12, color: '#94a3b8' }}>近 8 周 · 周均值</span>
        </div>
        <ResponsiveContainer width="100%" height={200}>
          <AreaChart data={heroDim.trend.map((v, i) => ({ week: `W${i + 1}`, value: v }))}>
            <defs>
              <linearGradient id="growthGrad" x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor={heroDim.color} stopOpacity={0.35} />
                <stop offset="100%" stopColor={heroDim.color} stopOpacity={0} />
              </linearGradient>
            </defs>
            <CartesianGrid strokeDasharray="3 3" stroke="#f1f5f9" />
            <XAxis dataKey="week" tick={{ fontSize: 11, fill: '#94a3b8' }} axisLine={{ stroke: '#e2e8f0' }} />
            <YAxis domain={[0, 100]} tick={{ fontSize: 11, fill: '#94a3b8' }} axisLine={{ stroke: '#e2e8f0' }} />
            <Tooltip contentStyle={{ background: '#fff', border: '1px solid #e2e8f0', borderRadius: 8, fontSize: 12 }} />
            <Area type="monotone" dataKey="value" stroke={heroDim.color} strokeWidth={2.5}
              fill="url(#growthGrad)" dot={{ r: 3, fill: heroDim.color, stroke: '#fff', strokeWidth: 2 }} />
          </AreaChart>
        </ResponsiveContainer>
        <div style={{ display: 'flex', justifyContent: 'space-between', marginTop: 8, fontSize: 12, color: '#64748b' }}>
          <span>起点 {heroDim.trend[0]} → 当前 {heroDim.value}</span>
          <span style={{ color: '#10b981', fontWeight: 600 }}>
            +{heroDim.value - heroDim.trend[0]} 分 · {Math.round((heroDim.value - heroDim.trend[0]) / heroDim.trend[0] * 100)}% ↑
          </span>
        </div>
      </div>

      {/* ════════════════════════════════════
          ④ 历史变化（6 维折线）+ ⑤ 学习统计
          ════════════════════════════════════ */}
      <div style={{ display: 'grid', gridTemplateColumns: '1.4fr 1fr', gap: 16, marginBottom: 20 }}>
        <div style={PT_CARD}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 14 }}>
            <h3 style={{ ...sectionTitle, margin: 0 }}>📉 6 维历史变化</h3>
            <span style={{ fontSize: 12, color: '#94a3b8' }}>近 8 周</span>
          </div>
          <ResponsiveContainer width="100%" height={240}>
            <LineChart data={ptHistory}>
              <CartesianGrid strokeDasharray="3 3" stroke="#f1f5f9" />
              <XAxis dataKey="week" tick={{ fontSize: 11, fill: '#94a3b8' }} axisLine={{ stroke: '#e2e8f0' }} />
              <YAxis domain={[0, 100]} tick={{ fontSize: 11, fill: '#94a3b8' }} axisLine={{ stroke: '#e2e8f0' }} />
              <Tooltip contentStyle={{ background: '#fff', border: '1px solid #e2e8f0', borderRadius: 8, fontSize: 12 }} />
              <Legend wrapperStyle={{ fontSize: 12, paddingTop: 6 }} iconType="circle" />
              {dims.map(d => (
                <Line key={d.key} type="monotone" dataKey={d.key} stroke={d.color} strokeWidth={2} dot={{ r: 2 }} />
              ))}
            </LineChart>
          </ResponsiveContainer>
        </div>

        <div style={{ display: 'flex', flexDirection: 'column', gap: 0 }}>
          <LearningStats />
        </div>
      </div>

      {/* ════════════════════════════════════
          ⑥ 能力变化（近 7 天净变化）
          ════════════════════════════════════ */}
      <AbilityDelta />

      {/* ════════════════════════════════════
          ⑦ AI 综合评价（亮点 / 短板 / 建议）
          ════════════════════════════════════ */}
      <div style={{
        ...PT_CARD,
        background: 'linear-gradient(135deg, #eff6ff 0%, #f5f3ff 50%, #fdf4ff 100%)',
        border: '1px solid #c7d2fe',
        marginBottom: 20,
      }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 16 }}>
          <h3 style={{ ...sectionTitle, margin: 0 }}>🤖 AI 综合评价</h3>
          <span style={{
            fontSize: 11, color: '#4f46e5', fontWeight: 600,
            padding: '3px 10px', background: '#fff', borderRadius: 999,
            border: '1px solid #c7d2fe',
          }}>基于近 30 天学习数据</span>
        </div>
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr 1fr', gap: 14 }}>
          <ReviewItem {...aiReview.highlight} />
          <ReviewItem {...aiReview.weak} />
          <ReviewItem {...aiReview.next} onClick={() => navigate('/center?tab=map')} />
        </div>
      </div>
    </div>
  )
}

/* ───── 子组件：AI 评价单条 ───── */
function ReviewItem({ icon, color, bg, border, label, text, onClick }) {
  return (
    <div
      onClick={onClick}
      style={{
        padding: 16, borderRadius: 12,
        background: bg,
        border: `1px solid ${border}`,
        cursor: onClick ? 'pointer' : 'default',
        transition: 'transform .2s, box-shadow .2s',
      }}
      onMouseEnter={(e) => {
        if (!onClick) return
        e.currentTarget.style.transform = 'translateY(-2px)'
        e.currentTarget.style.boxShadow = `0 8px 24px -8px ${color}66`
      }}
      onMouseLeave={(e) => {
        if (!onClick) return
        e.currentTarget.style.transform = 'translateY(0)'
        e.currentTarget.style.boxShadow = 'none'
      }}
    >
      <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginBottom: 8 }}>
        <span style={{ fontSize: 16 }}>{icon}</span>
        <span style={{ color, fontSize: 13, fontWeight: 700 }}>{label}</span>
      </div>
      <p style={{ margin: 0, color: '#334155', fontSize: 12.5, lineHeight: 1.75 }}>{text}</p>
      {onClick && (
        <div style={{ marginTop: 10, fontSize: 11, color, fontWeight: 600 }}>
          前往学习地图 →
        </div>
      )}
    </div>
  )
}

/* ════════════════════════════════════════════════════════════
   Center —— 学习中心入口（仅作为路由壳）
   两个 tab：
     · portrait → 学习分析（"我是怎样的学习者？"）
     · map      → 学习地图（"下一步怎么学？" · 内嵌知识树）
   ════════════════════════════════════════════════════════════ */
export default function Center() {
  const location = useLocation();
  const navigate = useNavigate();
  const urlParams = new URLSearchParams(location.search);
  const urlTab = urlParams.get('tab') || 'portrait';
  /* 兼容旧 URL：老链接里 ?tab=path 自动重定向到 map（学习地图接管了路径规划） */
  const activeTab = urlTab === 'path' ? 'map' : urlTab;
  useEffect(() => {
    if (urlTab === 'path') {
      navigate('/center?tab=map', { replace: true });
    }
  }, [urlTab, navigate]);

  /* 6 维画像数据来源于 LearnContext.learnerPortrait（由 Home 页 6 问评估 + 学习数据动态驱动） */

  return (
    <div style={{ padding: '8px 16px 16px', maxWidth: 1200, margin: '0 auto' }}>
      <JourneyHistory />
      {activeTab === 'portrait' && <PortraitTech />}
      {activeTab === 'map' && <MapTab />}
    </div>
  );
}
