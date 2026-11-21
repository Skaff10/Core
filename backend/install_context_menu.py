import os
import shutil
import subprocess
import sys
import winreg
from typing import Optional


def _is_valid_pythonw(path: Optional[str]) -> bool:
    if not path or not os.path.isfile(path):
        return False
    if "windowsapps" in path.lower():
        return False
    return True


def resolve_pythonw(base_dir: str) -> Optional[str]:
    candidates = [
        os.path.join(base_dir, ".venv", "Scripts", "pythonw.exe"),
    ]

    # Check current running Python interpreter's sibling pythonw.exe
    if not getattr(sys, "frozen", False) and sys.executable:
        exe_dir = os.path.dirname(os.path.abspath(sys.executable))
        candidates.append(os.path.join(exe_dir, "pythonw.exe"))

    local_app_data = os.environ.get("LOCALAPPDATA", "")
    prog_files = os.environ.get("ProgramFiles", r"C:\Program Files")
    for ver in ("313", "314", "312", "311", "310"):
        if local_app_data:
            candidates.append(os.path.join(local_app_data, "Programs", "Python", f"Python{ver}", "pythonw.exe"))
        candidates.append(os.path.join(prog_files, f"Python{ver}", "pythonw.exe"))

    which_pyw = shutil.which("pythonw.exe")
    if which_pyw:
        candidates.append(which_pyw)

    for candidate in candidates:
        if _is_valid_pythonw(candidate):
            return os.path.abspath(candidate)
    return None


def resolve_context_menu_command(base_dir: Optional[str] = None) -> tuple[str, str, str]:
    """
    Returns (command_string, target_executable, target_arguments_for_shortcut).
    Prefers pythonw.exe + send_to_mobile.pyw when available, or frozen CoreServer.exe --send-to-mobile.
    """
    if base_dir is None:
        base_dir = os.path.dirname(os.path.abspath(__file__))

    if getattr(sys, "frozen", False):
        exe_path = os.path.abspath(sys.executable)
        return f'"{exe_path}" --send-to-mobile "%1"', exe_path, "--send-to-mobile"

    script = os.path.join(base_dir, "send_to_mobile.pyw")
    pythonw = resolve_pythonw(base_dir)
    if pythonw and os.path.isfile(script):
        return f'"{pythonw}" "{script}" "%1"', pythonw, f'"{script}"'

    # Fallback to installed CoreServer.exe if present
    for root_env in ("ProgramFiles(x86)", "ProgramFiles"):
        root_dir = os.environ.get(root_env)
        if root_dir:
            installed_exe = os.path.join(root_dir, "CoreCommandCenter", "CoreServer.exe")
            if os.path.isfile(installed_exe):
                return f'"{installed_exe}" --send-to-mobile "%1"', installed_exe, "--send-to-mobile"

    raise FileNotFoundError(
        f"Could not locate a valid pythonw.exe (checked {base_dir}\\.venv and system Python) or send_to_mobile.pyw."
    )


def _create_sendto_shortcut(sendto_dir: str, target_exe: str, target_args: str) -> Optional[str]:
    lnk_path = os.path.join(sendto_dir, "Mobile (CORE).lnk")
    ps_target = target_exe.replace("'", "''")
    ps_args = target_args.replace("'", "''")
    ps_lnk = lnk_path.replace("'", "''")
    ps_script = (
        "$wsh = New-Object -ComObject WScript.Shell; "
        f"$s = $wsh.CreateShortcut('{ps_lnk}'); "
        f"$s.TargetPath = '{ps_target}'; "
        f"$s.Arguments = '{ps_args}'; "
        "$s.Description = 'Send file directly to CORE Mobile App'; "
        "$s.IconLocation = 'imageres.dll,-5302'; "
        "$s.Save()"
    )
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_script],
        creationflags=flags,
        check=True,
        timeout=8,
    )
    # Remove legacy .bat helper if it exists so there aren't duplicate SendTo entries
    legacy_bat = os.path.join(sendto_dir, "Mobile (CORE).bat")
    if os.path.exists(legacy_bat):
        try:
            os.remove(legacy_bat)
        except Exception:
            pass
    return lnk_path


def install(quiet: bool = False) -> bool:
    if os.name != "nt":
        return False

    base_dir = os.path.dirname(os.path.abspath(__file__))
    try:
        cmd_string, target_exe, target_args = resolve_context_menu_command(base_dir)
    except Exception as exc:
        if not quiet:
            print(f"[ERROR] {exc}")
        return False

    # 1. Register in HKCU context menu for all files
    key_path = r"Software\Classes\*\shell\SendToMobile"
    try:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key_path) as key:
            winreg.SetValueEx(key, "", 0, winreg.REG_SZ, "Send to Mobile (CORE)")
            winreg.SetValueEx(key, "Icon", 0, winreg.REG_SZ, "imageres.dll,-5302")

        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key_path + r"\command") as cmd_key:
            winreg.SetValueEx(cmd_key, "", 0, winreg.REG_SZ, cmd_string)

        if not quiet:
            print(f"[OK] HKCU context menu registered -> {cmd_string}")
    except Exception as exc:
        if not quiet:
            print(f"[ERROR] Failed to set HKCU context menu registry keys: {exc}")
        return False

    # 2. Register in Windows 'Send to' menu (%APPDATA%\Microsoft\Windows\SendTo)
    appdata = os.environ.get("APPDATA")
    if appdata:
        sendto_dir = os.path.join(appdata, "Microsoft", "Windows", "SendTo")
        if os.path.exists(sendto_dir):
            try:
                lnk_path = _create_sendto_shortcut(sendto_dir, target_exe, target_args)
                if not quiet and lnk_path:
                    print(f"[OK] Added shortcut to 'Send to' menu: {lnk_path}")
            except Exception as exc:
                # Fallback to .bat if WScript.Shell COM fails
                bat_path = os.path.join(sendto_dir, "Mobile (CORE).bat")
                try:
                    with open(bat_path, "w", encoding="utf-8") as f:
                        f.write(f'@start "" "{target_exe}" {target_args} "%~1"\n')
                    if not quiet:
                        print(f"[OK] Added batch helper to 'Send to' menu: {bat_path}")
                except Exception as bat_exc:
                    if not quiet:
                        print(f"[WARN] Failed to create SendTo helper: {exc} / {bat_exc}")

    if not quiet:
        print("\n[SUCCESS] 'Send to Mobile (CORE)' is now installed!")
        print("Right-click any file on your PC -> 'Send to Mobile (CORE)' or 'Send to' -> 'Mobile (CORE)'.")
    return True


def ensure_context_menu_healthy() -> bool:
    """
    Checks if the HKCU SendToMobile command points to an existing executable.
    If missing or broken (e.g. pointing to a deleted .venv), repairs it automatically.
    """
    if os.name != "nt":
        return False
    key_path = r"Software\Classes\*\shell\SendToMobile\command"
    needs_repair = False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_READ) as cmd_key:
            val, _ = winreg.QueryValueEx(cmd_key, "")
            val = str(val or "").strip()
            if not val:
                needs_repair = True
            elif val.startswith('"'):
                exe_part = val.split('"')[1]
                if not os.path.isfile(exe_part):
                    needs_repair = True
    except FileNotFoundError:
        needs_repair = True
    except Exception:
        needs_repair = True

    if needs_repair:
        return install(quiet=True)

    # Also check if SendTo folder has a stale .bat pointing to a missing executable
    appdata = os.environ.get("APPDATA")
    if appdata:
        bat_path = os.path.join(appdata, "Microsoft", "Windows", "SendTo", "Mobile (CORE).bat")
        lnk_path = os.path.join(appdata, "Microsoft", "Windows", "SendTo", "Mobile (CORE).lnk")
        if os.path.isfile(bat_path) or not os.path.isfile(lnk_path):
            return install(quiet=True)

    return True


if __name__ == "__main__":
    if not install():
        sys.exit(1)


