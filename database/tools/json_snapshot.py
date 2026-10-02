"""Serialize public metadata once and validate HTTP cache requests correctly."""
import hashlib
import json
from quart import make_response, request

CHART_STATS_REVISION_KEY = 'cache:chart_stats:revision'


class JsonSnapshot:
    def __init__(self, data, *, ensure_ascii=True, default=None):
        self.body = json.dumps(data, ensure_ascii=ensure_ascii, default=default).encode('utf-8')
        self.etag = hashlib.md5(self.body).hexdigest()

    async def response(self, *, max_age=86400):
        # If-None-Match uses weak comparison, including lists and '*'. Nginx
        # compression may turn a strong validator into W/"..." on the wire.
        matched = request.if_none_match.contains_weak(self.etag)
        response = await make_response(b'' if matched else self.body, 304 if matched else 200)
        response.headers['Content-Type'] = 'application/json; charset=utf-8'
        response.headers['Cache-Control'] = f'private, max-age={max_age}'
        response.set_etag(self.etag, weak=True)
        response.vary.add('Accept-Encoding')
        return response
