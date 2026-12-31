#!/usr/bin/env python3
"""The app catalogue's safety checks, with no network: downloads come from file:// URLs.

What this proves: a GitHub download whose SHA-256 differs from the one GitHub published
for that asset is refused and leaves nothing behind; a matching one is accepted and
cached; a cached file that has since changed is refused; an app that needs a newer
Android than the phone has is stopped before anything is downloaded; and every
catalogue entry with a min_sdk names a version the message can spell out.

What it cannot prove: that GitHub publishes a digest for every asset (it does for
releases made since mid-2025; older ones have none, and then the first-download hash
is what is enforced). Run by tools/check.sh.
"""

import hashlib
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
tmp = tempfile.mkdtemp(prefix="fma-cat-")
os.environ["XDG_DATA_HOME"] = os.path.join(tmp, "data")

from fma import catalog  # noqa: E402

failures = []


def check(name, cond, detail=""):
    print(f"   {'ok  ' if cond else 'FAIL'} {name}" + (f"  ({detail})" if detail and not cond else ""))
    if not cond:
        failures.append(name)


try:
    apk = os.path.join(tmp, "src", "thing-1.0-arm64-v8a.apk")
    os.makedirs(os.path.dirname(apk))
    with open(apk, "wb") as f:
        f.write(b"PK\x03\x04" + os.urandom(4096))
    good = hashlib.sha256(open(apk, "rb").read()).hexdigest()
    url = "file://" + apk
    app = catalog.App(id="thing", name="Thing", category="server", pkg="org.example.thing",
                      source="github", repo="example/thing", min_sdk=26)
    catalog.resolve = lambda a, abi="": (url, "v1.0")         # what _resolve_github returns

    # 1. GitHub says one hash, the file has another: refused, nothing cached.
    catalog._PUBLISHED[url] = "0" * 64
    try:
        catalog.fetch(app)
        msg = ""
    except catalog.CatalogError as e:
        msg = str(e)
    check("a download that does not match GitHub's SHA-256 is refused", "does not match the SHA-256 GitHub publishes" in msg, msg)
    check("and nothing is left in the cache", not any(n.endswith(".apk") or n.endswith(".part") for n in os.listdir(catalog.cache_dir())))

    # 2. The right hash: accepted.
    catalog._PUBLISHED[url] = good
    path = catalog.fetch(app)
    check("a matching download is accepted", os.path.isfile(path) and catalog._sha256_file(path) == good)

    # 3. The cached copy changes afterwards: refused on the next use.
    with open(path, "ab") as f:
        f.write(b"tampered")
    try:
        catalog.fetch(app)
        msg = ""
    except catalog.CatalogError as e:
        msg = str(e)
    check("a cached file that changed since is refused", "does not match" in msg, msg)

    # 4. Too old an Android: stopped with a sentence, before any download.
    check("Android 7.1 is told it needs Android 8", catalog.unsupported(app, 25) == "Thing needs Android 8 or newer, and this phone runs 7.1.")
    check("Android 8 is allowed", catalog.unsupported(app, 26) == "")
    check("an unknown API level does not block", catalog.unsupported(app, 0) == "")

    # 5. Every min_sdk in the real catalogue can be named.
    for a in catalog.load():
        if a.min_sdk:
            check(f"{a.id}: min_sdk {a.min_sdk} has a version name", a.min_sdk in catalog.ANDROID_NAMES)
finally:
    shutil.rmtree(tmp, ignore_errors=True)

if failures:
    print(f"\n{len(failures)} failed")
    sys.exit(1)
