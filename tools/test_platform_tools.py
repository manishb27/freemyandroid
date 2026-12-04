#!/usr/bin/env python3
"""Getting adb, and finding it again afterwards, on the computers we cannot test on.

No network and no hardware: the CPU is faked by replacing platform.machine(),
and "binaries" are 20-byte ELF headers, which is all the tool reads. Run by
tools/check.sh.

What this proves (issue #2): on Linux ARM, `adb get` refuses before downloading
and says what to install instead; a download built for another CPU is never
handed back; an adb that `adb get` did put in place is found by every command,
not only by `adb get`; FMA_ADB pointing at the wrong CPU says so plainly; and
`adb bundle` still fetches the Linux zip for someone else's x86-64 computer.

What it cannot prove: that Google's zip runs on a real ARM Mac or Windows ARM
machine. Both are expected to; neither has been tried.
"""

import importlib.machinery
import importlib.util
import io
import os
import platform
import shutil
import stat
import sys
import tempfile
from contextlib import redirect_stdout

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from fma import adb, platform_tools as pt  # noqa: E402

failures = []


def check(name, cond, detail=""):
    print(f"   {'ok  ' if cond else 'FAIL'} {name}" + (f"  ({detail})" if detail and not cond else ""))
    if not cond:
        failures.append(name)


def fake_elf(path, machine):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    head = b"\x7fELF" + bytes([2, 1, 1, 0]) + bytes(8) + (3).to_bytes(2, "little") + machine.to_bytes(2, "little")
    with open(path, "wb") as f:
        f.write(head + bytes(44))
    os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)


def raises(fn, exc):
    try:
        fn()
    except exc as e:
        return str(e)
    return None


tmp = tempfile.mkdtemp(prefix="fma-pt-")
os.environ["XDG_DATA_HOME"] = os.path.join(tmp, "data")
os.environ["PATH"] = os.path.join(tmp, "empty-path")   # no adb on PATH
os.environ.pop("FMA_ADB", None)
adb.SDK_GUESSES = ()                                   # and none in an SDK folder
real_machine = platform.machine
ours = pt.installed_path()


def cpu(name):
    platform.machine = lambda: name


def network_forbidden(*_a, **_k):
    raise AssertionError("tried to download")


pt.download = network_forbidden

try:
    if not sys.platform.startswith("linux"):
        print("   skipped: these cases fake a Linux host")
        sys.exit(0)

    # 1. Nothing anywhere: the message points at `adb get` on a computer it works on.
    cpu("x86_64")
    msg = raises(adb.find_adb, adb.AdbError) or ""
    check("x86-64, nothing installed: says to run adb get", "adb get" in msg, msg[:80])

    # 2. The bug's second half: a download that exists is found by find_adb itself.
    fake_elf(ours, 62)
    check("x86-64: the adb that adb get downloaded is found", adb.find_adb() == ours)

    # 3. The bug's first half: ARM Linux with the x86-64 download left behind.
    cpu("aarch64")
    msg = raises(adb.find_adb, adb.AdbError) or ""
    check("aarch64: a leftover x86-64 download is not used", "x86-64" in msg and "cannot run" in msg, msg[:120])
    check("aarch64: and the message says what to install", "pacman -S android-tools" in msg and "apt install adb" in msg)
    check("aarch64: installed_adb() refuses it", pt.installed_adb() is None)

    msg = raises(pt.url_for, pt.ToolsError) or ""
    check("aarch64: url_for() refuses before any download", "x86-64" in msg and "package manager" in msg, msg[:80])
    msg = raises(pt.ensure, pt.ToolsError) or ""
    check("aarch64: ensure() refuses and never downloads", "package manager" in msg, msg[:80])
    check("aarch64: adb bundle can still name the Linux zip", pt.url_for("linux").endswith("platform-tools-latest-linux.zip"))

    # 4. `./freemyandroid adb get` says it in words and exits 1, no traceback.
    loader = importlib.machinery.SourceFileLoader("fma_cli", os.path.join(ROOT, "freemyandroid"))
    spec = importlib.util.spec_from_loader("fma_cli", loader)
    cli = importlib.util.module_from_spec(spec)
    loader.exec_module(cli)
    out = io.StringIO()
    with redirect_stdout(out):
        code = cli.cmd_adb(["get"])
    text = out.getvalue()
    check("aarch64: adb get exits 1", code == 1, f"exit {code}")
    check("aarch64: adb get prints the CPU and what to install", "aarch64" in text and "android-tools" in text, text[:160])

    # 5. A native adb in the same place is used.
    fake_elf(ours, 183)
    check("aarch64: an arm64 adb in that folder is found", adb.find_adb() == ours)

    # 6. FMA_ADB at the wrong CPU: said plainly, not "No such file or directory".
    wrong = os.path.join(tmp, "other", "adb")
    fake_elf(wrong, 62)
    os.environ["FMA_ADB"] = wrong
    msg = raises(adb.find_adb, adb.AdbError) or ""
    check("aarch64: FMA_ADB at an x86-64 adb is refused by name", "built for x86-64" in msg, msg[:80])

    # 7. A wrapper script is not an ELF file and is trusted as before.
    script = os.path.join(tmp, "wrap", "adb")
    os.makedirs(os.path.dirname(script))
    with open(script, "w") as f:
        f.write("#!/bin/sh\nexec /usr/bin/adb \"$@\"\n")
    os.chmod(script, 0o755)
    os.environ["FMA_ADB"] = script
    check("aarch64: FMA_ADB at a shell wrapper is used", adb.find_adb() == script)
    os.environ.pop("FMA_ADB")

    # 8. 32-bit ARM is refused the same way.
    cpu("armv7l")
    check("armv7l: adb get refuses too", raises(pt.url_for, pt.ToolsError) is not None)
finally:
    platform.machine = real_machine
    shutil.rmtree(tmp, ignore_errors=True)

if failures:
    print(f"\n{len(failures)} failed")
    sys.exit(1)
