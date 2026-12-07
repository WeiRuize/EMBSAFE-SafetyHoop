import base64
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from aiohttp.test_utils import TestClient, TestServer

from safetyhoop.server import Gateway, create_console_app, create_viewer_app


class AlgorithmTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = TemporaryDirectory()
        self.path = str(Path(self.tmp.name) / 'state.sqlite3')
        self.gateway = Gateway(None, 'token', None, self.path)
        self.client = TestClient(TestServer(create_viewer_app(self.gateway, 'viewer password', public_demo=True)))
        await self.client.start_server()
        self.headers = {'Host': 'console.test', 'Origin': 'https://console.test',
                        'Authorization': 'Basic ' + base64.b64encode(b'viewer:viewer password').decode()}

    async def asyncTearDown(self):
        await self.client.close()
        self.gateway.state.db.close()
        self.tmp.cleanup()

    async def upload(self, **changes):
        params = dict(name='Proximity', version='1.0', filename='algorithm.py', model='piper')
        params.update(changes)
        return await self.client.post('/api/algorithms', params=params, data=b'raise RuntimeError("must not execute")', headers=self.headers)

    async def test_upload_select_persistence_and_model_binding(self):
        response = await self.upload()
        self.assertEqual(response.status, 201)
        ident = (await response.json())['id']
        response = await self.client.post('/api/algorithms/selection', json={'robot_id': 'go2', 'algorithm_id': ident}, headers=self.headers)
        self.assertEqual(response.status, 409)
        response = await self.client.post('/api/algorithms/selection', json={'robot_id': 'piper', 'algorithm_id': ident}, headers=self.headers)
        self.assertEqual(response.status, 200)
        listing = await (await self.client.get('/api/algorithms', headers=self.headers)).json()
        self.assertFalse(listing['execution_connected'])
        self.assertEqual(listing['selections']['piper']['algorithm_id'], ident)
        self.assertEqual(len(listing['algorithms'][0]['sha256']), 64)
        self.assertNotIn('artifact', listing['algorithms'][0])
        self.assertEqual(listing['algorithms'][0]['uploaded_by'], 'viewer')
        fresh = Gateway(None, 'token', None, self.path)
        other = TestClient(TestServer(create_console_app(fresh)))
        await other.start_server()
        try:
            saved = await (await other.get('/api/algorithms')).json()
            self.assertEqual(saved['selections']['piper']['algorithm_id'], ident)
            self.assertEqual(fresh.state.db.execute('SELECT artifact FROM algorithms').fetchone()[0], b'raise RuntimeError("must not execute")')
        finally:
            await other.close()
            fresh.state.db.close()
        response = await self.client.post('/api/algorithms/selection', json={'robot_id': 'piper', 'algorithm_id': None}, headers=self.headers)
        self.assertEqual(response.status, 200)
        self.assertEqual(self.gateway.state.db.execute('SELECT count(*) FROM algorithm_selections').fetchone()[0], 0)
        self.assertEqual(self.gateway.state.db.execute("SELECT count(*) FROM events WHERE kind LIKE 'algorithm.%'").fetchone()[0], 3)

    async def test_auth_origin_and_readonly(self):
        self.assertEqual((await self.client.get('/algorithms')).status, 200)
        self.assertEqual((await self.client.get('/api/algorithms')).status, 401)
        self.assertEqual((await self.client.post('/api/algorithms', data=b'x')).status, 401)
        headers = {**self.headers, 'Origin': 'https://foreign.test'}
        self.assertEqual((await self.client.post('/api/algorithms/selection', json={}, headers=headers)).status, 403)
        readonly = TestClient(TestServer(create_viewer_app(self.gateway, 'ignored', public_demo=False)))
        await readonly.start_server()
        try:
            result = await readonly.get('/api/algorithms', headers=self.headers)
            self.assertFalse((await result.json())['writable'])
            for route in ('/api/algorithms', '/api/algorithms/selection'):
                self.assertIn((await readonly.post(route, headers=self.headers)).status, (404, 405))
        finally:
            await readonly.close()

    async def test_invalid_files_and_selections(self):
        for changes in ({'filename': '../evil.py'}, {'filename': 'C:\\evil.py'}, {'filename': 'evil.exe'}, {'model': 'unknown'}, {'name': ''}):
            self.assertEqual((await self.upload(**changes)).status, 400)
        for data in ([], {'robot_id': []}, {'robot_id': 'piper', 'algorithm_id': []}, {'robot_id': 'piper', 'algorithm_id': 'absent'}):
            response = await self.client.post('/api/algorithms/selection', json=data, headers=self.headers)
            self.assertIn(response.status, (400, 404))
        params = dict(name='Test', version='1', filename='test.onnx', model='all')
        self.assertEqual((await self.client.post('/api/algorithms', params=params, data=b'', headers=self.headers)).status, 400)
        with patch('safetyhoop.algorithms.MAX_UPLOAD', 10):
            async def chunks():
                yield b'a' * 11
            response = await self.client.post('/api/algorithms', params=params, data=chunks(), headers=self.headers)
            self.assertEqual(response.status, 413)
        self.assertEqual(self.gateway.state.db.execute('SELECT count(*) FROM algorithms').fetchone()[0], 0)

    async def test_upload_larger_than_normal_json_limit(self):
        response = await self.client.post('/api/algorithms', params=dict(name='Model', version='1', filename='model.onnx', model='all'), data=b'x' * 32768, headers=self.headers)
        self.assertEqual(response.status, 201)
