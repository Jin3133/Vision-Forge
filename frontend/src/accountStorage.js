// 不认领历史的公共缓存；没有账号时使用独立的未登录命名空间。
export function accountStorageKey(key, username) {
  if (username === undefined) {
    try { username = JSON.parse(localStorage.getItem('vf_auth_user') || 'null')?.username } catch {}
  }
  return `${key}:account:${encodeURIComponent(username || '__signed_out__')}`
}
