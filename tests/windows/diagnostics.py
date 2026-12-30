"""D01. Verify the report contract without contacting any service."""
import threading
from types import SimpleNamespace
from unittest.mock import patch

import quick_app as q
import actions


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

with patch.object(actions, "curl") as curl, patch.object(actions, "curl_check", return_value="HTTP 200"):
    def response(args, **kwargs):
        assert "socks5h://127.0.0.1:12345" in args
        if args[-1].endswith("realtime"):
            return SimpleNamespace(returncode=0, stdout=b"101")
        return SimpleNamespace(returncode=0, stdout=b"private response\n401")

    curl.side_effect = response
    statuses, text = check("OpenAI")
    assert statuses == {"OpenAI API": "limited", "OpenAI WebSocket": "limited", "ChatGPT HTTPS": "ok"}
    assert "private" not in text and "401" in text

with patch.object(actions, "youtube_video", side_effect=TimeoutError("private path")), \
        patch.object(actions, "curl_check", return_value="HTTP 204"):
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
