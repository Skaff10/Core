import sys
import os
import json
import urllib.request
import urllib.error
import subprocess
import ctypes


def show_toast(title: str, message: str):
    # Escape quotes for PowerShell
    clean_title = title.replace('"', '`"')
    clean_msg = message.replace('"', '`"')
    ps_script = f"""
try {{
    [Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
    $template = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02)
    $nodes = $template.GetElementsByTagName("text")
    $nodes.Item(0).AppendChild($template.CreateTextNode("{clean_title}")) | Out-Null
    $nodes.Item(1).AppendChild($template.CreateTextNode("{clean_msg}")) | Out-Null
    $toast = [Windows.UI.Notifications.ToastNotification]::new($template)
    [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier("CORE Command Center").Show($toast)
}} catch {{}}
"""
    try:
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_script],
            creationflags=flags,
            timeout=4,
        )
    except Exception:
        pass


def _resolve_port() -> int:
    env_port = os.environ.get("PORT", "").strip()
    if env_port:
        try:
            p = int(env_port)
            if 1 <= p <= 65535:
                return p
        except ValueError:
            pass

    candidates = []
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        candidates.append(os.path.join(local_app_data, "CoreCommandCenter", "config.json"))
    base_dir = os.path.dirname(os.path.abspath(__file__))
    candidates.append(os.path.join(base_dir, "config.json"))

    for cfg_path in candidates:
        if os.path.isfile(cfg_path):
            try:
                with open(cfg_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                p = int(data.get("server_port", 8000))
                if 1 <= p <= 65535:
                    return p
            except Exception:
                pass
    return 8000


def push_file_to_mobile(raw_path: str) -> bool:
    cleaned = (raw_path or "").strip().strip('"')
    if not cleaned:
        return False

    full_path = os.path.abspath(cleaned)
    if not os.path.exists(full_path):
        ctypes.windll.user32.MessageBoxW(0, f"File does not exist:\n{full_path}", "CORE Send to Mobile", 0x10)
        return False

    if os.path.isdir(full_path):
        ctypes.windll.user32.MessageBoxW(
            0,
            "Sending entire folders is not yet supported. Please select individual files.",
            "CORE Send to Mobile",
            0x30,
        )
        return False

    filename = os.path.basename(full_path)
    port = _resolve_port()
    url = f"http://127.0.0.1:{port}/api/admin/push-to-mobile"
    payload = json.dumps({"file_path": full_path}).encode("utf-8")

    req = urllib.request.Request(
        url,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            if data.get("success"):
                show_toast("Sending to Mobile", f"'{filename}' pushed to connected phone")
                return True
            show_toast("Send Failed", f"Could not queue '{filename}'")
            return False
    except urllib.error.URLError:
        ctypes.windll.user32.MessageBoxW(
            0,
            f"CORE Command Center is not running on your PC (port {port}).\nPlease start the CORE backend server first.",
            "CORE - Backend Offline",
            0x30,
        )
        return False
    except Exception as exc:
        ctypes.windll.user32.MessageBoxW(0, f"Failed to send file:\n{exc}", "CORE Send to Mobile Error", 0x10)
        return False


def main():
    if len(sys.argv) < 2:
        return
    for arg in sys.argv[1:]:
        if arg.strip():
            push_file_to_mobile(arg)


if __name__ == "__main__":
    main()

