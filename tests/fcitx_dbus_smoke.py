"""Check the WeTypeX language interface and keyboard routing on a private bus.

Requires Fcitx5, dbus-run-session, dbus-python and PyGObject.
"""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time


def exercise(fcitx, shared, package):
    import dbus
    from dbus.mainloop.glib import DBusGMainLoop
    from gi.repository import GLib

    DBusGMainLoop(set_as_default=True)
    bus = dbus.SessionBus()
    loop = GLib.MainContext.default()
    name = "org.fcitx.Fcitx5"
    interface = "org.fcitx.Fcitx.InputContext1"

    def proxy(path, interface_name):
        return dbus.Interface(bus.get_object(name, path), interface_name)

    def wait_for(predicate, description):
        end = time.monotonic() + 10
        while True:
            while loop.pending():
                loop.iteration(False)
            if predicate():
                return
            assert daemon.poll() is None, "private Fcitx5 exited"
            assert time.monotonic() < end, description
            time.sleep(.01)

    with tempfile.TemporaryFile(mode="w+") as log, subprocess.Popen(
        [fcitx, "-D", "-k", "--disable", "all",
         "--enable", "keyboard,clipboard,dbus,dbusfrontend,wetypex"],
        stdout=log, stderr=log,
    ) as daemon:
        try:
            wait_for(lambda: bus.name_has_owner(name), "private bus startup")
            owner = bus.get_object("org.freedesktop.DBus", "/org/freedesktop/DBus")
            assert owner.GetConnectionUnixProcessID(
                name, dbus_interface="org.freedesktop.DBus") == daemon.pid
            controller = proxy("/controller", "org.fcitx.Fcitx.Controller1")
            frontend = proxy("/org/freedesktop/portal/inputmethod",
                             "org.fcitx.Fcitx.InputMethod1")
            pages, commits, preedits = [], [], []

            def open_context(program):
                path, _ = frontend.CreateInputContext([("program", program)])
                ic = proxy(path, interface)
                ic.SetCapability(dbus.UInt64((1 << 1) | (1 << 4) | (1 << 39)))
                bus.add_signal_receiver(
                    lambda *args: pages.append([str(word[1]) for word in args[4]]),
                    dbus_interface=interface, signal_name="UpdateClientSideUI", path=path,
                )
                bus.add_signal_receiver(
                    lambda word: commits.append(str(word)),
                    dbus_interface=interface, signal_name="CommitString", path=path,
                )
                bus.add_signal_receiver(
                    lambda rows, cursor: preedits.append("".join(str(row[0]) for row in rows)),
                    dbus_interface=interface, signal_name="UpdateFormattedPreedit", path=path,
                )
                return ic

            current = None

            def focus(ic):
                nonlocal current
                if current is not None:
                    current.FocusOut()
                current = ic
                ic.FocusIn()
                controller.Activate()
                controller.SetCurrentIM("wetypex")
                assert controller.CurrentInputMethod() == "wetypex"

            def key_event(sym, states=0, release=False):
                mask = states | (1 if release and sym == 0xffe1 else 0)
                return bool(current.ProcessKeyEvent(
                    dbus.UInt32(sym), dbus.UInt32(0), dbus.UInt32(mask),
                    dbus.Boolean(release),
                    dbus.UInt32(int(time.monotonic() * 1000) & 0xffffffff)))

            def press(sym, states=0):
                consumed = key_event(sym, states)
                key_event(sym, states, release=True)
                return consumed

            first = open_context("wetypex-test-first")
            focus(first)
            language = proxy("/wetypex", "org.fcitx.Fcitx.WeTypeX1")
            assert language.IsAsciiMode()
            expected_addon = str((package / "lib/fcitx5/wetypex.so").resolve())
            with Path(f"/proc/{daemon.pid}/maps").open() as maps:
                assert any(line.rstrip().endswith(f" {expected_addon}") for line in maps), (
                    "The private Fcitx5 did not load the requested WeTypeX build")
            assert not press(ord("a"))
            press(0xffe1)
            assert not language.IsAsciiMode()
            same_app = open_context("wetypex-test-first")
            focus(same_app)
            assert not language.IsAsciiMode()
            second = open_context("wetypex-test-second")
            focus(second)
            assert bool(language.IsAsciiMode()) == (not shared)
            language.SetAsciiMode(True)
            focus(first)
            assert bool(language.IsAsciiMode()) == shared

            language.SetAsciiMode(False)
            assert press(ord("n"))
            wait_for(lambda: preedits and preedits[-1] == "n", "entered Chinese")
            language.SetAsciiMode(False)
            assert preedits[-1] == "n", "setting the same mode disturbed preedit"
            language.SetAsciiMode(True)
            wait_for(lambda: preedits and not preedits[-1], "D-Bus clears composition")
            assert not commits and not press(ord("a"))
            press(0xffe1)
            assert not language.IsAsciiMode()

            assert not press(0xff08, 4), "Ctrl+Backspace consumed while idle"
            for key in "nihao":
                assert press(ord(key))
            wait_for(lambda: pages and pages[-1] and
                     pages[-1][0] in ("你好", "1你好"), "built-in candidate")
            assert press(0xff08, 4), "Ctrl+Backspace did not reach WeTypeX"
            assert press(0x20)
            wait_for(lambda: commits == ["你好"], "built-in remained selectable")

            controller.SetCurrentIM("keyboard-us")
            try:
                language.IsAsciiMode()
            except dbus.DBusException as error:
                assert error.get_dbus_name() == "org.fcitx.Fcitx.WeTypeX1.NoInputContext"
            else:
                raise AssertionError("language state was returned for another input method")
            controller.SetCurrentIM("wetypex")
            assert not language.IsAsciiMode(), "switching input methods forgot the app"
            print("PASS: default English, app" + ("-shared" if shared else "-specific")
                  + " language, D-Bus, Shift, and Ctrl+Backspace")

            assert not press(ord("b"), 4), "Ctrl+B was swallowed"
            assert not key_event(ord("x")), "tmux's command landed in the IME"
            assert not key_event(ord("x")), "repeated tmux command landed in the IME"
            assert not key_event(ord("x"), release=True), "command release was swallowed"
            assert press(ord("x")), "typing did not resume after the tmux command"
            first.Reset()
            assert not press(ord("c"), 4)
            assert press(ord("x")), "another Ctrl shortcut armed the tmux prefix"
            first.Reset()
            assert not press(ord("b"), 4)
            first.Reset()
            assert press(ord("x")), "reset kept the tmux prefix"
            first.Reset()
            assert not press(ord("b"), 4)
            focus(second)
            focus(first)
            assert press(ord("x")), "focus loss kept the tmux prefix"
            first.Reset()

            for key in "nihao":
                assert press(ord(key))
            count = len(commits)
            press(0xffe1)
            wait_for(lambda: len(commits) > count, "Shift committed the raw spelling")
            assert commits[-1] == "nihao"
            press(0xffe1)
            assert not language.IsAsciiMode()
            print("PASS: Ctrl+B sequence passthrough, ordinary shortcuts, Shift raw commit")

            for spelling, target in (("yi", "羿"), ("yixuan", "翊"), ("ji", "齑")):
                first.Reset()
                wait_for(lambda: not pages[-1], "cleared candidates")
                preedit_start = len(preedits)
                for key in spelling:
                    assert press(ord(key))
                wait_for(lambda: pages and pages[-1] and
                         preedits[-1].replace("'", "") == spelling,
                         f"initial candidates for {spelling}")
                visited = set()
                while True:
                    page = tuple(pages[-1])
                    choice = next((i for i, text in enumerate(page, 1)
                                   if text in (target, f"{i}{target}")), None)
                    if choice is not None:
                        break
                    assert page and page not in visited, (spelling, target, page)
                    visited.add(page)
                    assert press(0xff56)
                    wait_for(lambda: tuple(pages[-1]) != page,
                             f"next candidate page for {spelling} after {len(visited)} pages")
                assert len(visited) * 5 + choice > 50, (spelling, target, visited)
                updates = preedits[preedit_start:]
                assert all(a != b for a, b in zip(updates, updates[1:])), (
                    "candidate batches republished unchanged preedit", spelling, updates)
                count = len(commits)
                assert press(ord(str(choice)))
                suffix = ""
                if spelling == "yixuan":
                    suffix = "xuan"
                    wait_for(lambda: preedits[-1] == target + suffix, "late partial selection")
                    assert len(commits) == count
                    assert press(0xff0d)
                wait_for(lambda: len(commits) > count, "late selection committed")
                assert commits[-1] == target + suffix, commits
            print("PASS: single-row paging and selecting 羿, 翊, 齑 beyond rank 50")
        except Exception:
            log.seek(0)
            print(log.read()[-4000:], file=sys.stderr)
            raise
        finally:
            daemon.terminate()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--package", type=Path, required=True)
    parser.add_argument("--runtime", type=Path)
    parser.add_argument("--fcitx", default="fcitx5")
    parser.add_argument("--shared", action="store_true")
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.worker:
        exercise(args.fcitx, args.shared, args.package.resolve())
        return
    package = args.package.resolve()
    with tempfile.TemporaryDirectory(prefix="wetypex-input-check-") as directory:
        root = Path(directory)
        config = root / "config/fcitx5"
        config.mkdir(parents=True)
        (config / "config").write_text("[Hotkey]\nAltTriggerKeys=\n")
        (config / "profile").write_text(
            "[Groups/0]\nName=Default\nDefault Layout=us\nDefaultIM=wetypex\n\n"
            "[Groups/0/Items/0]\nName=keyboard-us\nLayout=\n\n"
            "[Groups/0/Items/1]\nName=wetypex\nLayout=\n\n[GroupOrder]\n0=Default\n"
        )
        (config / "wetypex.json").write_text(json.dumps({
            "standalone": True, "auto_update": False, "default_language": "english",
            "remember_language_per_app": not args.shared, "page_size": 5,
        }))
        env = {key: value for key, value in os.environ.items()
               if not key.startswith(("WETYPE_", "DBUS_")) and key not in (
                   "DISPLAY", "WAYLAND_DISPLAY", "WAYLAND_SOCKET", "XAUTHORITY")}
        env.update(HOME=str(root), XDG_CONFIG_HOME=str(root / "config"),
                   XDG_DATA_HOME=str(root / "data"), XDG_CACHE_HOME=str(root / "cache"),
                   FCITX_ADDON_DIRS=os.pathsep.join(filter(None, (
                       str(package / "lib/fcitx5"), env.get("FCITX_ADDON_DIRS")))),
                   XDG_DATA_DIRS=f"{package}/share:{os.environ.get('XDG_DATA_DIRS', '/usr/share')}")
        if args.runtime:
            env["WETYPE_RUNTIME_DIR"] = str(args.runtime.resolve())
        subprocess.run(["dbus-run-session", "--", sys.executable,
                        str(Path(__file__).resolve()), *sys.argv[1:], "--worker"],
                       env=env, timeout=60, check=True)


if __name__ == "__main__":
    main()
