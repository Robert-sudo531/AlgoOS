import json

import httpx
import pytest

from experiments.runner.replay_paired import snapshot


@pytest.mark.asyncio
async def test_poll_only_pending_ids_in_bounded_groups():
    pending = {str(i) for i in range(2101)}
    seen = set()

    def respond(request):
        ids = json.loads(request.content)
        assert len(ids) <= 1000 and not seen.intersection(ids)
        seen.update(ids)
        return httpx.Response(200, json={"items": [{"file_id": i, "status": "FINAL"} for i in ids if i != "5"]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond), base_url="http://test") as client:
        done, requests, size = await snapshot(client, "algoos", "", pending, 50)
    assert seen == pending and set(done) == pending - {"5"} and requests == 3 and size > 0
