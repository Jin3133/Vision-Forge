import { accountStorageKey } from '../accountStorage.js'
import React, { useState, useCallback, useEffect, useMemo, useRef } from 'react'
import { useLocation, Link, useNavigate } from 'react-router-dom'
import { ReactFlow, Background, Controls, useNodesState, useEdgesState, addEdge, Handle, Position, MiniMap, useReactFlow, ReactFlowProvider } from '@xyflow/react'
import { BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer, Cell } from 'recharts'
import '@xyflow/react/dist/style.css'
import { useAuth } from '../AuthContext.jsx'
import { useLearn } from '../LearnContext.jsx'
import { useHistory } from '../components/canvas/useHistory'
import { useAutosave } from '../components/canvas/useAutosave'
import { useToasts, ToastStack } from '../components/canvas/ToastStack'
import { validateConnection } from '../components/canvas/connectionRules'
import { NodeDetailDrawer } from '../components/canvas/NodeDetailDrawer'
import { VersionHistoryDrawer } from '../components/canvas/VersionHistoryDrawer'
import { TemplateLibraryDrawer } from '../components/canvas/TemplateLibraryDrawer'
import { CanvasTopBar } from '../components/canvas/CanvasTopBar'
import { SourceCodeDrawer } from '../components/canvas/SourceCodeDrawer'
import { CodeExportDrawer } from '../components/canvas/CodeExportDrawer'
import { TEMPLATES } from '../components/canvas/templates'
import '../components/canvas/canvas-extras.css'

// ==================== 节点类型定义（对齐后端 node_catalog 白名单） ====================

/* 五类算子的视觉样式 */
const CATEGORY_STYLE = {
  BACKBONE:   { bg: '#eff6ff', border: '#3b82f6', icon: '🏗️', label: '主干网络' },
  ADAPTER:    { bg: '#f0fdf4', border: '#10b981', icon: '🔌', label: '微调适配' },
  NECK:       { bg: '#fffbeb', border: '#f59e0b', icon: '🔗', label: '特征融合' },
  HEAD:       { bg: '#faf5ff', border: '#8b5cf6', icon: '🎯', label: '任务输出' },
  PROCESSING: { bg: '#f8fafc', border: '#64748b', icon: '⚙️', label: '预处理' },
}

/* 从后端 node_catalog 同步的算子清单（唯一事实来源） */
const CATALOG_NODES = {
  BACKBONE: [
    'SAM_ViT_H', 'SAM_ViT_B', 'MobileSAM', 'FastSAM', 'DINO_v2',
    'Swin_Transformer', 'ViT_Base', 'ResNet50', 'EfficientNetV2',
  ],
  ADAPTER: ['LoRA_Sampler', 'Conv_Adapter', 'IA3', 'AdapterFormer', 'BitFit'],
  NECK: ['Feature_Pyramid', 'BiFPN', 'ASPP', 'PPM', 'PAN'],
  HEAD: [
    'Classification_Head', 'Instance_Segmentor', 'Semantic_Segmentor',
    'YOLO_Detect_Head', 'BBox_Predictor', 'Anomaly_Detector',
    'Keypoint_Detector', 'Mask_Decoder',
  ],
  PROCESSING: ['Resize', 'Normalize', 'Random_Flip', 'NMS'],
}

const MVP_EXECUTION_LEVEL = {
  Resize: 'supported', Normalize: 'supported', Random_Flip: 'supported',
  ResNet50: 'supported', ViT_Base: 'supported', Swin_Transformer: 'supported', EfficientNetV2: 'supported',
  Classification_Head: 'supported', BitFit: 'conditional',
}

const EXECUTABLE_BACKBONES = ['ResNet50', 'ViT_Base', 'Swin_Transformer', 'EfficientNetV2']

function analyzeMvpReadiness(nodes) {
  const names = nodes.map(n => n.data?.label || '')
  const unsupported = names.filter(name => !MVP_EXECUTION_LEVEL[name])
  const backboneCount = names.filter(name => EXECUTABLE_BACKBONES.includes(name)).length
  const missing = [...(backboneCount === 0 ? ['主干网络'] : []), ...(!names.includes('Classification_Head') ? ['Classification_Head'] : [])]
  return { ready: nodes.length > 0 && unsupported.length === 0 && missing.length === 0 && backboneCount === 1, unsupported: [...new Set(unsupported)], missing }
}

/* 向后兼容别名：让旧代码中 nodeColors[type] 仍然可用 */
const nodeColors = CATEGORY_STYLE

/* ReactFlow 节点组件 —— 按类别渲染不同颜色 */
const CatalogNode = ({ data, type, selected }) => {
  const style = CATEGORY_STYLE[type] || CATEGORY_STYLE.BACKBONE
  const { bg, border, icon } = style
  const hasOutput = type !== 'HEAD'  // HEAD 节点作为末端，不提供 source handle
  const shadow = selected ? `0 0 0 3px ${border}40, 0 4px 12px rgba(0,0,0,0.15)` : '0 2px 8px rgba(0,0,0,0.1)'
  return (
    <div style={{
      background: bg, border: `2px solid ${border}`, borderRadius: 12, padding: '10px 14px',
      minWidth: 150, display: 'flex', flexDirection: 'column', gap: 4,
      boxShadow: shadow, transition: 'all 0.2s', cursor: 'grab',
    }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
        <span style={{ fontSize: 18 }}>{icon}</span>
        <div>
          <div style={{ fontSize: 13, fontWeight: 600, color: '#1e293b' }}>{data.label}</div>
          <div style={{ fontSize: 9, color: border, fontWeight: 500 }}>{type}</div>
        </div>
      </div>
      <Handle type="target" position={Position.Left} style={{
        background: '#fff', border: `2.5px solid ${border}`, width: 10, height: 10, borderRadius: '50%',
      }} />
      {hasOutput && (
        <Handle type="source" position={Position.Right} style={{
          background: '#fff', border: `2.5px solid ${border}`, width: 10, height: 10, borderRadius: '50%',
        }} />
      )}
    </div>
  )
}

const nodeTypes = {
  BACKBONE:   (p) => <CatalogNode {...p} type="BACKBONE" />,
  ADAPTER:    (p) => <CatalogNode {...p} type="ADAPTER" />,
  NECK:       (p) => <CatalogNode {...p} type="NECK" />,
  HEAD:       (p) => <CatalogNode {...p} type="HEAD" />,
  PROCESSING: (p) => <CatalogNode {...p} type="PROCESSING" />,
}

// ==================== 空状态组件 ====================
const EmptyCanvasHint = () => (
  <div style={{
    position: 'absolute', inset: 0, display: 'flex', alignItems: 'center', justifyContent: 'center',
    pointerEvents: 'none', zIndex: 1,
  }}>
    <div style={{
      border: '2px dashed #cbd5e1', borderRadius: 16, padding: '40px 60px',
      display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 12,
      background: 'rgba(241,245,249,0.5)',
    }}>
      <span style={{ fontSize: 48 }}>📐</span>
      <div style={{ fontSize: 15, color: '#64748b', fontWeight: 500 }}>拖拽节点到此处开始搭建</div>
      <div style={{ fontSize: 12, color: '#94a3b8' }}>从左侧面板选择节点类型添加到画布</div>
    </div>
  </div>
)

// ==================== 主组件 ====================
export default function Canvas() {
  const { user, token } = useAuth()
  return (
    <ReactFlowProvider>
      <CanvasInner key={`${user?.username}:${token}`} />
    </ReactFlowProvider>
  )
}

function CanvasInner() {
  const { user, token } = useAuth()
  const location = useLocation()
  const urlParams = new URLSearchParams(location.search)
  /* tab 映射：兼容旧 build → workshop */
  const rawTab = urlParams.get('tab') || 'workshop'
  const activeTab = rawTab === 'build' ? 'workshop' : rawTab === 'library' ? 'workshop' : rawTab === 'evaluate' ? 'compare' : rawTab
  const learn = useLearn()

  const [nodes, setNodes, onNodesChange] = useNodesState([])
  const [edges, setEdges, onEdgesChange] = useEdgesState([])
  const [evalResult, setEvalResult] = useState(null)
  const [saveStatus, setSaveStatus] = useState(null)
  const [trackedExperiments, setTrackedExperiments] = useState([])
  const [datasets, setDatasets] = useState([])
  const [selectedDatasetVersion, setSelectedDatasetVersion] = useState('dsv_builtin_cifar10')
  const [datasetUploadLoading, setDatasetUploadLoading] = useState(false)
  const [annotationProjects, setAnnotationProjects] = useState([])
  const [annotationActionLoading, setAnnotationActionLoading] = useState(false)
  const [stageToast, setStageToast] = useState(null) // 全局主线推进 toast
  const [aiReview, setAiReview] = useState(null) // AI 导师点评结果
  const [aiReviewLoading, setAiReviewLoading] = useState(false)
  const [compileResult, setCompileResult] = useState(null)
  const [compileLoading, setCompileLoading] = useState(false)
  const [activeExperiment, setActiveExperiment] = useState(null)
  const [trainingActionLoading, setTrainingActionLoading] = useState(false)
  const [catalogNodes, setCatalogNodes] = useState(CATALOG_NODES)
  const [executionLevels, setExecutionLevels] = useState(MVP_EXECUTION_LEVEL)
  const [activeTemplate, setActiveTemplate] = useState(null)
  const reactFlowWrapper = useRef(null)

  /* ───── 新增：撤销/重做 / 自动保存 / Toast / Drawer 状态 ───── */
  const { toasts, push: pushToast, remove: removeToast } = useToasts()

  // 模型对比只使用真实训练结果，不再以随机模拟值冒充实验指标。
  const compareData = useMemo(() => trackedExperiments
    .filter(item => item.state === 'COMPLETED' && item.metrics)
    .slice(0, 4)
    .map(item => ({
      name: item.title,
      精度: Number(((item.metrics.best_validation_accuracy || 0) * 100).toFixed(2)),
      训练时长: item.metrics.duration_seconds,
      训练损失: item.metrics.final_train_loss,
      可训练参数: item.metrics.trainable_parameters,
    })), [trackedExperiments])

  // 历史快照：镜像 nodes/edges，撤销/重做时回写
  // 关键设计：用 useState 单独存一份"上一帧 + 下一帧"，避免和 useNodesState 的高频变更打架
  const historyRef = useRef({ past: [], future: [] })
  const [historyTick, setHistoryTick] = useState(0) // 仅用来触发 canUndo/canRedo 的 UI 更新
  const isApplyingHistory = useRef(false)

  // 自动保存 hook
  const {
    ready: canvasReady, error: canvasSaveError, savedModels, saveNamed, removeSaved, downloadBackup,
    status: autosaveStatus,
    lastSavedAt,
    saveNow,
    versions,
    restoreVersion,
    removeVersion,
  } = useAutosave({
    nodes, edges, datasetVersion: selectedDatasetVersion, username: user?.username, token,
    onRestore: (draft) => {
      setNodes(draft?.nodes || [])
      setEdges(draft?.edges || [])
      setSelectedDatasetVersion(draft?.datasetVersion || 'dsv_builtin_cifar10')
    },
    onSave: (record) => {
      if (record.reason === 'auto') {
        // 静默，仅顶部状态变化
      } else if (record.reason === 'manual') {
        pushToast({ type: 'success', title: '保存成功', detail: `已记录版本（${record.nodeCount} 节点 / ${record.edgeCount} 连线）`, icon: '💾' })
      }
    },
  })

  // Drawer 状态
  const [detailNodeId, setDetailNodeId] = useState(null)
  const [versionDrawerOpen, setVersionDrawerOpen] = useState(false)
  const [templateDrawerOpen, setTemplateDrawerOpen] = useState(false)
  /* 教研智能体工作台：源码伴读 Drawer（独立于 NodeDetailDrawer） */
  const [sourceDrawerOpen, setSourceDrawerOpen] = useState(false)
  const [sourceNodeType, setSourceNodeType] = useState(null)
  const [codeExportOpen, setCodeExportOpen] = useState(false)

  const detailNode = useMemo(
    () => detailNodeId ? nodes.find((n) => n.id === detailNodeId) : null,
    [detailNodeId, nodes],
  )

  /** 把当前快照入栈（程序化修改时调用，比如 addNode / loadExample 等） */
  const pushHistory = useCallback(() => {
    if (isApplyingHistory.current) return
    historyRef.current.past.push({ nodes, edges })
    if (historyRef.current.past.length > 100) historyRef.current.past.shift()
    historyRef.current.future = []
    setHistoryTick((t) => t + 1)
  }, [nodes, edges])

  const undo = useCallback(() => {
    const prev = historyRef.current.past.pop()
    if (!prev) return
    historyRef.current.future.push({ nodes, edges })
    isApplyingHistory.current = true
    setNodes(prev.nodes)
    setEdges(prev.edges)
    setTimeout(() => { isApplyingHistory.current = false }, 0)
    setHistoryTick((t) => t + 1)
    pushToast({ type: 'info', title: '已撤销', detail: '回到上一步', duration: 1200, icon: '↶' })
  }, [nodes, edges, setNodes, setEdges, pushToast])

  const redo = useCallback(() => {
    const next = historyRef.current.future.pop()
    if (!next) return
    historyRef.current.past.push({ nodes, edges })
    isApplyingHistory.current = true
    setNodes(next.nodes)
    setEdges(next.edges)
    setTimeout(() => { isApplyingHistory.current = false }, 0)
    setHistoryTick((t) => t + 1)
    pushToast({ type: 'info', title: '已重做', detail: '前进一步', duration: 1200, icon: '↷' })
  }, [nodes, edges, setNodes, setEdges, pushToast])

  const canUndo = historyRef.current.past.length > 0
  const canRedo = historyRef.current.future.length > 0
  const { screenToFlowPosition } = useReactFlow()


  // 刷新页面后继续查询同一个实验；终态到达后停止轮询。
  useEffect(() => {
    const experimentId = activeExperiment?.id || localStorage.getItem(`vf_active_experiment_id:${user?.username}`)
    if (!experimentId) return undefined
    const terminal = ['COMPLETED', 'FAILED', 'CANCELLED']
    let stopped = false
    const poll = async () => {
      const token = localStorage.getItem('vf_auth_token') || sessionStorage.getItem('vf_auth_token') || ''
      try {
        const response = await fetch(`/api/v1/experiments/${experimentId}`, { headers: { Authorization: `Bearer ${token}` } })
        if (!response.ok) return
        const result = await response.json()
        if (!stopped) setActiveExperiment(result.data)
        if (terminal.includes(result.data.state)) localStorage.removeItem(`vf_active_experiment_id:${user?.username}`)
      } catch (_) { /* 暂时离线时保留任务 ID，恢复后继续查询 */ }
    }
    poll()
    const timer = setInterval(() => {
      if (!terminal.includes(activeExperiment?.state)) poll()
    }, 1500)
    return () => { stopped = true; clearInterval(timer) }
  }, [activeExperiment?.id, activeExperiment?.state])

  useEffect(() => {
    if (!['record', 'compare'].includes(activeTab)) return
    const token = localStorage.getItem('vf_auth_token') || sessionStorage.getItem('vf_auth_token') || ''
    fetch('/api/v1/experiments', { headers: { Authorization: `Bearer ${token}` } })
      .then(response => response.ok ? response.json() : Promise.reject(new Error('experiments unavailable')))
      .then(result => setTrackedExperiments(result.data || []))
      .catch(() => setTrackedExperiments([]))
  }, [activeTab, activeExperiment?.state])

  const refreshDatasets = useCallback(() => {
    const token = localStorage.getItem('vf_auth_token') || sessionStorage.getItem('vf_auth_token') || ''
    return fetch('/api/v1/datasets', { headers: { Authorization: `Bearer ${token}` } })
      .then(response => response.ok ? response.json() : Promise.reject(new Error('datasets unavailable')))
      .then(result => setDatasets(result.data || []))
      .catch(() => setDatasets([]))
  }, [])

  const refreshAnnotationProjects = useCallback(() => {
    const token = localStorage.getItem('vf_auth_token') || sessionStorage.getItem('vf_auth_token') || ''
    return fetch('/api/v1/annotation-projects', { headers: { Authorization: `Bearer ${token}` } })
      .then(response => response.ok ? response.json() : Promise.reject(new Error('annotations unavailable')))
      .then(result => setAnnotationProjects(result.data || []))
      .catch(() => setAnnotationProjects([]))
  }, [])

  useEffect(() => { refreshDatasets(); refreshAnnotationProjects() }, [refreshDatasets, refreshAnnotationProjects])

  // 后端目录是能力定义的唯一事实来源；离线时使用冻结的 MVP 快照兜底。
  useEffect(() => {
    fetch('/api/v1/node-catalog')
      .then(response => response.ok ? response.json() : Promise.reject(new Error('catalog unavailable')))
      .then(payload => {
        const nextCatalog = {}
        const nextLevels = {}
        Object.entries(payload.catalog || {}).forEach(([category, group]) => {
          nextCatalog[category] = (group.nodes || []).map(node => node.name)
          ;(group.nodes || []).forEach(node => {
            nextLevels[node.name] = node.capabilities?.execution_level || 'teaching_only'
          })
        })
        if (Object.keys(nextCatalog).length > 0) setCatalogNodes(nextCatalog)
        if (Object.keys(nextLevels).length > 0) setExecutionLevels(nextLevels)
      })
      .catch(() => {})
  }, [])

  // Canvas 自动同步到后端黑板（debounce 2s，每次节点/边变动后推送）
  useEffect(() => {
    if (!canvasReady) return
    const urlParams = new URLSearchParams(location.search)
    const sid = urlParams.get('session') || localStorage.getItem(accountStorageKey('vf_session_id', user?.username))
    if (!sid) return
    const timer = setTimeout(async () => {
      try {
        await fetch('/api/canvas/sync', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
          body: JSON.stringify({
            session_id: sid,
            sandbox_config: {
              nodes: nodes.map(n => ({ id: n.id, type: n.type, name: n.data?.label || '', data: {} })),
              edges: edges.map(e => ({ source: e.source, target: e.target })),
            },
          }),
        })
      } catch (_) { /* 静默失败，Canvas 不依赖网络 */ }
    }, 2000)  // 2 秒防抖
    return () => clearTimeout(timer)
  }, [nodes, edges, canvasReady, token])

  const onConnect = useCallback((params) => {
    // ── 非法连线校验 ──
    const sourceNode = nodes.find((n) => n.id === params.source)
    const targetNode = nodes.find((n) => n.id === params.target)
    const result = validateConnection({
      source: params.source,
      target: params.target,
      sourceType: sourceNode?.type,
      targetType: targetNode?.type,
      edges,
      nodes,
    })
    if (result.level === 'error' || !result.ok) {
      pushToast({ type: 'error', title: '连线被拒绝', detail: result.message, icon: '🚫', duration: 3000 })
      return
    }
    pushHistory()
    setEdges((eds) => addEdge({ ...params, animated: true, style: { stroke: '#3b82f6', strokeWidth: 2 } }, eds))
    if (result.level === 'warning') {
      pushToast({ type: 'warning', title: '连线建议', detail: result.message, icon: '⚠️', duration: 3000 })
    }
  }, [setEdges, nodes, edges, pushHistory, pushToast])

  // 共用的添加节点逻辑；可指定坐标（拖拽场景）或随机坐标（点击场景）
  const addNodeAt = useCallback((type, label, position) => {
    pushHistory()
    const newNode = {
      id: `node-${Date.now()}-${Math.floor(Math.random() * 1000)}`,
      type,
      data: { label, executionLevel: executionLevels[label] || 'teaching_only' },
      position: position || { x: 240 + Math.random() * 120, y: 140 + Math.random() * 120 },
    }
    setNodes((prev) => [...prev, newNode])
  }, [setNodes, pushHistory, executionLevels])

  // 点击侧栏按钮时的兜底：默认位置加入
  const addNode = (type, label) => addNodeAt(type, label)

  // 拖拽到画布：HTML5 drop 事件
  const onDragOver = useCallback((event) => {
    event.preventDefault()
    event.dataTransfer.dropEffect = 'move'
  }, [])

  const onDrop = useCallback((event) => {
    event.preventDefault()
    const payload = event.dataTransfer.getData('application/reactflow')
    if (!payload) return
    // payload 格式: "CATEGORY:NODE_NAME"（如 "BACKBONE:SAM_ViT_H"）
    const [category, nodeName] = payload.split(':')
    if (!category || !CATEGORY_STYLE[category]) return
    const position = screenToFlowPosition({
      x: event.clientX,
      y: event.clientY,
    })
    addNodeAt(category, nodeName, position)
  }, [screenToFlowPosition, addNodeAt])

  const clearCanvas = () => {
    if (nodes.length === 0 && edges.length === 0) return
    pushHistory()
    setNodes([])
    setEdges([])
    setActiveTemplate(null)
    setEvalResult(null)
    pushToast({ type: 'info', title: '画布已清空', icon: '🗑', duration: 1500 })
  }

  /** 从模板库加载 */
  const loadTemplate = useCallback((tpl) => {
    pushHistory()
    // 给节点 id 加一个时间戳后缀，避免与画布上现有 id 冲突
    const stamp = Date.now()
    const map = {}
    const newNodes = tpl.nodes.map((n) => {
      const newId = `${n.id}-${stamp}`
      map[n.id] = newId
      return { ...n, id: newId }
    })
    const newEdges = tpl.edges.map((e) => ({
      ...e,
      id: `${e.id}-${stamp}`,
      source: map[e.source],
      target: map[e.target],
    }))
    setNodes(newNodes)
    setEdges(newEdges)
    setActiveTemplate({ id: tpl.id, name: tpl.name, goal: tpl.goal, task: tpl.task, level: tpl.level, checkpoints: tpl.checkpoints || [], executable: tpl.executable })
    setEvalResult(null)
    setTemplateDrawerOpen(false)
    pushToast({
      type: 'success',
      title: '模板已加载',
      detail: `${tpl.name} · ${tpl.nodes.length} 节点 / ${tpl.edges.length} 连线`,
      icon: '📚',
    })
  }, [setNodes, setEdges, pushHistory, pushToast])

  /** 从版本记录恢复 */
  const restoreFromVersion = useCallback((v) => {
    pushHistory()
    setCompileResult(null)
    setEvalResult(null)
    setActiveTemplate(null)
    setNodes(v.nodes)
    setEdges(v.edges)
    setSelectedDatasetVersion(v.datasetVersion || 'dsv_builtin_cifar10')
    setVersionDrawerOpen(false)
    pushToast({
      type: 'info',
      title: '已恢复版本',
      detail: `${v.nodeCount} 节点 / ${v.edgeCount} 连线`,
      icon: '↺',
    })
  }, [setNodes, setEdges, pushHistory, pushToast])

  /** 手动保存：复用 useAutosave 的 saveNow，并触发"主线推进 toast"（保留原有行为） */
  const handleManualSave = useCallback(async () => {
    if (nodes.length === 0) {
      pushToast({ type: 'warning', title: '画布为空', detail: '请先添加节点再保存', icon: '⚠️' })
      return
    }
    if (!await saveNow('manual')) return
    // 保存画布是实践行为，不直接等同于已经掌握相关知识。
    setStageToast({
      icon: '✅',
      title: '模型草稿已保存',
      detail: '可继续预编译、导出代码或运行实验；Evaluator 会结合后续证据更新画像。',
    })
    setTimeout(() => setStageToast(null), 3500)
  }, [nodes, edges, saveNow, learn, pushToast])

  // 🚨 核心修改 1：真正的后端评估（节点类型已对齐 node_catalog 白名单）
  const evaluateModel = async () => {
    if (nodes.length === 0) { setEvalResult({ valid: false, score: '0%', suggest: '❌ 画布为空，请先添加节点' }); return }
    if (edges.length === 0) { setEvalResult({ valid: false, score: '0%', suggest: '⚠️ 请连接节点完成模型搭建' }); return }

    setEvalResult({ valid: true, score: '计算中...', suggest: '⏳ 评估智能体正在分析拓扑结构...' })

    try {
      const urlParams = new URLSearchParams(location.search)
      const sessionFromUrl = urlParams.get('session') || ''
      const payload = {
        session_id: sessionFromUrl || localStorage.getItem(accountStorageKey('vf_session_id', user?.username)) || 'canvas_' + Date.now().toString(36),
        user_intent: "评估当前画板配置",
        experiment_id: activeExperiment?.id || localStorage.getItem(`vf_active_experiment_id:${user?.username}`) || null,
        sandbox_config: {
          nodes: nodes.map(n => ({
            id: n.id,
            type: n.type,           // 已经是 BACKBONE / HEAD / NECK / ADAPTER / PROCESSING
            name: n.data.label,      // 算子名如 SAM_ViT_H、ResNet50 等
            data: {}
          })),
          edges: edges.map(e => ({
            source: e.source,
            target: e.target
          }))
        }
      }

      const response = await fetch('/api/v1/agent/evaluate', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
        body: JSON.stringify(payload)
      });

      const resJson = await response.json();

      if (resJson.status === "success") {
        const data = resJson.data;
        setEvalResult({
          valid: data.is_valid,
          score: data.estimated_metrics?.optimized_value || 'N/A',
          suggest: data.is_valid ? '✅ 模型结构合理，评估完成' : '⚠️ 模型结构存在逻辑问题',
          details: data.feedback,
          validation: data.validation_details,
        });
      } else {
        setEvalResult({ valid: false, score: 'N/A', suggest: `❌ 评估失败: ${resJson.message}` });
      }
    } catch (error) {
      setEvalResult({ valid: false, score: 'N/A', suggest: `❌ 网络错误: ${error.message}` });
    }
  }

  const compileMvp = async () => {
    setCompileLoading(true)
    setCompileResult(null)
    try {
      let canvasId = localStorage.getItem(`vf_canvas_id:${user?.username}`)
      if (!canvasId) {
        canvasId = `can_${Date.now().toString(36)}`
        localStorage.setItem(`vf_canvas_id:${user?.username}`, canvasId)
      }
      const payload = {
        canvas: {
          schema_version: 'canvas.v1',
          canvas_id: canvasId,
          canvas_revision: 1,
          task_type: 'image_classification',
          dataset_version_id: selectedDatasetVersion,
          nodes: nodes.map(node => ({
            id: node.id,
            type: node.type,
            name: node.data?.label,
            spec_version: '1.0',
            params: node.data?.params || {},
            ui: { position: node.position || { x: 0, y: 0 } },
          })),
          edges: edges.map((edge, index) => ({
            id: edge.id || `edge_${index}`,
            source: edge.source,
            target: edge.target,
            source_handle: 'output',
            target_handle: 'input',
          })),
        },
        training: {},
      }
      const response = await fetch('/api/v1/canvases/compile', {
        method: 'POST', headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${localStorage.getItem('vf_auth_token') || sessionStorage.getItem('vf_auth_token') || ''}`,
        }, body: JSON.stringify(payload),
      })
      const result = await response.json()
      if (!response.ok) throw new Error(`${result.error_code || 'COMPILE_FAILED'}：${result.message || '预编译失败'}`)
      setCompileResult(result.data)
      pushToast({ type: 'success', title: '预编译通过', detail: `配置摘要 ${result.data.experiment_spec.config_hash.slice(0, 20)}…`, icon: '✅' })
    } catch (error) {
      setCompileResult({ error: error.message })
      pushToast({ type: 'error', title: '预编译未通过', detail: error.message, icon: '🚫', duration: 4000 })
    } finally {
      setCompileLoading(false)
    }
  }

  const uploadDataset = async (file) => {
    if (!file) return
    setDatasetUploadLoading(true)
    const token = localStorage.getItem('vf_auth_token') || sessionStorage.getItem('vf_auth_token') || ''
    const form = new FormData()
    form.append('name', file.name.replace(/\.zip$/i, ''))
    form.append('source_format', 'imagenet_with_subset_dirs')
    form.append('archive', file)
    try {
      const response = await fetch('/api/v1/datasets/upload', { method: 'POST', headers: { Authorization: `Bearer ${token}` }, body: form })
      const result = await response.json()
      if (!response.ok) throw new Error(result.detail?.message || result.detail || '上传失败')
      const version = result.data.version
      setSelectedDatasetVersion(version.id)
      localStorage.setItem(`vf_dataset_version_id:${user?.username}`, version.id)
      setCompileResult(null)
      await refreshDatasets()
      pushToast({ type: 'success', title: '数据集已就绪', detail: `${version.class_names.length} 类 · ${version.quality_report.image_count} 张图片`, icon: '🗂️' })
    } catch (error) {
      pushToast({ type: 'error', title: '数据集导入失败', detail: String(error.message || error), icon: '🚫', duration: 5000 })
    } finally {
      setDatasetUploadLoading(false)
    }
  }

  const createAnnotationProject = async () => {
    if (!selectedDataset) return
    setAnnotationActionLoading(true)
    try {
      const token = localStorage.getItem('vf_auth_token') || sessionStorage.getItem('vf_auth_token') || ''
      const response = await fetch('/api/v1/annotation-projects', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
        body: JSON.stringify({ source_version_id: selectedDataset.id, title: `${selectedDataset.datasetName} · 分类复核` }),
      })
      const result = await response.json()
      if (!response.ok) throw new Error(result.detail?.message || result.detail || '标注项目创建失败')
      await refreshAnnotationProjects()
      window.open(result.data.label_studio_url, '_blank', 'noopener,noreferrer')
      pushToast({ type: 'success', title: '标注项目已创建', detail: '已在新窗口打开 Label Studio', icon: '🏷️' })
    } catch (error) {
      pushToast({ type: 'error', title: '无法创建标注项目', detail: String(error.message || error), icon: '🚫', duration: 5000 })
    } finally {
      setAnnotationActionLoading(false)
    }
  }

  const syncAnnotationProject = async (project) => {
    setAnnotationActionLoading(true)
    try {
      const token = localStorage.getItem('vf_auth_token') || sessionStorage.getItem('vf_auth_token') || ''
      const response = await fetch(`/api/v1/annotation-projects/${project.id}/sync`, {
        method: 'POST', headers: { Authorization: `Bearer ${token}` },
      })
      const result = await response.json()
      if (!response.ok) throw new Error(result.detail?.message || result.detail || '标注同步失败')
      const version = result.data.version
      await Promise.all([refreshDatasets(), refreshAnnotationProjects()])
      setSelectedDatasetVersion(version.id)
      localStorage.setItem(`vf_dataset_version_id:${user?.username}`, version.id)
      setCompileResult(null)
      pushToast({
        type: 'success',
        title: result.data.created === false ? '标注内容没有变化' : '标注已生成新版本',
        detail: result.data.created === false ? `继续使用数据集 v${version.version_number}` : `数据集 v${version.version_number} 已可用于训练`,
        icon: '✅',
      })
    } catch (error) {
      pushToast({ type: 'error', title: '标注同步失败', detail: String(error.message || error), icon: '🚫', duration: 5000 })
    } finally {
      setAnnotationActionLoading(false)
    }
  }

  const startTraining = async () => {
    if (!compileResult?.normalized_canvas) return
    setTrainingActionLoading(true)
    try {
      const token = localStorage.getItem('vf_auth_token') || sessionStorage.getItem('vf_auth_token') || ''
      const response = await fetch('/api/v1/experiments', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
        body: JSON.stringify({ title: '图像分类 MVP 实验', canvas: compileResult.normalized_canvas, training: compileResult.experiment_spec.training }),
      })
      const result = await response.json()
      if (!response.ok) throw new Error(result.detail?.message || result.detail || '训练任务创建失败')
      const experiment = { id: result.data.experiment_id, state: result.data.state, progress: 0 }
      setActiveExperiment(experiment)
      localStorage.setItem(`vf_active_experiment_id:${user?.username}`, experiment.id)
      pushToast({ type: 'success', title: '训练任务已入队', detail: experiment.id, icon: '🚀' })
    } catch (error) {
      pushToast({ type: 'error', title: '无法启动训练', detail: String(error.message || error), icon: '🚫' })
    } finally {
      setTrainingActionLoading(false)
    }
  }

  const cancelTraining = async () => {
    if (!activeExperiment?.id) return
    setTrainingActionLoading(true)
    const token = localStorage.getItem('vf_auth_token') || sessionStorage.getItem('vf_auth_token') || ''
    try {
      const response = await fetch(`/api/v1/experiments/${activeExperiment.id}/cancel`, { method: 'POST', headers: { Authorization: `Bearer ${token}` } })
      const result = await response.json()
      if (!response.ok) throw new Error(result.detail || '取消失败')
      setActiveExperiment(result.data)
    } catch (error) {
      pushToast({ type: 'error', title: '取消失败', detail: String(error.message || error), icon: '🚫' })
    } finally {
      setTrainingActionLoading(false)
    }
  }

  const saveCurrentModel = async () => {
    if (!nodes.length) return
    if (await saveNamed()) {
      setSaveStatus('success')
      pushToast({ type: 'success', title: '画布已保存到账号', detail: '已保留节点参数、位置与连线，可在画布列表继续编辑。' })
      setTimeout(() => setSaveStatus(null), 2000)
    }
  }

  /* 🤖 AI 导师点评：调用后端真实评估 API，获取 LLM 生成的自然语言反馈 */
  const requestAiReview = async () => {
    if (nodes.length === 0) {
      setAiReview({ text: '画布是空的。先从左侧节点库拖入一个 BACKBONE 主干网络（如 SAM_ViT_B）开始吧。' })
      return
    }
    setAiReviewLoading(true)
    try {
      const urlParams = new URLSearchParams(location.search)
      const sessionFromUrl = urlParams.get('session') || ''
      const payload = {
        session_id: sessionFromUrl || localStorage.getItem(accountStorageKey('vf_session_id', user?.username)) || 'canvas_' + Date.now().toString(36),
        user_intent: "请点评当前画板配置",
        experiment_id: activeExperiment?.id || localStorage.getItem(`vf_active_experiment_id:${user?.username}`) || null,
        sandbox_config: {
          nodes: nodes.map(n => ({
            id: n.id,
            type: n.type,
            name: n.data.label,
            data: {}
          })),
          edges: edges.map(e => ({ source: e.source, target: e.target }))
        }
      }
      const response = await fetch('/api/v1/agent/evaluate', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
        body: JSON.stringify(payload)
      })
      const resJson = await response.json()
      if (resJson.status === 'success' && resJson.data?.feedback?.llm_summary) {
        setAiReview({ text: resJson.data.feedback.llm_summary })
      } else if (resJson.data?.feedback) {
        // 没有 LLM 摘要时，拼接规则评估结果
        const fb = resJson.data.feedback
        const parts = []
        if (fb.strengths?.length) parts.push('✅ ' + fb.strengths.join(' '))
        if (fb.warnings?.length) parts.push('⚠️ ' + fb.warnings.join(' '))
        if (fb.learning_suggestions?.length) parts.push('💡 ' + fb.learning_suggestions.join(' '))
        setAiReview({ text: parts.join('\n\n') || '评估完成，暂无详细反馈。' })
      } else {
        setAiReview({ text: `评估完成。共 ${nodes.length} 个节点 / ${edges.length} 条连线。` })
      }
    } catch (error) {
      setAiReview({ text: `❌ AI 导师暂时不可用: ${error.message}` })
    } finally {
      setAiReviewLoading(false)
    }
  }

  /* 当前画布只作为实践证据，由服务端 Evaluator 结合其他证据更新画像。 */
  const syncFeedbackNow = async () => {
    const sessionId = new URLSearchParams(location.search).get('session') || localStorage.getItem(accountStorageKey('vf_session_id', user?.username))
    const token = localStorage.getItem('vf_auth_token') || sessionStorage.getItem('vf_auth_token') || ''
    if (!sessionId || !token) {
      pushToast({ type: 'warning', title: '无法更新画像', detail: '请先登录并进入一个学习会话。', icon: '⚠️' })
      return
    }
    setSaveStatus('feedback-loading')
    try {
      const response = await fetch(`/api/learner-profile/${encodeURIComponent(sessionId)}/evaluate`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
        body: JSON.stringify({ answers: [] }),
      })
      const result = await response.json().catch(() => ({}))
      if (!response.ok) throw new Error(result.detail || '画像更新失败')
      learn.replaceLearnerPortrait?.(result.profile)
      setSaveStatus('feedback')
      pushToast({ type: 'success', title: 'Evaluator 已更新画像', detail: result.profile.aiReview?.next || '已结合当前画布证据重新判断。', icon: '📈', duration: 4000 })
    } catch (error) {
      setSaveStatus(null)
      pushToast({ type: 'error', title: '画像更新失败', detail: String(error.message || error), icon: '🚫' })
      return
    }
    setTimeout(() => setSaveStatus(null), 2200)
  }

  const navigate = useNavigate()
  const loadSavedModel = (model) => {
    pushHistory()
    setCompileResult(null)
    setActiveTemplate(null)
    setNodes(model.nodes)
    setEdges(model.edges)
    setSelectedDatasetVersion(model.datasetVersion || 'dsv_builtin_cifar10')
    setEvalResult(null)
    navigate('/canvas')
    pushToast({ type: 'info', title: '已加载画布', detail: model.name, icon: '📦', duration: 1500 })
  }

  /** 节点更新（来自 Drawer） */
  const handleNodeChange = useCallback((id, patch) => {
    pushHistory()
    setNodes((prev) => prev.map((n) => (n.id === id ? { ...n, ...patch } : n)))
  }, [setNodes, pushHistory])

  /** 删除节点（来自 Drawer） */
  const handleNodeDelete = useCallback((id) => {
    pushHistory()
    setNodes((prev) => prev.filter((n) => n.id !== id))
    setEdges((prev) => prev.filter((e) => e.source !== id && e.target !== id))
    setDetailNodeId(null)
    pushToast({ type: 'info', title: '节点已删除', icon: '🗑', duration: 1500 })
  }, [setNodes, setEdges, pushHistory, pushToast])

  const deleteSavedModel = async (id) => { await removeSaved(id) }

  const nodeTypeDist = useMemo(() => {
    const categories = ['BACKBONE', 'ADAPTER', 'NECK', 'HEAD', 'PROCESSING']
    const dist = {}
    categories.forEach(c => { dist[c] = 0 })
    nodes.forEach(n => {
      if (dist[n.type] !== undefined) dist[n.type]++
    })
    return categories.map(cat => ({
      type: cat,
      count: dist[cat],
      label: CATEGORY_STYLE[cat]?.label || cat,
      icon: CATEGORY_STYLE[cat]?.icon || '',
      color: CATEGORY_STYLE[cat]?.border || '#94a3b8',
    }))
  }, [nodes])

  const TabNav = () => null

  const LeftPanel = () => {
    const [openGroups, setOpenGroups] = useState(['BACKBONE', 'ADAPTER', 'NECK', 'HEAD', 'PROCESSING'])
    const toggleGroup = (key) => {
      setOpenGroups(prev => prev.includes(key) ? prev.filter(k => k !== key) : [...prev, key])
    }

    // 渲染单个算子按钮
    const renderNodeBtn = (category, nodeName) => {
      const style = CATEGORY_STYLE[category]
      if (!style) return null
      const payload = `${category}:${nodeName}`  // 拖拽时传递的数据
      return (
        <div
          key={`${category}:${nodeName}`}
          draggable
          onDragStart={(e) => {
            e.dataTransfer.setData('application/reactflow', payload)
            e.dataTransfer.effectAllowed = 'move'
          }}
          onClick={() => addNode(category, nodeName)}
          title={`${category} · ${nodeName} —— 拖到画布或点击添加`}
          style={{
            display: 'flex', alignItems: 'center', gap: 6,
            padding: '6px 8px', borderRadius: 6,
            border: '1px solid #e2e8f0', borderLeft: `3px solid ${style.border}`,
            background: '#fff', cursor: 'grab', fontSize: 11,
            transition: 'all 0.15s',
          }}
          onMouseEnter={e => { e.currentTarget.style.background = style.bg }}
          onMouseLeave={e => { e.currentTarget.style.background = '#fff' }}
        >
          <span style={{ fontSize: 13 }}>{style.icon}</span>
          <span style={{ fontWeight: 600, color: '#1e293b', flex: 1, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{nodeName}</span>
        </div>
      )
    }

    return (
      <div style={{ background: '#fff', borderRadius: 12, padding: '14px 10px', overflowY: 'auto', boxShadow: '0 1px 3px rgba(0,0,0,0.05)' }}>
        <h3 style={{ fontSize: 13, fontWeight: 700, color: '#1e293b', marginBottom: 6, padding: '0 6px' }}>📦 算子库</h3>
        <div style={{ fontSize: 10, color: '#94a3b8', marginBottom: 10, padding: '0 6px' }}>按住拖拽到画布 · 点击也可添加</div>

        {Object.entries(catalogNodes).map(([category, nodeNames]) => {
          const style = CATEGORY_STYLE[category]
          const isOpen = openGroups.includes(category)
          return (
            <div key={category} style={{ marginBottom: 4 }}>
              <div
                onClick={() => toggleGroup(category)}
                style={{
                  display: 'flex', alignItems: 'center', justifyContent: 'space-between',
                  padding: '7px 8px', borderRadius: 8, cursor: 'pointer', userSelect: 'none',
                  background: isOpen ? style.bg : 'transparent',
                  transition: 'all 0.2s',
                }}
                onMouseEnter={e => { if (!isOpen) e.currentTarget.style.background = '#f8fafc' }}
                onMouseLeave={e => { if (!isOpen) e.currentTarget.style.background = 'transparent' }}
              >
                <span style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                  <span style={{ fontSize: 14 }}>{style.icon}</span>
                  <span style={{ fontSize: 12, fontWeight: 700, color: style.border }}>{category}</span>
                  <span style={{ fontSize: 10, color: '#94a3b8' }}>({nodeNames.length})</span>
                </span>
                <span style={{
                  fontSize: 10, color: '#94a3b8',
                  transform: isOpen ? 'rotate(90deg)' : 'rotate(0deg)',
                  transition: '0.2s',
                }}>▶</span>
              </div>

              {isOpen && (
                <div style={{ display: 'flex', flexDirection: 'column', gap: 3, padding: '2px 0 4px 6px' }}>
                  {nodeNames.map(name => renderNodeBtn(category, name))}
                </div>
              )}
            </div>
          )
        })}

        <div style={{ height: 1, background: '#e8ecf1', margin: '10px 0' }}></div>

        <h3 style={{ fontSize: 13, fontWeight: 700, color: '#1e293b', marginBottom: 10, padding: '0 6px' }}>📌 模板</h3>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
          <button onClick={() => setTemplateDrawerOpen(true)} style={{
            width: '100%', padding: '10px', borderRadius: 10, border: 'none',
            background: '#f0fdf4', color: '#10b981', fontSize: 12, fontWeight: 600,
            cursor: 'pointer', display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 6,
          }}>📚 选择示例模型</button>
          <button onClick={clearCanvas} style={{
            width: '100%', padding: '10px', borderRadius: 10, border: 'none',
            background: '#fef2f2', color: '#ef4444', fontSize: 12, fontWeight: 600,
            cursor: 'pointer', display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 6,
          }}>🗑️ 清空画布</button>
        </div>
      </div>
    )
  }

  const mvpReadiness = analyzeMvpReadiness(nodes)
  const uploadedVersions = datasets.flatMap(dataset => (dataset.versions || [])
    .filter(version => version.status === 'READY' && version.task_type === 'image_classification')
    .map(version => ({ ...version, datasetName: dataset.name })))
  const selectedDataset = uploadedVersions.find(version => version.id === selectedDatasetVersion)
  const selectedAnnotationProject = annotationProjects.find(project => project.source_version_id === selectedDatasetVersion)

  const RightPanel = () => (
    <div style={{ background: '#fff', borderRadius: 12, padding: '14px 12px', overflowY: 'auto', boxShadow: '0 1px 3px rgba(0,0,0,0.05)' }}>
      {/* 📖 教研智能体工作台入口 —— 让用户随时知道有源码伴读（白系风格） */}
      <button
        onClick={() => { setSourceNodeType(detailNode?.type || null); setSourceDrawerOpen(true) }}
        title="教研智能体 · 源码伴读"
        style={{
          width: '100%', marginBottom: 10, padding: '9px 10px', borderRadius: 10,
          background: '#ffffff',
          color: '#3b82f6', border: '1px solid #bfdbfe',
          fontSize: 12, fontWeight: 700, cursor: 'pointer',
          display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 6,
          boxShadow: '0 1px 2px rgba(15,23,42,0.04)',
        }}
        onMouseEnter={(e) => { e.currentTarget.style.background = '#eff6ff' }}
        onMouseLeave={(e) => { e.currentTarget.style.background = '#ffffff' }}
      >
        <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
          <span style={{ fontSize: 14 }}>📖</span>
          源码伴读
        </span>
        <span style={{
          fontSize: 9, padding: '1px 6px', borderRadius: 4,
          background: '#dbeafe', color: '#1d4ed8', fontWeight: 700,
        }}>教研</span>
      </button>

      <h3 style={{ fontSize: 13, fontWeight: 700, color: '#1e293b', marginBottom: 10 }}>⚙️ 操作</h3>
      {activeTemplate && <div style={{ marginBottom: 10, padding: 10, borderRadius: 10, background: '#f5f3ff', border: '1px solid #ddd6fe' }}>
        <div style={{ fontSize: 11, fontWeight: 700, color: '#5b21b6', marginBottom: 4 }}>📚 {activeTemplate.name}</div>
        <div style={{ fontSize: 10, color: '#6b7280', lineHeight: 1.55, marginBottom: 5 }}>{activeTemplate.goal}</div>
        <div style={{ fontSize: 9, color: '#7c3aed', marginBottom: activeTemplate.checkpoints.length ? 5 : 0 }}>{activeTemplate.task} · {activeTemplate.level}</div>
        {activeTemplate.checkpoints.map((item, index) => <div key={item} style={{ fontSize: 9, lineHeight: 1.5, color: '#475569' }}>{index + 1}. {item}</div>)}
      </div>}
      <div style={{ marginBottom: 10, padding: 10, borderRadius: 10, background: '#f8fafc', border: '1px solid #e2e8f0' }}>
        <div style={{ fontSize: 11, fontWeight: 700, color: '#334155', marginBottom: 6 }}>🗂️ 训练数据集</div>
        <select value={selectedDatasetVersion} onChange={(event) => {
          setSelectedDatasetVersion(event.target.value)
          localStorage.setItem(`vf_dataset_version_id:${user?.username}`, event.target.value)
          setCompileResult(null)
        }} style={{ width: '100%', padding: '6px', border: '1px solid #cbd5e1', borderRadius: 6, fontSize: 10, background: '#fff', marginBottom: 6 }}>
          <option value="dsv_builtin_cifar10">内置 CIFAR-10 演示集</option>
          {uploadedVersions.map(version => <option key={version.id} value={version.id}>{version.datasetName} · v{version.version_number}</option>)}
        </select>
        <label style={{ display: 'block', padding: '6px', borderRadius: 6, textAlign: 'center', background: '#e0f2fe', color: '#0369a1', fontSize: 10, cursor: datasetUploadLoading ? 'wait' : 'pointer' }}>
          {datasetUploadLoading ? '正在安全检查与转换…' : '上传 ImageFolder ZIP'}
          <input type="file" accept=".zip,application/zip" disabled={datasetUploadLoading} onChange={event => uploadDataset(event.target.files?.[0])} style={{ display: 'none' }} />
        </label>
        {selectedDataset && <div style={{ marginTop: 6, fontSize: 9, color: '#64748b', lineHeight: 1.5 }}>
          {selectedDataset.class_names.length} 类 · {selectedDataset.quality_report?.image_count || 0} 张 · {Object.entries(selectedDataset.subset_stats || {}).map(([key, value]) => `${key}:${value}`).join(' / ')}
        </div>}
        {selectedDataset && <div style={{ display: 'flex', gap: 5, marginTop: 7 }}>
          {selectedAnnotationProject ? <>
            <button onClick={() => window.open(selectedAnnotationProject.label_studio_url, '_blank', 'noopener,noreferrer')} style={{ flex: 1, padding: 6, borderRadius: 6, border: '1px solid #c4b5fd', background: '#f5f3ff', color: '#6d28d9', fontSize: 9, cursor: 'pointer' }}>继续标注</button>
            <button onClick={() => syncAnnotationProject(selectedAnnotationProject)} disabled={annotationActionLoading} style={{ flex: 1, padding: 6, borderRadius: 6, border: 'none', background: annotationActionLoading ? '#cbd5e1' : '#7c3aed', color: '#fff', fontSize: 9, cursor: annotationActionLoading ? 'wait' : 'pointer' }}>{annotationActionLoading ? '处理中…' : '同步为新版本'}</button>
          </> : <button onClick={createAnnotationProject} disabled={annotationActionLoading} style={{ width: '100%', padding: 6, borderRadius: 6, border: '1px solid #c4b5fd', background: '#f5f3ff', color: '#6d28d9', fontSize: 9, cursor: annotationActionLoading ? 'wait' : 'pointer' }}>{annotationActionLoading ? '正在创建…' : '🏷️ 送到 Label Studio 标注'}</button>}
        </div>}
      </div>
      <button onClick={compileMvp} disabled={!mvpReadiness.ready || compileLoading} style={{
        width: '100%', padding: '9px 6px', borderRadius: 10, border: 'none', marginBottom: 8,
        background: mvpReadiness.ready && !compileLoading ? '#0f766e' : '#cbd5e1', color: '#fff',
        fontSize: 12, fontWeight: 700, cursor: mvpReadiness.ready && !compileLoading ? 'pointer' : 'not-allowed',
      }}>{compileLoading ? '⏳ 正在预编译…' : '⚙️ 生成执行配置'}</button>
      {compileResult && !compileResult.error && (
        <div style={{ marginBottom: 10, padding: 9, borderRadius: 8, background: '#ecfdf5', color: '#065f46', fontSize: 10, lineHeight: 1.5 }}>
          <strong>ExperimentSpec v1 已生成</strong><br />
          配置摘要：{compileResult.experiment_spec.config_hash.slice(0, 22)}…<br />
          可训练参数：{compileResult.estimated.trainable_parameters.toLocaleString()}
        </div>
      )}
      {compileResult?.generated_project && (
        <button onClick={() => setCodeExportOpen(true)} style={{
          width: '100%', padding: '9px 6px', borderRadius: 10, border: '1px solid #93c5fd', marginBottom: 8,
          background: '#eff6ff', color: '#1d4ed8', fontSize: 12, fontWeight: 700, cursor: 'pointer',
        }}>🧑‍💻 查看 / 导出 PyTorch 工程</button>
      )}
      {compileResult && !compileResult.error && !activeExperiment && (
        <button onClick={startTraining} disabled={trainingActionLoading} style={{
          width: '100%', padding: '9px 6px', borderRadius: 10, border: 'none', marginBottom: 10,
          background: '#7c3aed', color: '#fff', fontSize: 12, fontWeight: 700,
          cursor: trainingActionLoading ? 'wait' : 'pointer',
        }}>{trainingActionLoading ? '正在创建任务…' : '🚀 启动真实训练'}</button>
      )}
      {activeExperiment && (
        <div style={{ marginBottom: 10, padding: 10, borderRadius: 8, background: '#f5f3ff', color: '#5b21b6', fontSize: 10, lineHeight: 1.6 }}>
          <strong>训练状态：{activeExperiment.state}</strong>
          <div style={{ height: 5, margin: '6px 0', borderRadius: 99, background: '#ddd6fe', overflow: 'hidden' }}>
            <div style={{ width: `${activeExperiment.progress || 0}%`, height: '100%', background: '#7c3aed', transition: 'width .3s' }} />
          </div>
          进度：{Math.round(activeExperiment.progress || 0)}%
          {activeExperiment.metrics?.best_validation_accuracy != null && <><br />最佳验证准确率：{(activeExperiment.metrics.best_validation_accuracy * 100).toFixed(1)}%</>}
          {activeExperiment.error && <><br /><span style={{ color: '#b91c1c' }}>{activeExperiment.error.code}：{activeExperiment.error.message}</span></>}
          {!['COMPLETED', 'FAILED', 'CANCELLED'].includes(activeExperiment.state) && (
            <button onClick={cancelTraining} disabled={trainingActionLoading} style={{ display: 'block', marginTop: 7, padding: '4px 8px', border: '1px solid #fca5a5', borderRadius: 6, background: '#fff', color: '#dc2626', cursor: 'pointer', fontSize: 10 }}>取消训练</button>
          )}
          {['COMPLETED', 'FAILED', 'CANCELLED'].includes(activeExperiment.state) && (
            <button onClick={() => setActiveExperiment(null)} style={{ display: 'block', marginTop: 7, padding: '4px 8px', border: '1px solid #c4b5fd', borderRadius: 6, background: '#fff', color: '#6d28d9', cursor: 'pointer', fontSize: 10 }}>开始新实验</button>
          )}
        </div>
      )}
      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8, marginBottom: 8 }}>
        <button onClick={evaluateModel} style={{
          padding: '10px 6px', borderRadius: 10, border: 'none', background: '#eff6ff', color: '#3b82f6',
          fontSize: 12, fontWeight: 600, cursor: 'pointer', display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 4,
        }}>🔍 检查模型</button>
        <button onClick={saveCurrentModel} style={{
          padding: '10px 6px', borderRadius: 10, border: 'none', background: '#f0fdf4', color: '#10b981',
          fontSize: 12, fontWeight: 600, cursor: 'pointer', display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 4,
        }}>💾 保存画布</button>
      </div>
      <button onClick={syncFeedbackNow} style={{
        width: '100%', padding: '9px 6px', borderRadius: 10, border: 'none',
        background: 'linear-gradient(90deg, #8b5cf6, #3b82f6)',
        color: '#fff', fontSize: 12, fontWeight: 700, cursor: 'pointer',
        display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 4, marginBottom: 8,
        boxShadow: '0 2px 8px rgba(139,92,246,0.3)',
      }}>🔗 联动学情评估（基于画布）</button>

      {/* 🤖 AI 导师点评按钮 —— 体现 LLM 应用点 */}
      <button onClick={requestAiReview} disabled={aiReviewLoading} style={{
        width: '100%', padding: '9px 6px', borderRadius: 10, border: 'none',
        background: aiReviewLoading ? '#cbd5e1' : 'linear-gradient(90deg, #f59e0b, #ef4444)',
        color: '#fff', fontSize: 12, fontWeight: 700,
        cursor: aiReviewLoading ? 'wait' : 'pointer',
        display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 4, marginBottom: 12,
        boxShadow: aiReviewLoading ? 'none' : '0 2px 8px rgba(245,158,11,0.3)',
      }}>{aiReviewLoading ? '🤖 AI 导师分析中...' : '🤖 让 AI 导师点评画布'}</button>

      {/* AI 导师点评结果卡 */}
      {aiReview && (
        <div style={{
          marginBottom: 12, padding: '12px 12px',
          background: 'linear-gradient(135deg, #fef3c7 0%, #fde68a 100%)',
          borderRadius: 10, border: '1px solid #fbbf24',
        }}>
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 6 }}>
            <span style={{ fontSize: 12, fontWeight: 700, color: '#92400e' }}>🤖 AI 导师点评</span>
            <button onClick={() => setAiReview(null)} style={{
              background: 'none', border: 'none', color: '#92400e',
              cursor: 'pointer', fontSize: 14, padding: 0, lineHeight: 1,
            }}>×</button>
          </div>
          <div style={{ fontSize: 11, color: '#78350f', lineHeight: 1.7 }}>{aiReview.text}</div>
        </div>
      )}

      {saveStatus === 'success' && (
        <div style={{ marginBottom: 12, padding: '10px', background: '#f0fdf4', borderRadius: 10, fontSize: 12, color: '#10b981', fontWeight: 600 }}>
          ✅ 模型已保存！反馈已写入学习画像。
        </div>
      )}
      {saveStatus === 'feedback' && (
        <div style={{ marginBottom: 12, padding: '10px', background: 'linear-gradient(90deg, #ede9fe, #eff6ff)', borderRadius: 10, fontSize: 12, color: '#4338ca', fontWeight: 600 }}>
          🔗 学情评估已联动！查看首页「主线任务」右侧反馈。
        </div>
      )}

      {/* 🚨 核心修改 2：支持渲染后端返回的详细 feedback */}
          {evalResult && (
            <div style={{
              marginBottom: 14, padding: '14px 12px',
              background: evalResult.valid ? '#f0fdf4' : '#fef2f2',
              borderRadius: 10, border: `1px solid ${evalResult.valid ? '#bbf7d0' : '#fecaca'}`,
            }}>
              <div style={{ fontSize: 12, color: evalResult.valid ? '#10b981' : '#ef4444', fontWeight: 600, marginBottom: 6 }}>
                {evalResult.suggest}
              </div>

              {/* 动态渲染从后端拿到的详情数据 */}
              {evalResult.details && (
                 <div style={{ marginTop: 10, display: 'flex', flexDirection: 'column', gap: 6 }}>
                   {evalResult.details.warnings?.length > 0 && (
                     <div style={{ fontSize: 11, color: '#b45309', background: '#fef3c7', padding: '8px', borderRadius: 6, lineHeight: 1.5 }}>
                       <strong>⚠️ 警告:</strong> {evalResult.details.warnings.join(' ')}
                     </div>
                   )}
                   {evalResult.details.strengths?.length > 0 && (
                     <div style={{ fontSize: 11, color: '#047857', background: '#d1fae5', padding: '8px', borderRadius: 6, lineHeight: 1.5 }}>
                       <strong>👍 优点:</strong> {evalResult.details.strengths.join(' ')}
                     </div>
                   )}
                   {evalResult.details.learning_suggestions?.length > 0 && (
                     <div style={{ fontSize: 11, color: '#1d4ed8', background: '#dbeafe', padding: '8px', borderRadius: 6, lineHeight: 1.5 }}>
                       <strong>💡 建议:</strong> {evalResult.details.learning_suggestions.join(' ')}
                     </div>
                   )}
                 </div>
               )}

              {evalResult.score !== 'N/A' && evalResult.score !== '计算中...' && (
                <div style={{ fontSize: 12, color: '#1e293b', marginTop: 10 }}>
                  🎯 预估精度：<span style={{ fontWeight: 700, color: '#3b82f6', fontSize: 16 }}>{evalResult.score}</span>
                </div>
              )}
            </div>
          )}

          {/* 🎓 AI 导师建议条 — 让模型工坊从「工具」变「学习闭环」 */}
          <div style={{
            background: 'linear-gradient(135deg, #eff6ff 0%, #f5f3ff 100%)',
            border: '1px solid #c7d2fe',
            borderRadius: 10, padding: 12, marginBottom: 14,
          }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginBottom: 8 }}>
              <span style={{ fontSize: 13 }}>🎓</span>
              <span style={{ fontSize: 12, fontWeight: 700, color: '#4f46e5' }}>AI 导师建议</span>
              <span style={{ fontSize: 10, color: '#94a3b8' }}>· 实时</span>
            </div>
            <div style={{ fontSize: 11, color: '#334155', lineHeight: 1.6 }}>
              {nodes.length === 0
                ? <>💬 <strong>提示：</strong>从左侧拖入「基座模型」开始，这是 SAM 微调的标准第一步。</>
                : nodes.length < 3
                ? <>💬 <strong>当前阶段：</strong>已添加 {nodes.length} 个节点。继续添加特征提取或融合层以构建完整管线。</>
                : edges.length === 0
                ? <>💬 <strong>建议：</strong>节点已就位，但缺少连接。从左侧节点拖出连线，构建数据流动路径。</>
                : <>✅ <strong>当前状态：</strong>模型结构 {nodes.length} 节点 / {edges.length} 连接。可以点击「🔍 检查模型」让评估智能体给出评分与改进建议。</>
              }
            </div>
          </div>

      <div style={{ background: '#f8fafc', borderRadius: 10, padding: '12px', marginBottom: 14 }}>
        <div style={{ fontSize: 12, fontWeight: 700, color: '#1e293b', marginBottom: 10 }}>📊 模型统计</div>
        <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12, marginBottom: 8 }}>
          <span style={{ color: '#64748b' }}>节点数量</span>
          <span style={{ fontWeight: 700, color: '#3b82f6' }}>{nodes.length}</span>
        </div>
        <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12, marginBottom: 8 }}>
          <span style={{ color: '#64748b' }}>连接数量</span>
          <span style={{ fontWeight: 700, color: '#10b981' }}>{edges.length}</span>
        </div>
        <div style={{ height: 1, background: '#e2e8f0', margin: '10px 0' }}></div>
        <div style={{ fontSize: 11, fontWeight: 600, color: '#64748b', marginBottom: 8 }}>节点类型分布</div>
        {nodeTypeDist.map(item => (
          item.count > 0 && (
            <div key={item.type} style={{ marginBottom: 6 }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 11, marginBottom: 3 }}>
                <span style={{ color: '#64748b' }}>{item.icon || nodeColors[item.type]?.icon} {item.label}</span>
                <span style={{ fontWeight: 600 }}>{item.count}</span>
              </div>
              <div style={{ height: 5, background: '#e2e8f0', borderRadius: 99, overflow: 'hidden' }}>
                <div style={{
                  width: `${Math.max(8, (item.count / Math.max(nodes.length, 1)) * 100)}%`,
                  height: '100%', background: item.color, borderRadius: 99,
                  transition: 'width 0.3s',
                }}></div>
              </div>
            </div>
          )
        ))}
        {nodes.length === 0 && <div style={{ fontSize: 11, color: '#94a3b8', textAlign: 'center', padding: '8px 0' }}>暂无节点</div>}
      </div>
    </div>
  )

  const BuildTab = () => {
    // 键盘快捷键：Ctrl+Z / Ctrl+Shift+Z（绑定到容器，避免污染全局）
    const containerRef = useRef(null)
    useEffect(() => {
      const el = containerRef.current
      if (!el) return
      const onKey = (e) => {
        // 防止在 input / textarea 中触发
        const tag = (e.target?.tagName || '').toLowerCase()
        if (tag === 'input' || tag === 'textarea' || tag === 'select') return
        if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'z' && !e.shiftKey) {
          e.preventDefault(); undo()
        } else if ((e.ctrlKey || e.metaKey) && (e.key.toLowerCase() === 'y' || (e.shiftKey && e.key.toLowerCase() === 'z'))) {
          e.preventDefault(); redo()
        } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') {
          e.preventDefault(); saveNow('manual')
          pushToast({ type: 'success', title: '已手动保存', icon: '💾', duration: 1500 })
        }
      }
      el.addEventListener('keydown', onKey)
      return () => el.removeEventListener('keydown', onKey)
    }, [undo, redo, saveNow, pushToast])

    // 节点点击回调：包一层 setNodesChange，在选中时同时打开 Drawer
    // 同时联动教研智能体：自动弹出该节点对应的源码伴读
    const handleNodeClick = useCallback((_, node) => {
      setDetailNodeId(node.id)
      setSourceNodeType(node.type)
      setSourceDrawerOpen(true)
    }, [])
    const handlePaneClick = useCallback(() => {
      setDetailNodeId(null)
    }, [])

    return (
      <div style={{ display: 'grid', gridTemplateColumns: '220px 1fr 260px', gap: 14, height: 'calc(100vh - 96px)' }} ref={containerRef} tabIndex={-1}>

        <LeftPanel />
        <div style={{ display: 'flex', flexDirection: 'column', minWidth: 0, minHeight: 0 }}>
          <CanvasTopBar
            autosaveStatus={autosaveStatus}
            lastSavedAt={lastSavedAt}
            canUndo={canUndo}
            canRedo={canRedo}
            onUndo={undo}
            onRedo={redo}
            onOpenVersions={() => setVersionDrawerOpen(true)}
            onOpenTemplates={() => setTemplateDrawerOpen(true)}
            versionCount={versions.length}
          />
          <div
            ref={reactFlowWrapper}
            onDragOver={onDragOver}
            onDrop={onDrop}
            style={{ background: '#fff', borderRadius: 12, overflow: 'hidden', position: 'relative', boxShadow: '0 1px 3px rgba(0,0,0,0.05)', flex: 1 }}
          >
            {nodes.length === 0 && <EmptyCanvasHint />}
            <ReactFlow
              nodes={nodes} edges={edges} nodeTypes={nodeTypes}
              onNodesChange={onNodesChange} onEdgesChange={onEdgesChange} onConnect={onConnect}
              onNodeClick={handleNodeClick}
              onPaneClick={handlePaneClick}
              fitView
            >
              <Background color="#cbd5e1" gap={20} size={1.5} variant="dots" />
              <Controls />
              <MiniMap
                pannable
                zoomable
                nodeColor={(n) => {
                  const c = nodeColors[n.type]
                  return c?.border || '#94a3b8'
                }}
                nodeStrokeWidth={2}
                maskColor="rgba(59,130,246,0.06)"
                style={{ borderRadius: 10, overflow: 'hidden', border: '1px solid #e2e8f0' }}
              />
            </ReactFlow>
          </div>
        </div>
        <RightPanel />

        {/* Drawer 层 */}
        <NodeDetailDrawer
          open={!!detailNode}
          node={detailNode}
          edges={edges}
          onClose={() => setDetailNodeId(null)}
          onChange={handleNodeChange}
          onDelete={handleNodeDelete}
        />
        <VersionHistoryDrawer
          open={versionDrawerOpen}
          versions={versions}
          onClose={() => setVersionDrawerOpen(false)}
          onRestore={restoreFromVersion}
          onRemove={removeVersion}
        />
        <TemplateLibraryDrawer
          open={templateDrawerOpen}
          onClose={() => setTemplateDrawerOpen(false)}
          onPick={loadTemplate}
        />

        {/* 教研智能体工作台：源码伴读 Drawer（独立 Drawer，与 NodeDetailDrawer 共存） */}
        <SourceCodeDrawer
          open={sourceDrawerOpen}
          nodeType={sourceNodeType}
          onClose={() => setSourceDrawerOpen(false)}
        />
        <CodeExportDrawer
          open={codeExportOpen}
          project={compileResult?.generated_project}
          onClose={() => setCodeExportOpen(false)}
        />

        {/* 全局 Toast 栈 */}
        <ToastStack toasts={toasts} onClose={removeToast} />
      </div>
    )
  }

  /* 实验记录：保留我保存的模型 + 预置模型库作为参考模板，
     重点呈现「保存的实验」是学生的学习足迹 */
  const RecordTab = () => (
    <div style={{ overflowY: 'auto', height: 'calc(100vh - 96px)', paddingRight: 4 }}>
      <div style={{ marginBottom: 24 }}>
        <h3 style={{ fontSize: 16, fontWeight: 700, color: '#1e293b', marginBottom: 14 }}>🧪 真实训练记录</h3>
        {trackedExperiments.length === 0 ? (
          <div style={{ background: '#fff', borderRadius: 12, padding: 30, textAlign: 'center', color: '#94a3b8' }}>尚无真实训练任务</div>
        ) : (
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(280px, 1fr))', gap: 14 }}>
            {trackedExperiments.map(experiment => (
              <div key={experiment.id} style={{ background: '#fff', borderRadius: 12, padding: '16px 14px', border: '1px solid #e2e8f0' }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8, marginBottom: 8 }}>
                  <strong style={{ fontSize: 14, color: '#1e293b' }}>{experiment.title}</strong>
                  <span style={{ fontSize: 10, color: experiment.state === 'COMPLETED' ? '#047857' : '#6d28d9' }}>{experiment.state}</span>
                </div>
                <div style={{ fontSize: 11, color: '#64748b', lineHeight: 1.7 }}>
                  配置：{experiment.config_hash.slice(0, 18)}…<br />
                  进度：{Math.round(experiment.progress || 0)}%
                  {experiment.metrics?.best_validation_accuracy != null && <><br />最佳验证准确率：{(experiment.metrics.best_validation_accuracy * 100).toFixed(2)}%</>}
                  {experiment.metrics?.duration_seconds != null && <><br />训练时长：{experiment.metrics.duration_seconds}s</>}
                </div>
                {experiment.mlflow_url && <a href={experiment.mlflow_url} target="_blank" rel="noreferrer" style={{ display: 'inline-block', marginTop: 10, fontSize: 11, color: '#2563eb' }}>在 MLflow 中查看 →</a>}
              </div>
            ))}
          </div>
        )}
      </div>
      <div style={{ marginBottom: 24 }}>
        <h3 style={{ fontSize: 16, fontWeight: 700, color: '#1e293b', marginBottom: 14 }}>📓 我的画布</h3>
        {savedModels.length === 0 ? (
          <div style={{
            background: '#fff', borderRadius: 12, padding: 48, textAlign: 'center', color: '#94a3b8',
            boxShadow: '0 1px 3px rgba(0,0,0,0.05)',
          }}>
            <span style={{ fontSize: 40 }}>📭</span>
            <div style={{ marginTop: 8, fontSize: 13 }}>暂无已保存画布，去「模型工坊」保存你的第一个画布吧</div>
          </div>
        ) : (
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(260px, 1fr))', gap: 14 }}>
            {savedModels.map(model => (
              <div key={model.id} style={{
                background: '#fff', borderRadius: 12, padding: '16px 14px',
                boxShadow: '0 1px 3px rgba(0,0,0,0.05)', border: '1px solid #f1f5f9',
              }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 }}>
                  <span style={{ fontSize: 14, fontWeight: 600, color: '#1e293b' }}>{model.name}</span>
                  <button onClick={() => deleteSavedModel(model.id)} style={{
                    padding: '4px 10px', fontSize: 11, borderRadius: 8, border: 'none',
                    background: '#fef2f2', color: '#ef4444', cursor: 'pointer', fontWeight: 600,
                  }}>删除</button>
                </div>
                <div style={{ fontSize: 12, color: '#64748b', marginBottom: 4 }}>
                  节点: {model.nodes.length} | 连接: {model.edges.length}
                </div>
                <div style={{ fontSize: 11, color: '#94a3b8', marginBottom: 12 }}>保存于 {model.savedAt}</div>
                <button onClick={() => loadSavedModel(model)} style={{
                  width: '100%', padding: '10px', borderRadius: 10, border: 'none',
                  background: '#10b981', color: '#fff', fontSize: 12, fontWeight: 600, cursor: 'pointer',
                }}>在工坊中继续编辑 →</button>
              </div>
            ))}
          </div>
        )}
      </div>

      <div><button onClick={() => { navigate('/canvas'); setTemplateDrawerOpen(true) }}>打开教学模板库</button></div>
    </div>
  )


  const EvaluateTab = () => (
    <div style={{
      display: 'flex', flexDirection: 'column',
      height: 'calc(100vh - 96px)', paddingRight: 4, gap: 12,
      boxSizing: 'border-box',
    }}>
      {/* 上半部分：精度对比 + 性能指标  → 撑满剩余空间 */}
      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12, flex: 1, minHeight: 0 }}>
        <div style={{ background: '#fff', borderRadius: 12, padding: '16px 18px', boxShadow: '0 1px 3px rgba(0,0,0,0.05)', display: 'flex', flexDirection: 'column', minHeight: 0 }}>
          <h3 style={{ fontSize: 15, fontWeight: 700, color: '#1e293b', marginBottom: 10, flexShrink: 0 }}>📊 真实验证精度对比</h3>
          <div style={{ flex: 1, minHeight: 0 }}>
            {compareData.length === 0 ? <div style={{ height: '100%', display: 'grid', placeItems: 'center', color: '#94a3b8', fontSize: 12 }}>完成真实训练实验后显示</div> : <ResponsiveContainer width="100%" height="100%">
              <BarChart data={compareData} margin={{ top: 6, right: 6, left: -10, bottom: 0 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis dataKey="name" fontSize={11} tick={{ fill: '#64748b' }} />
                <YAxis fontSize={11} tick={{ fill: '#64748b' }} domain={[80, 100]} />
                <Tooltip contentStyle={{ borderRadius: 10, fontSize: 12, border: '1px solid #e2e8f0' }} />
                <Bar dataKey="精度" radius={[8, 8, 0, 0]}>
                  {compareData.map((entry, index) => (
                    <Cell key={`cell-${index}`} fill={['#3b82f6', '#10b981', '#f59e0b', '#8b5cf6'][index]} />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>}
          </div>
        </div>

        <div style={{ background: '#fff', borderRadius: 12, padding: '16px 18px', boxShadow: '0 1px 3px rgba(0,0,0,0.05)', display: 'flex', flexDirection: 'column', minHeight: 0 }}>
          <h3 style={{ fontSize: 15, fontWeight: 700, color: '#1e293b', marginBottom: 10, flexShrink: 0 }}>⚡ 模型性能指标</h3>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 8, flex: 1, justifyContent: 'space-between', minHeight: 0 }}>
            {compareData.map((model, i) => (
              <div key={model.name} style={{
                padding: '10px 14px', background: '#f8fafc', borderRadius: 10,
                borderLeft: `3px solid ${['#3b82f6', '#10b981', '#f59e0b', '#8b5cf6'][i]}`,
              }}>
                <div style={{ fontWeight: 600, fontSize: 13, color: '#1e293b', marginBottom: 4 }}>{model.name}</div>
                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr 1fr', gap: 6, fontSize: 12, color: '#64748b' }}>
                  <div>🎯 <span style={{ fontWeight: 600, color: '#3b82f6' }}>{model.精度}%</span></div>
                  <div>⏱ <span style={{ fontWeight: 600, color: '#10b981' }}>{model.训练时长}s</span></div>
                  <div>📉 <span style={{ fontWeight: 600, color: '#8b5cf6' }}>{Number(model.训练损失).toFixed(3)}</span></div>
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>

      {/* 下半部分：当前画板模型评估 → 高度自适应，保证按钮完整显示 */}
      <div style={{ background: '#fff', borderRadius: 12, padding: '14px 18px', boxShadow: '0 1px 3px rgba(0,0,0,0.05)', flexShrink: 0 }}>
        <h3 style={{ fontSize: 15, fontWeight: 700, color: '#1e293b', marginBottom: 10 }}>🔍 当前画板模型评估</h3>
        <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap', marginBottom: 12 }}>
          {[
            { label: '当前节点数', value: nodes.length, color: '#3b82f6', bg: '#eff6ff', icon: '🔵' },
            { label: '预估精度', value: evalResult?.score || '未评估', color: '#10b981', bg: '#f0fdf4', icon: '🎯' },
            { label: '模型状态', value: evalResult?.valid ? '✓ 合格' : '待检查', color: evalResult?.valid ? '#f59e0b' : '#94a3b8', bg: '#fffbeb', icon: '📋' },
            { label: '连接数', value: edges.length, color: '#8b5cf6', bg: '#faf5ff', icon: '🔗' },
          ].map(item => (
            <div key={item.label} style={{ flex: '1 1 140px', padding: '12px 14px', background: item.bg, borderRadius: 10, textAlign: 'center' }}>
              <div style={{ fontSize: 11, color: '#64748b', marginBottom: 4 }}>{item.icon} {item.label}</div>
              <div style={{ fontSize: 22, fontWeight: 700, color: item.color }}>{item.value}</div>
            </div>
          ))}
        </div>
        <button onClick={evaluateModel} style={{
          width: '100%', padding: '11px', borderRadius: 10, border: 'none',
          background: '#3b82f6', color: '#fff', fontSize: 13, fontWeight: 600,
          cursor: 'pointer', transition: 'all 0.2s',
        }}>🔍 重新评估模型</button>
      </div>
    </div>
  )

  /* 当前 Tab 对应的中文标题（用于 PageHeader 面包屑） */
  const TAB_META = {
    workshop: { icon: '🧱', label: '模型工坊' },
    record:   { icon: '📓', label: '实验记录' },
    compare:  { icon: '📊', label: '模型对比' },
  }
  const curTabMeta = TAB_META[activeTab] || TAB_META.workshop

  return (
    <div style={{ position: 'relative' }}>
      {!canvasReady && <div style={{ position: 'fixed', inset: 0, zIndex: 2000, background: 'rgba(255,255,255,.95)', display: 'grid', placeContent: 'center', gap: 16 }}>
        <p>{canvasSaveError || '正在恢复账号画布…'}</p>
        {canvasSaveError && <button onClick={() => window.location.reload()}>重新加载</button>}
      </div>}
      {canvasReady && canvasSaveError && <div role="alert" style={{ padding: 12, background: '#fff7ed', color: '#9a3412' }}>{canvasSaveError} <button onClick={() => saveNow('manual')}>重试保存</button> <button onClick={downloadBackup}>下载本机副本</button> <button onClick={() => window.location.reload()}>加载云端画布</button></div>}

      <TabNav />
      {activeTab === 'workshop' && <BuildTab />}
      {activeTab === 'record' && <RecordTab />}
      {activeTab === 'compare' && <EvaluateTab />}

      {/* 🎉 全局主线推进 toast（右下角浮层，3.5 秒淡出） */}
      {stageToast && (
        <div style={{
          position: 'fixed', bottom: 28, right: 28, zIndex: 2000,
          background: 'linear-gradient(135deg, #10b981 0%, #059669 100%)',
          color: '#fff', padding: '14px 20px', borderRadius: 14,
          boxShadow: '0 10px 40px rgba(16,185,129,0.4), 0 4px 12px rgba(0,0,0,0.1)',
          display: 'flex', alignItems: 'center', gap: 12, minWidth: 280,
          animation: 'slideUpFade 0.3s ease',
        }}>
          <span style={{ fontSize: 28 }}>{stageToast.icon}</span>
          <div>
            <div style={{ fontSize: 14, fontWeight: 700 }}>{stageToast.title}</div>
            <div style={{ fontSize: 11, opacity: 0.95, marginTop: 2 }}>{stageToast.detail}</div>
          </div>
        </div>
      )}
      <style>{`
        @keyframes slideUpFade {
          from { opacity: 0; transform: translateY(20px); }
          to { opacity: 1; transform: translateY(0); }
        }
      `}</style>
    </div>
  )
}
