const LEGACY_ERROR_PREFIXES = ['❌ 请求失败:', '❌ 这次没有生成可用结果：']

export function isFailedChatMessage(message) {
  if (!message || typeof message !== 'object') return false
  if (message.kind === 'error' || message.status === 'failed' || message.errorMessage) return true
  const text = String(message.text || '').trim()
  return LEGACY_ERROR_PREFIXES.some(prefix => text.startsWith(prefix))
}

export function learningContextMessages(messages = []) {
  return messages.filter(message =>
    ['user', 'assistant'].includes(message?.role) &&
    !isFailedChatMessage(message) &&
    String(message?.text || '').trim()
  )
}

export function findOriginalScenario(messages = []) {
  return learningContextMessages(messages)
    .find(message => message.role === 'user')?.text || ''
}

export function findLatestConceptExplanation(messages = []) {
  return [...learningContextMessages(messages)].reverse().find(message =>
    message.role === 'assistant' &&
    message.agent !== 'generator' &&
    /(语义分割|目标检测|图像分类|实例分割)/.test(message.text || '')
  )?.text || ''
}

