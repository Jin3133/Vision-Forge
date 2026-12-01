"""验证账号边界、完整往返、并发保护和删除持久化。"""
from copy import deepcopy
from uuid import uuid4
from fastapi.testclient import TestClient
from main import app

URL = '/api/v1/canvases/workspace'


def account(client):
    name = 'canvas_' + uuid4().hex[:12]
    client.post('/api/users/register', json={'username': name, 'password': 'canvas-test-2026'})
    result = client.post('/api/users/login', json={'username': name, 'password': 'canvas-test-2026'}).json()
    return {'Authorization': 'Bearer ' + result['access_token']}


def snapshot():
    return {'id': 'v1', 'savedAt': '2026-09-21T00:00:00Z', 'reason': 'manual', 'name': '分类练习',
            'nodes': [{'id': 'a', 'type': 'BACKBONE', 'position': {'x': 12, 'y': 34}, 'data': {'label': 'ResNet50', 'params': {'freeze': True}}}, {'id': 'b', 'type': 'HEAD', 'data': {'label': 'Classification_Head'}}],
            'edges': [{'id': 'e1', 'source': 'a', 'target': 'b', 'sourceHandle': 'output'}],
            'nodeCount': 2, 'edgeCount': 1, 'datasetVersion': 'dsv_builtin_cifar10'}


def test_workspace_roundtrip_isolation_conflicts_and_deletion():
    with TestClient(app) as client:
        alice, bob = account(client), account(client)
        assert client.get(URL).status_code == 401
        assert client.put(URL, json={'revision': 0}).status_code == 401
        initial = client.get(URL, headers=alice).json()
        assert initial == {'revision': 0, 'draft': None, 'versions': [], 'savedModels': []}
        draft = snapshot()
        payload = {**initial, 'draft': draft, 'versions': [draft], 'savedModels': [draft]}
        saved = client.put(URL, headers=alice, json=payload)
        assert saved.status_code == 200
        assert saved.json()['revision'] == 1
        assert client.get(URL, headers=alice).json()['draft'] == draft
        assert client.get(URL, headers=bob).json() == initial
        assert client.put(URL, headers=alice, json=payload).status_code == 409
        # 第二个页面持有旧版本，不得覆盖新编辑。
        newer = {**saved.json(), 'draft': {**draft, 'nodes': [], 'edges': [], 'nodeCount': 0, 'edgeCount': 0}}
        assert client.put(URL, headers=alice, json=newer).status_code == 200
        assert client.put(URL, headers=alice, json=saved.json()).status_code == 409
        current = client.get(URL, headers=alice).json()
        assert current['draft']['nodes'] == []
        assert current['savedModels'][0]['edges'] == draft['edges']
        current.update(versions=[], savedModels=[])
        assert client.put(URL, headers=alice, json=current).status_code == 200
        assert client.get(URL, headers=alice).json()['savedModels'] == []
        assert client.get(URL, headers=bob).json() == initial
        invalid = {**initial, 'versions': [draft] * 21}
        assert client.put(URL, headers=bob, json=invalid).status_code == 422
        oversized = deepcopy(draft)
        oversized['nodes'][0]['data']['notes'] = 'x' * 5_000_001
        assert client.put(URL, headers=bob, json={**initial, 'draft': oversized}).status_code == 413


def test_canvas_blackboard_sync_requires_session_ownership():
    with TestClient(app) as client:
        alice, bob = account(client), account(client)
        payload = {'session_id': 'canvas-sync-' + uuid4().hex, 'sandbox_config': {'nodes': [], 'edges': []}}
        assert client.post('/api/canvas/sync', json=payload).status_code == 401
        assert client.post('/api/canvas/sync', headers=alice, json=payload).json()['status'] == 'success'
        assert client.post('/api/canvas/sync', headers=bob, json=payload).status_code == 404
        invalid = {**payload, 'sandbox_config': {'nodes': [{'name': '缺少 id'}], 'edges': []}}
        assert client.post('/api/canvas/sync', headers=alice, json=invalid).json()['status'] == 'error'
