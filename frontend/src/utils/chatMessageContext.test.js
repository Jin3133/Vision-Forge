import test from 'node:test'
import assert from 'node:assert/strict'

import {
  findLatestConceptExplanation,
  findOriginalScenario,
  isFailedChatMessage,
  learningContextMessages,
} from './chatMessageContext.js'

test('failed UI messages stay visible but are excluded from learning context', () => {
  const messages = [
    { role: 'user', text: '我想判断水果坏没坏并标出坏斑。' },
    { role: 'assistant', text: '精确到像素边界通常叫语义分割。' },
    {
      role: 'assistant',
      kind: 'error',
      status: 'failed',
      text: '❌ 这次没有生成可用结果：语义分割示意不完整。',
      errorMessage: '语义分割示意不完整。',
    },
  ]

  assert.equal(isFailedChatMessage(messages[2]), true)
  assert.equal(learningContextMessages(messages).length, 2)
  assert.equal(findOriginalScenario(messages), messages[0].text)
  assert.equal(findLatestConceptExplanation(messages), messages[1].text)
})

test('legacy error bubbles are filtered after restoring an older local conversation', () => {
  const messages = [
    { role: 'assistant', text: '目标检测会给出大致位置。' },
    { role: 'assistant', text: '❌ 请求失败: 资源未通过内容审核\n\n请检查后端是否正常运行。' },
  ]

  assert.equal(isFailedChatMessage(messages[1]), true)
  assert.equal(findLatestConceptExplanation(messages), messages[0].text)
})

test('previous generated materials are not reused as tutor concept context', () => {
  const messages = [
    { role: 'assistant', agent: 'system', text: '语义分割会为每个像素给出类别。' },
    {
      role: 'assistant',
      agent: 'generator',
      text: '目标检测与语义分割对照卡。无法确认后端是否正常运行。',
    },
  ]

  assert.equal(findLatestConceptExplanation(messages), messages[0].text)
})

