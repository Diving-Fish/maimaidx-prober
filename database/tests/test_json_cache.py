"""Exercise HTTP caching and refresh without loading production DB startup hooks."""
import ast
import asyncio
from contextlib import asynccontextmanager
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch
from quart import Quart

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.json_snapshot import JsonSnapshot, CHART_STATS_REVISION_KEY


def load_function(file, name, env):
    tree = ast.parse((ROOT / file).read_text())
    node = next(node for node in tree.body if getattr(node, 'name', '') == name)
    node.decorator_list = []
    exec(compile(ast.Module(body=[node], type_ignores=[]), file, 'exec'), env)
    return env[name]


class HttpCacheTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.app = Quart(__name__)
        self.data = [{'title': '舞萌', 'value': 1}]
        self.snapshot = JsonSnapshot(self.data)
        for path, file, name in [('/music_data', 'routes/maimai.py', 'get_music_data'),
                                  ('/chuni/music_data', 'routes/chunithm.py', 'get_music_data_chuni')]:
            handler = load_function(file, name, {'md_snapshot': self.snapshot})
            self.app.add_url_rule(path, name, handler)
        self.client = self.app.test_client()

    async def test_both_music_routes_keep_body_and_cache_headers(self):
        for url in ['/music_data', '/chuni/music_data']:
            response = await self.client.get(url)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(await response.get_data(), json.dumps(self.data).encode())
            self.assertEqual(response.headers['Cache-Control'], 'private, max-age=86400')
            self.assertEqual(response.headers['ETag'], 'W/"' + self.snapshot.etag + '"')
            self.assertIn('Accept-Encoding', response.headers['Vary'])

    async def test_weak_strong_list_and_wildcard_validators_return_304(self):
        tag = self.snapshot.etag
        for value in [f'W/"{tag}"', f'"{tag}"', f'"old", W/"{tag}"', '*']:
            with self.subTest(value=value):
                response = await self.client.get('/music_data', headers={
                    'If-None-Match': value, 'Accept-Encoding': 'gzip', 'Cache-Control': 'max-age=0'})
                self.assertEqual(response.status_code, 304)
                self.assertEqual(await response.get_data(), b'')
                self.assertEqual(response.headers['ETag'], f'W/"{tag}"')
                self.assertEqual(response.headers['Cache-Control'], 'private, max-age=86400')

    async def test_stale_validator_returns_complete_body(self):
        response = await self.client.get('/music_data', headers={'If-None-Match': 'W/"old"'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(await response.get_json(), self.data)

    async def test_hot_response_does_not_serialize_again(self):
        with patch('tools.json_snapshot.json.dumps', side_effect=AssertionError('serialized twice')):
            response = await self.client.get('/music_data')
        self.assertEqual(response.status_code, 200)

    def test_statistics_serialization_keeps_unicode_and_decimal_values(self):
        snapshot = JsonSnapshot({'title': '舞萌', 'average': Decimal('100.5')}, ensure_ascii=False, default=float)
        self.assertIn('舞萌'.encode(), snapshot.body)
        self.assertEqual(json.loads(snapshot.body)['average'], 100.5)
        self.assertEqual(snapshot.etag, hashlib.md5(snapshot.body).hexdigest())


class ChartStatsTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.redis = SimpleNamespace(get=AsyncMock(return_value=b'1'))
        self.build = AsyncMock(return_value={'charts': {}, 'diff_data': {'1': 2}})
        self.env = {'redis': self.redis, 'CHART_STATS_REVISION_KEY': CHART_STATS_REVISION_KEY,
                    'cs_cache': None, 'cs_cache_revision': None, 'cs_cache_lock': asyncio.Lock(),
                    'build_chart_stats': self.build, 'JsonSnapshot': JsonSnapshot}
        self.handler = load_function('routes/maimai.py', 'chart_stats', self.env)
        self.app = Quart(__name__)
        self.app.add_url_rule('/chart_stats', 'stats', self.handler)
        self.client = self.app.test_client()

    async def test_cold_and_hot_paths_have_identical_cache_headers(self):
        first = await self.client.get('/chart_stats')
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.headers['Cache-Control'], 'private, max-age=86400')
        second = await self.client.get('/chart_stats', headers={'If-None-Match': first.headers['ETag']})
        self.assertEqual(second.status_code, 304)
        self.assertEqual(second.headers['ETag'], first.headers['ETag'])
        self.assertEqual(await second.get_data(), b'')
        self.build.assert_awaited_once()

    async def test_revision_change_rebuilds_and_invalidates_old_etag(self):
        first = await self.client.get('/chart_stats')
        self.redis.get.return_value = b'2'
        self.build.return_value = {'charts': {'new': []}, 'diff_data': {}}
        response = await self.client.get('/chart_stats', headers={'If-None-Match': first.headers['ETag']})
        self.assertEqual(response.status_code, 200)
        self.assertNotEqual(response.headers['ETag'], first.headers['ETag'])
        self.assertEqual(self.build.await_count, 2)

    async def test_concurrent_cold_requests_share_one_build(self):
        async def slow_build():
            await asyncio.sleep(0.01)
            return {'charts': {}, 'diff_data': {}}
        self.build.side_effect = slow_build
        responses = await asyncio.gather(*(self.client.get('/chart_stats') for _ in range(6)))
        self.assertTrue(all(response.status_code == 200 for response in responses))
        self.build.assert_awaited_once()

    async def test_revision_changing_during_build_is_seen_on_next_request(self):
        async def updated_during_build():
            self.redis.get.return_value = b'2'
            return {'charts': {}, 'diff_data': {}}
        self.build.side_effect = updated_during_build
        await self.client.get('/chart_stats')
        self.assertEqual(self.env['cs_cache_revision'], b'1')
        await self.client.get('/chart_stats')
        self.assertEqual(self.env['cs_cache_revision'], b'2')
        self.assertEqual(self.build.await_count, 2)


class UpdateNotificationTests(unittest.IsolatedAsyncioTestCase):
    async def test_notify_all_workers_only_after_successful_sql(self):
        @asynccontextmanager
        async def lock(_):
            yield True
        run_sql = AsyncMock()
        redis = SimpleNamespace(incr=AsyncMock())
        logger = Mock()
        handler = load_function('app.py', 'run_fixed_inner_level_job', {
            'job_lock': lock, 'asyncio': SimpleNamespace(to_thread=run_sql),
            '_execute_fixed_inner_level_sql': object(), 'redis': redis,
            'CHART_STATS_REVISION_KEY': CHART_STATS_REVISION_KEY,
            'app': SimpleNamespace(logger=logger)})
        await handler()
        redis.incr.assert_awaited_once_with(CHART_STATS_REVISION_KEY)
        redis.incr.reset_mock()
        run_sql.side_effect = RuntimeError('SQL failed')
        await handler()
        redis.incr.assert_not_awaited()
        logger.exception.assert_called_once()


if __name__ == '__main__':
    unittest.main()
