"""Local IPC fixture for fcitx_dbus_smoke.py --cloud-events."""

import json
import os
from pathlib import Path
import select
import shutil
import socket
import sys


def install_test_backend(root, env):
    # Fcitx starts the backend with posix_spawn, so use the test interpreter
    # explicitly. No original core, account, sync service or clipboard is used.
    launcher = root / "test-backend"
    launcher.write_text(f"#!{sys.executable}\n" + Path(__file__).read_text())
    launcher.chmod(0o700)
    env["WETYPE_BACKEND_LAUNCHER"] = str(launcher)
    env["WETYPE_SYNCD_LAUNCHER"] = shutil.which("true") or "/nonexistent"


def relay():
    # The test driver chooses when each reply arrives, independently of keys.
    with socket.socket(socket.AF_UNIX) as server:
        server.bind(str(Path.home() / "test-backend.sock"))
        server.listen(1)
        client, _ = server.accept()
    with client:
        while True:
            for fd in select.select([0, client.fileno()], [], [])[0]:
                data = os.read(fd, 65536)
                if not data:
                    return
                if fd == 0:
                    client.sendall(data)
                else:
                    sys.stdout.buffer.write(data)
                    sys.stdout.buffer.flush()


def check_cloud_events(ic, press, pump, wait_for, updates, commits, preedits):
    path = Path.home() / "test-backend.sock"
    wait_for(path.exists, "test backend did not start")
    with socket.socket(socket.AF_UNIX) as sock, sock.makefile("rb") as requests:
        sock.settimeout(5)
        sock.connect(str(path))

        def send(**fields):
            sock.sendall((json.dumps(fields) + "\n").encode())

        def request(op):
            req = json.loads(requests.readline())
            assert req["op"] == op, (op, req)
            return req

        def reply(req, rev, text="", prefix="", **fields):
            rows = [prefix + str(i) for i in range(12)] if prefix else []
            send(session=req["session"], seq=req["seq"], epoch=req["epoch"],
                 revision=rev, preedit=text, candidates=rows, cursor=len(text),
                 **fields)

        def expect(first):
            wait_for(lambda: updates and updates[-1] and updates[-1][0][1] == first,
                     f"expected {first} in {updates[-2:]}")

        send(event="ready", protocol=1)
        opened = request("open")
        assert opened.get("cloud_events"), "cloud events not requested at session creation"
        reply(opened, 0)
        assert press(ord("n"))
        first = request("key")
        reply(first, 1, "n", "local")
        expect("local0")
        # Let several old polling intervals pass. The next request must be
        # the next key, even when the server has no new result to send.
        pump(.6)
        assert not select.select([sock], [], [], 0)[0], "idle composition polled backend"
        reply(first, 2, "n", "cloud", event="cloud")
        expect("cloud0")

        assert press(ord("i"))
        current = request("key")
        reply(first, 3, "n", "stale", event="cloud")
        # A premature notification must not acknowledge this in-flight key.
        reply(current, 4, "ni", "stale", event="cloud")
        pump(.1)
        reply(current, 3, "ni", "local")
        expect("local0")
        assert press(0xff56)  # PageDown
        expect("local6")
        assert press(0xff54)  # Down to item 7 on page two
        before = list(preedits)
        # Only the new candidates are authoritative in a notification.
        reply(current, 4, "ni", "cloud", event="cloud", commits=["unexpected"])
        expect("cloud6")

        # Old requests, old revisions and a different input context must
        # never replace the current list or deliver a commit.
        reply(first, 5, "n", "stale", event="cloud")
        reply(dict(current, epoch=current["epoch"] - 1), 6, "ni", "stale", event="cloud")
        reply(dict(current, session=current["session"] + 1), 7, "ni", "stale", event="cloud")
        reply(current, 7, "other", "stale", event="cloud")
        reply(current, 3, "ni", "stale", event="cloud")
        reply(current, 4, "ni", "stale", event="cloud")
        pump(.1)
        assert updates[-1][0][1] == "cloud6"
        assert preedits == before and not commits

        assert press(32)
        choice = request("select")
        assert (choice["index"], choice["revision"]) == (7, 4), choice
        reply(current, 8, "ni", "stale", event="cloud")
        reply(choice, 9, commits=["cloud7"])
        wait_for(lambda: commits == ["cloud7"] and not updates[-1],
                 "selection did not commit exactly once")
        reply(current, 10, "ni", "stale", event="cloud")
        pump(.1)
        assert not updates[-1]

        assert press(ord("n"))
        pending = request("key")
        reply(pending, 11, "n", "local")
        expect("local0")
        ic.Reset()
        reply(request("reset"), 12)
        reply(pending, 13, "n", "stale", event="cloud")
        pump(.1)
        assert not updates[-1] and not preedits[-1]

        assert press(ord("n"))
        focused = request("key")
        reply(focused, 14, "n", "local")
        expect("local0")
        assert commits == ["cloud7"], commits
        ic.FocusOut()
        # Fcitx may commit the current preedit on focus loss. Only an
        # additional commit caused by the late notification is a failure.
        pump(.1)
        focus_commits = list(commits)
        reply(focused, 15, "n", "stale", event="cloud")
        pump(.1)
        ic.FocusIn()
        pump(.1)
        assert not any(word.startswith("stale") for page in updates for _, word in page)
        assert commits == focus_commits, commits
        ic.DestroyIC()
        print("PASS: cloud notifications, stale events, paging and selection")


if __name__ == "__main__":
    relay()
