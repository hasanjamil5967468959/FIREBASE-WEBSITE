"""
Firebase Guard — local web console
-----------------------------------
A local Flask control panel for the Firebase folder-guard tool.
Run it on your own machine; it talks to Firebase Realtime Database
directly and keeps a background watchdog thread that restores a
protected folder if it changes.

Run:
    pip install -r requirements.txt
    python app.py
Then open:  http://127.0.0.1:5000

No login/token needed — just open the page and paste a Firebase URL.
This app is meant to be reachable only from localhost. Don't expose
127.0.0.1:5000 to the internet or your local network; anyone who can
reach it has full control over every Firebase you add here.
"""

import json
import os
import re
import threading
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

import requests
from flask import Flask, jsonify, request, send_from_directory

# ================= CONFIG =================
DATA_FILE = Path(__file__).parent / "firebase_guard_data.json"
WATCH_INTERVAL = int(os.getenv("WATCH_INTERVAL", "2"))
MAX_ALERTS = 200

app = Flask(__name__, static_folder="static", template_folder="templates")

_lock = threading.Lock()
_alerts = []  # in-memory alert feed: {id, ts, fid, action, path}
_alert_seq = 0

# ================= STORAGE =================
def _load_data():
    if not DATA_FILE.exists():
        return {"databases": {}}
    try:
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        data.setdefault("databases", {})
        return data
    except Exception:
        return {"databases": {}}


def _save_data(data):
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def db_all():
    with _lock:
        return _load_data()["databases"]


def db_get(fid):
    return db_all().get(fid)


def db_add(fid, url):
    with _lock:
        data = _load_data()
        data["databases"][fid] = {
            "url": url,
            "added_at": datetime.utcnow().isoformat(),
            "protected_path": None,
            "snapshot": None,
        }
        _save_data(data)


def db_remove(fid):
    with _lock:
        data = _load_data()
        if fid in data["databases"]:
            del data["databases"][fid]
            _save_data(data)
            return True
        return False


def db_protect(fid, path, snapshot):
    with _lock:
        data = _load_data()
        if fid in data["databases"]:
            data["databases"][fid]["protected_path"] = path
            data["databases"][fid]["snapshot"] = snapshot
            _save_data(data)


def db_unprotect(fid):
    with _lock:
        data = _load_data()
        if fid in data["databases"]:
            data["databases"][fid]["protected_path"] = None
            data["databases"][fid]["snapshot"] = None
            _save_data(data)


def push_alert(fid, action, path):
    global _alert_seq
    with _lock:
        _alert_seq += 1
        _alerts.append({
            "id": _alert_seq,
            "ts": datetime.utcnow().isoformat() + "Z",
            "fid": fid,
            "action": action,
            "path": path or "/",
        })
        del _alerts[: max(0, len(_alerts) - MAX_ALERTS)]


# ================= FIREBASE HELPERS =================
FID_RE = re.compile(r"^[A-Za-z0-9_-]{1,40}$")


def normalize_url(raw: str) -> str:
    url = raw.strip().rstrip("/")
    if url.lower().endswith(".json"):
        url = url[:-5]
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    if (".firebaseio.com" not in url
            and "firebasedatabase.app" not in url
            and ".firebaseapp.com" not in url):
        host = url.replace("https://", "").replace("http://", "")
        url = f"https://{host}.firebaseio.com"
    return url


def firebase_path(path):
    return "/".join(quote(part, safe="") for part in path.split("/") if part)


def fetch_path(url, path, timeout=15):
    suffix = firebase_path(path)
    endpoint = f"{url}/{suffix}.json" if suffix else f"{url}/.json"
    r = requests.get(endpoint, timeout=timeout)
    r.raise_for_status()
    return r.json()


def put_path(url, path, value, timeout=15):
    suffix = firebase_path(path)
    endpoint = f"{url}/{suffix}.json" if suffix else f"{url}/.json"
    try:
        r = requests.put(endpoint, json=value, timeout=timeout)
        return r.status_code in (200, 204)
    except Exception as e:
        app.logger.error("Firebase restore failed for %s: %s", path, e)
        return False


def deep_equal(a, b):
    try:
        return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)
    except Exception:
        return a == b


def guard_once(fid, fb):
    path = fb.get("protected_path")
    snapshot = fb.get("snapshot")
    if path is None or snapshot is None:
        return
    try:
        current = fetch_path(fb["url"], path)
    except Exception as e:
        app.logger.error("Fetch error [%s]: %s", fid, e)
        push_alert(fid, "error", path)
        return
    if deep_equal(current, snapshot):
        return
    if put_path(fb["url"], path, snapshot):
        push_alert(fid, "restored", path)
    else:
        push_alert(fid, "restore_failed", path)


def watchdog_loop():
    while True:
        try:
            for fid, fb in db_all().items():
                if fb.get("protected_path") is not None:
                    guard_once(fid, fb)
        except Exception as e:
            app.logger.error("Watchdog loop error: %s", e)
        time.sleep(WATCH_INTERVAL)


# ================= PAGES =================
@app.get("/")
def index():
    index_file = Path(app.template_folder) / "index.html"
    if index_file.exists():
        return send_from_directory(app.template_folder, "index.html")
    return (
        "<h2>Firebase Guard API is running</h2>"
        "<p>Dashboard file missing: templates/index.html</p>"
        "<p>Please add your original templates/index.html to the project.</p>"
        "<p>Health check: <a href='/health'>/health</a></p>"
    ), 200


@app.get("/health")
def health():
    return jsonify({"status": "ok"})


# ================= API =================
@app.get("/api/databases")
def api_list():
    out = []
    for fid, fb in db_all().items():
        out.append({
            "id": fid,
            "url": fb["url"],
            "protected_path": fb.get("protected_path"),
            "added_at": fb.get("added_at"),
        })
    return jsonify(out)


def _project_id_from_url(url: str) -> str:
    host = url.replace("https://", "").replace("http://", "").split("/")[0]
    first = re.split(r"[.\-]", host)[0] if host else "db"
    cleaned = re.sub(r"[^A-Za-z0-9_-]", "", first) or "db"
    return cleaned[:40]


@app.post("/api/databases")
def api_add():
    body = request.json or {}
    raw_url = body.get("url", "").strip()
    fid = body.get("id", "").strip()
    if not raw_url:
        return jsonify({"error": "একটা Firebase লিংক দিন"}), 400
    url = normalize_url(raw_url)
    if not fid:
        # auto-generate a short id from the project name, de-duplicated
        base = _project_id_from_url(url)
        fid, n = base, 2
        while db_get(fid):
            fid, n = f"{base}-{n}", n + 1
    if not FID_RE.match(fid):
        return jsonify({"error": "ID শুধু অক্ষর, সংখ্যা, - ও _ হতে পারে"}), 400
    if db_get(fid):
        return jsonify({"error": f"ID '{fid}' আগেই আছে"}), 400
    try:
        root = fetch_path(url, "")
    except Exception as e:
        return jsonify({"error": f"কানেক্ট হয়নি: {e}"}), 400
    if not isinstance(root, dict):
        return jsonify({"error": "Firebase root-এ কোনো object পাওয়া যায়নি"}), 400
    db_add(fid, url)
    return jsonify({"ok": True, "id": fid})


@app.delete("/api/databases/<fid>")
def api_remove(fid):
    if db_remove(fid):
        return jsonify({"ok": True})
    return jsonify({"error": "পাওয়া যায়নি"}), 404


@app.get("/api/databases/<fid>/browse")
def api_browse(fid):
    fb = db_get(fid)
    if not fb:
        return jsonify({"error": "পাওয়া যায়নি"}), 404
    path = request.args.get("path", "")
    try:
        obj = fetch_path(fb["url"], path)
    except Exception as e:
        return jsonify({"error": str(e)}), 400
    children = []
    if isinstance(obj, dict):
        for key, value in list(obj.items())[:200]:
            children.append({"key": key, "is_folder": isinstance(value, dict)})
    return jsonify({
        "path": path,
        "is_object": isinstance(obj, dict),
        "children": children,
        "value": None if isinstance(obj, dict) else obj,
        "protected_path": fb.get("protected_path"),
    })


@app.post("/api/databases/<fid>/protect")
def api_protect(fid):
    fb = db_get(fid)
    if not fb:
        return jsonify({"error": "পাওয়া যায়নি"}), 404
    path = (request.json or {}).get("path", "")
    try:
        snapshot = fetch_path(fb["url"], path)
    except Exception as e:
        return jsonify({"error": str(e)}), 400
    db_protect(fid, path, snapshot)
    return jsonify({"ok": True})


@app.post("/api/databases/<fid>/unprotect")
def api_unprotect(fid):
    if not db_get(fid):
        return jsonify({"error": "পাওয়া যায়নি"}), 404
    db_unprotect(fid)
    return jsonify({"ok": True})


@app.post("/api/databases/<fid>/update-snapshot")
def api_update_snapshot(fid):
    fb = db_get(fid)
    if not fb:
        return jsonify({"error": "পাওয়া যায়নি"}), 404
    path = fb.get("protected_path")
    if path is None:
        return jsonify({"error": "আগে একটি folder Protect করুন"}), 400
    try:
        snap = fetch_path(fb["url"], path)
    except Exception as e:
        return jsonify({"error": str(e)}), 400
    db_protect(fid, path, snap)
    return jsonify({"ok": True})


@app.get("/api/alerts")
def api_alerts():
    since = int(request.args.get("since", 0))
    with _lock:
        new = [a for a in _alerts if a["id"] > since]
    return jsonify(new)


@app.get("/api/status")
def api_status():
    all_db = db_all()
    protected = sum(1 for fb in all_db.values() if fb.get("protected_path") is not None)
    return jsonify({
        "total": len(all_db),
        "protected": protected,
        "watch_interval": WATCH_INTERVAL,
        "last_alert_id": _alert_seq,
    })


if __name__ == "__main__":
    # Railway provides PORT and requires the app to listen on 0.0.0.0.
    host = os.getenv("HOST", "0.0.0.0")
    port = int(os.getenv("PORT", "5000"))

    threading.Thread(target=watchdog_loop, daemon=True, name="firebase-watchdog").start()

    print("=" * 60)
    print(" Firebase Guard — web console")
    print(f" Listening on {host}:{port}")
    print("=" * 60)
    app.run(host=host, port=port, debug=False)
