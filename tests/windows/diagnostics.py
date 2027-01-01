"""D01. Verify the report contract without contacting any service."""
import threading
from contextlib import nullcontext
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import patch

import quick_app as q
import actions
import probe


def check(service, udp=True):
    messages = []

    def progress(n, total, line, outcome):
        messages.append((line, outcome))
        assert len(messages) == n
        partial = q.probe_result(dict(n=n, total=total, lines=[m[0] for m in messages],
                                      outcomes=[m[1] for m in messages]))
        assert partial["done"] == n and n <= total

    report = actions.diagnostics(12345, udp, service, progress=progress)
    assert report.splitlines() == [m[0] for m in messages]
    assert all(line.endswith(" мс") for line, _ in messages)
    return {line.partition(" · ")[0]: outcome for line, outcome in messages}, report


with patch.object(actions, "stun") as stun, patch.object(actions, "discord", return_value="Hello"), \
        patch.object(actions, "curl_check", side_effect=ValueError("HTTP 503, private response")):
    for got, outcome in [(3, "ok"), (2, "limited"), (0, "failed")]:
        stun.return_value = dict(received=got, median=12 if got else None)
        statuses, text = check("Discord")
        assert statuses == {"Discord Gateway": "ok", "Discord API": "failed", "STUN": outcome}
        assert "private" not in text and "503" in text
    stun.reset_mock()
    assert "STUN" not in check("Discord", False)[0]
    stun.assert_not_called()

with patch.object(actions, "curl") as curl, patch.object(actions, "curl_check", return_value="HTTP 200"), \
        patch.object(actions, "websocket", return_value=nullcontext((101, None))) as socket:
    def response(args, **kwargs):
        assert "socks5h://127.0.0.1:12345" in args
        return SimpleNamespace(returncode=0, stdout=b"private response\n401")

    curl.side_effect = response
    statuses, text = check("OpenAI")
    socket.assert_called_once_with(("127.0.0.1", 12345), "api.openai.com", "/v1/realtime")
    assert statuses == {"OpenAI API": "limited", "OpenAI WebSocket": "limited", "ChatGPT HTTPS": "ok"}
    assert "private" not in text and "401" in text

# RFC 6455, section 1.3. Check the upgrade, leave any subsequent frames
# for the application and reject a truncated or mismatched response.
key = "dGhlIHNhbXBsZSBub25jZQ=="
headers = (b"HTTP/1.1 101 Switching Protocols\r\nConnection: keep-alive, Upgrade\r\n"
           b"Upgrade: WebSocket\r\nSec-WebSocket-Accept: s3pPLMBiTxaQ9kYGzzhZRbK+xOo=\r\n\r\n")
reply = BytesIO(headers + b"frame")
assert probe.upgrade_status(reply, key) == 101 and reply.read() == b"frame"
assert probe.upgrade_status(BytesIO(b"HTTP/1.1 401 Unauthorized\r\n"), key) == 401
for invalid in (headers[:-2], headers.replace(b"Upgrade:", b"Other:"),
                headers.replace(b"s3pP", b"abcd"), headers.replace(b"Upgrade\r", b"keep-alive\r")):
    try:
        probe.upgrade_status(BytesIO(invalid), key)
        raise AssertionError("invalid upgrade accepted")
    except ValueError:
        pass

with patch.object(actions, "youtube_video", side_effect=TimeoutError("private path")), \
        patch.object(actions, "curl_check", return_value="HTTP 204"):
    with patch.object(actions, "player_node") as player:
        player.return_value.is_file.return_value=False
        assert check("YouTube")[0] == {"YouTube HTTPS":"ok"}
        player.return_value.is_file.return_value=True
        statuses, text = check("YouTube")
    assert statuses == {"YouTube HTTPS": "ok", "YouTube видео": "failed"}
    assert "private" not in text

cancel = threading.Event()
cancel.set()
with patch.object(actions, "curl_check") as curl, patch.object(actions, "discord") as gateway:
    assert not actions.diagnostics(12345, False, "Discord", cancel=cancel)
    curl.assert_not_called()
    gateway.assert_not_called()

for snapshot in [{}, dict(n=1, total=1, lines=[], outcomes=["ok"]),
                 dict(n=1, total=1, lines=["x"], outcomes=["unexpected"]),
                 dict(n=2, total=1, lines=["x", "y"], outcomes=["ok", "ok"])]:
    try:
        q.probe_result(snapshot)
        raise AssertionError("malformed progress accepted")
    except ValueError:
        pass
print("D01 outcomes, UDP loss, anonymous API, HTTPS vs playback, cancellation and redaction OK")
