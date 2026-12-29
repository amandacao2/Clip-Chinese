"""Upload a clip to a running local app (`./start.sh`) and check the study pack.

    python deploy/local-smoke-test.py CLIP EXPECTED_TEXT [BASE_URL]

With SMOKE_EMAIL and SMOKE_PASSWORD it signs in and checks the clip that is there already.
"""

import json
import os
import secrets
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

clip, expected = Path(sys.argv[1]), sys.argv[2]
base = sys.argv[3] if len(sys.argv) > 3 else "http://localhost:8080"
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
token = ""


def call(path: str, body: bytes | None = None, headers: dict[str, str] | None = None) -> bytes:
    auth = {"Authorization": f"Bearer {token}"} if token else {}
    with opener.open(urllib.request.Request(base + path, body, {**auth, **(headers or {})})) as r:
        return r.read()


for _ in range(120):
    try:
        call("/readyz")
        break
    except (urllib.error.URLError, ConnectionError):
        time.sleep(1)

assert b"<div id=" in call("/clips"), "the web app is not served"
existing = os.environ.get("SMOKE_EMAIL")
account = {"email": f"{secrets.token_hex(6)}@example.com", "password": secrets.token_urlsafe(16)}
if existing:
    account = {"email": existing, "password": os.environ["SMOKE_PASSWORD"]}
action = "login" if existing else "register"
token = json.loads(
    call(
        f"/api/v1/auth/{action}",
        json.dumps(account).encode(),
        {"Content-Type": "application/json"},
    )
)["access_token"]
boundary = secrets.token_hex(16)
form = (
    f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{clip.name}"\r\n'
    "Content-Type: video/mp4\r\n\r\n"
).encode() + clip.read_bytes() + f"\r\n--{boundary}--\r\n".encode()
if not existing:
    call("/api/v1/clips", form, {"Content-Type": f"multipart/form-data; boundary={boundary}"})

started, stage = time.time(), ""
while True:
    item = json.loads(call("/api/v1/clips"))["items"][0]
    if item["stage"] != stage:
        stage = item["stage"]
        print(f"{time.time() - started:6.1f}s {stage}", flush=True)
    if item["status"] in {"done", "failed"}:
        break
    assert time.time() - started < 600, "timed out"
    time.sleep(0.5)
assert item["status"] == "done", item

detail = json.loads(call(f"/api/v1/clips/{item['id']}"))
part = call(detail["media_url"], headers={"Range": "bytes=0-99"})
assert part == clip.read_bytes()[:100], "media is not served in ranges"

while True:
    segments = json.loads(call(f"/api/v1/clips/{item['id']}/transcript"))["segments"]
    if all(s["translation"] is not None for s in segments):
        break
    assert time.time() - started < 900, "translation timed out"
    time.sleep(0.5)
print(f"{time.time() - started:6.1f}s translated")
for s in segments:
    print(f"  [{s['source']}] {s['text']} = {s['translation']}")
assert expected in "".join(s["text"] for s in segments)
print("OK")
