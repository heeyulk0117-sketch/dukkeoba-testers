"""Replaces the focused field's content. adb cannot type accents: they are
stripped, unless the app draws its screens in a debuggable WebView (Capacitor,
Cordova debug builds): then text with non-ASCII characters (Korean...) is
inserted through the WebView's DevTools. Usage: python3 scripts/android/type.py "text" """
import json, os, re, shlex, subprocess, sys, unicodedata, urllib.request


def prepare_lines(text):
    """Strip accents and control characters, splitting newlines into separate lines."""
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    normalized = ascii_text.replace("\r\n", "\n").replace("\r", "\n").replace("\t", " ")
    cleaned = "".join(ch for ch in normalized if ch == "\n" or 32 <= ord(ch) < 127)
    return cleaned.split("\n")


def quote_adb_text(line):
    """Encode spaces for `adb shell input text` and quote for the device's /bin/sh."""
    return shlex.quote(line.replace(" ", "%s"))


def webview_insert(text, env):
    """Inserts text into the focused field of the app's WebView (Input.insertText),
    which takes any character. Returns True when the WebView took it."""
    try:
        import websocket  # websocket-client
    except ImportError:
        return False

    def adb(*args):
        return subprocess.run(["adb", *args], env=env, capture_output=True, text=True, timeout=15)

    try:
        app = os.environ.get("APP_ID", "")
        pids = adb("shell", "pidof", app).stdout.split() if re.fullmatch(r"[A-Za-z0-9._-]+", app) else []
        socks = re.findall(r"@(webview_devtools_remote_(\d+))", adb("shell", "cat", "/proc/net/unix").stdout)
        name = next((s for s, pid in socks if pid in pids), None) or (socks[0][0] if len(socks) == 1 else None)
        if not name or adb("forward", "tcp:9339", "localabstract:" + name).returncode:
            return False
        with urllib.request.urlopen("http://127.0.0.1:9339/json", timeout=10) as r:
            pages = json.load(r)
        page = next((p for p in pages if p.get("type") == "page" and p.get("webSocketDebuggerUrl")), None)
        if not page:
            return False
        ws = websocket.create_connection(page["webSocketDebuggerUrl"], timeout=10, suppress_origin=True)
        try:
            ws.send(json.dumps({"id": 1, "method": "Input.insertText", "params": {"text": text}}))
            while True:
                msg = json.loads(ws.recv())
                if msg.get("id") == 1:
                    return "error" not in msg
        finally:
            ws.close()
    except Exception:
        return False


def type_text(text, env=None):
    lines = prepare_lines(text)
    log = os.environ.get("ECR_ACTION_LOG")
    if log:  # one note for the whole typing, instead of one per key (see scripts/android/shim/adb)
        try:
            with open(log, "a", encoding="utf-8") as f:
                f.write("0\ttype\t" + " ".join(lines) + "\n")
        except OSError:
            pass
    run_env = dict(os.environ if env is None else env, ECR_SHIM_QUIET="1")
    subprocess.run(["adb", "shell", "input", "keyevent", "KEYCODE_MOVE_END"], env=run_env)
    subprocess.run(["adb", "shell", "input", "keyevent", *(["67"] * 40)], env=run_env)  # 40 backspaces
    full = text.replace("\r\n", "\n").replace("\r", "\n")
    if any(ord(ch) > 126 for ch in full) and webview_insert(full, run_env):
        return "webview"
    for idx, line in enumerate(lines):
        if idx > 0:
            subprocess.run(["adb", "shell", "input", "keyevent", "KEYCODE_ENTER"], env=run_env)
        if line:
            subprocess.run(["adb", "shell", "input", "text", quote_adb_text(line)], env=run_env)


if __name__ == "__main__":
    how = type_text(sys.argv[1])
    print("typed" + (" (WebView, all characters)" if how == "webview" else "") + ": check it on the next screenshot")
