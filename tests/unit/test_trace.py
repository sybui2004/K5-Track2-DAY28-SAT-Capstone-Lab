"""traceparent: agent-api -> LiteLLM, và agent-api -> research-agent -> LiteLLM, đều cùng một trace id."""
import asyncio

import httpx
import pytest

from day28.trace import add_traceparent, current_traceparent, use_traceparent

TP = "00-0af7651916cd43dd8448eb211c80319c-b7ad6b7169203331-01"


def send(**headers):
    seen = {}

    def handler(request):
        seen.update(request.headers)
        return httpx.Response(200)

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler), event_hooks={"request": [add_traceparent]}) as http:
            await http.get("http://x/", headers=headers)
    asyncio.run(go())
    return seen


def test_header_added_inside_a_trace_and_absent_outside():
    with use_traceparent(TP):
        assert send()["traceparent"] == TP
    assert "traceparent" not in send()


@pytest.mark.parametrize("bad", [None, "", "abc", TP + "\r\nx: y", "00-" + "0" * 32 + "-b7ad6b7169203331-01", TP.upper()])
def test_malformed_header_is_ignored(bad):
    with use_traceparent(bad):
        assert current_traceparent() is None


def test_concurrent_turns_do_not_mix():
    other = TP.replace("0af7", "ffff")

    async def turn(tp):
        with use_traceparent(tp):
            await asyncio.sleep(0.01)
            return await asyncio.create_task(asyncio.sleep(0, current_traceparent())), current_traceparent()

    async def both():
        return await asyncio.gather(turn(TP), turn(other))
    assert asyncio.run(both()) == [(TP, TP), (other, other)]
