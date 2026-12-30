#!/usr/bin/env python3
"""The permanent signing key of the public Android app (D-571). Android accepts an update only with the same key, so it is made once and never replaced.

  signing.py create               make the key, its password and a second copy; refuses when a key was made before
  signing.py status               key, password and second copy are there, right and outside the repository; no secret is shown
  signing.py copy-password        put the password on the clipboard for 60 seconds, for your password manager; it is not shown
  signing.py restore FOLDER       bring the key back from a copy; asks for the password without showing it

The key lies in %USERPROFILE%\\.r3hd-signing (or R3HD_SIGNING_HOME). Its password beside it is encrypted by Windows for this user on this computer
(DPAPI), so a copy of the folder alone is useless elsewhere without the password. No secret goes into arguments, output, logs or files of the project.
The public part is config/release/android_signing.json. How to recover: docs/development/ANDROID_SIGNING.md."""
import argparse
import ctypes
import getpass
import json
import os
import re
import secrets
import shutil
import string
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CONFIG = ROOT / "config/release/android_signing.json"
STORE, SECRET, NOTE = "rayman3hd-android-release.p12", "password.dpapi", "READ ME.txt"
VARIABLE = "R3HD_SIGNING_PASSWORD"
ALIAS = "r3hd-release"
NAME = "CN=Rayman 3 HD Recompiled, OU=Android releases"
QUIET = 0x08000000 if os.name == "nt" else 0
TEXT = """The Android signing key of Rayman 3 HD Recompiled.

rayman3hd-android-release.p12   the private key, encrypted with its password. Never publish it.
password.dpapi                  the password, readable only by the Windows account that made it, on its computer.

On another computer you need the password from your password manager:
  python tools/portability/android/signing.py restore FOLDER_WITH_THIS_FILE
Without key and password no later version can be installed over the published app.
"""


def home() -> Path:
    return Path(os.environ.get("R3HD_SIGNING_HOME") or Path.home() / ".r3hd-signing")


def backup() -> Path:
    return Path(os.environ.get("R3HD_SIGNING_BACKUP") or r"D:\R3HD-signing-backup")


def config() -> dict:
    return json.loads(CONFIG.read_text(encoding="utf-8")) if CONFIG.is_file() else {}


def outside(folder: Path) -> Path:
    f = folder.resolve()
    if any((p / ".git").exists() for p in (f, *f.parents)):
        sys.exit(f"{f} is inside a Git repository; the key must not be there")
    return f


class _Blob(ctypes.Structure):
    _fields_ = [("size", ctypes.c_uint32), ("data", ctypes.POINTER(ctypes.c_char))]


def _dpapi(data: bytes, protect: bool) -> bytes:
    if os.name != "nt":
        sys.exit(f"the stored password can be read only on Windows; elsewhere set {VARIABLE} for the one command")
    buffer = ctypes.create_string_buffer(data, len(data))
    a, b = _Blob(len(data), buffer), _Blob()
    call = getattr(ctypes.windll.crypt32, "CryptProtectData" if protect else "CryptUnprotectData")
    if not call(ctypes.byref(a), None, None, None, None, 1, ctypes.byref(b)):   # 1: never ask on the screen
        sys.exit("Windows could not read the stored password: another account or computer? See ANDROID_SIGNING.md, recovery")
    try:
        return ctypes.string_at(b.data, b.size)
    finally:
        ctypes.windll.kernel32.LocalFree(b.data)


def password() -> str:
    return os.environ.get(VARIABLE) or _dpapi((home() / SECRET).read_bytes(), False).decode()


def tool(cmd, secret: str) -> str:
    """A program that takes the password from its environment. Its output is shown only with the password taken out."""
    p = subprocess.run([str(c) for c in cmd], capture_output=True, text=True, errors="replace", env={**os.environ, VARIABLE: secret}, creationflags=QUIET)
    if p.returncode:
        sys.exit(f"{Path(str(cmd[0])).name} failed\n" + (p.stdout + p.stderr)[-2000:].replace(secret, "***"))
    return p.stdout


def keytool() -> Path:
    from build_app import EXE, java_home
    return java_home() / f"bin/keytool{EXE}"


def fingerprint(store: Path, secret: str) -> str:
    """SHA-256 of the public certificate. Reading it with the private key's request proves that the password opens the key."""
    tool([keytool(), "-certreq", "-keystore", store, "-storetype", "PKCS12", "-storepass:env", VARIABLE, "-alias", ALIAS], secret)
    text = tool([keytool(), "-J-Duser.language=en", "-list", "-v", "-keystore", store, "-storetype", "PKCS12", "-storepass:env", VARIABLE, "-alias", ALIAS], secret)
    return re.search(r"SHA256:\s*([0-9A-F:]{95})", text)[1].replace(":", "").lower()


def private(folder: Path) -> None:
    """Only this account may open the folder."""
    folder.mkdir(parents=True)
    if os.name == "nt":
        who = f"{os.environ['USERDOMAIN']}\\{os.environ['USERNAME']}"
        subprocess.run(["icacls", str(folder), "/inheritance:r", "/grant:r", f"{who}:(OI)(CI)F"], check=True, capture_output=True, creationflags=QUIET)
    else:
        folder.chmod(0o700)


def keep(folder: Path, store: Path, secret: str) -> None:
    private(folder)
    shutil.copyfile(store, folder / STORE)
    (folder / SECRET).write_bytes(_dpapi(secret.encode(), True))
    (folder / NOTE).write_text(TEXT, encoding="utf-8")


def create() -> None:
    a, b = outside(home()), outside(backup())
    if config() or a.exists() or b.exists():
        sys.exit("a key was made before (or its folder exists); it is never replaced. Use status or restore")
    alphabet = string.ascii_letters + string.digits
    secret = "".join(secrets.choice(alphabet) for _ in range(40))   # 238 bits
    private(a)
    tool([keytool(), "-genkeypair", "-keystore", a / STORE, "-storetype", "PKCS12", "-storepass:env", VARIABLE, "-alias", ALIAS, "-keyalg", "RSA", "-keysize", "4096",
          "-sigalg", "SHA256withRSA", "-validity", "36500", "-dname", NAME], secret)
    (a / SECRET).write_bytes(_dpapi(secret.encode(), True))
    (a / NOTE).write_text(TEXT, encoding="utf-8")
    keep(b, a / STORE, secret)
    print_ = fingerprint(b / STORE, secret)
    CONFIG.write_bytes((json.dumps({"note": "public facts only; the key is outside the repository (docs/development/ANDROID_SIGNING.md)", "package": "r3hd.port", "alias": ALIAS,
                                    "certificate_sha256": print_}, indent=2) + "\n").encode())
    print("made; certificate SHA-256", print_)


def status() -> int:
    want, bad = config().get("certificate_sha256"), 0
    for name, folder in (("key", home()), ("second copy", backup())):
        try:
            secret = os.environ.get(VARIABLE) or _dpapi((outside(folder) / SECRET).read_bytes(), False).decode()
            ok = bool(want) and fingerprint(folder / STORE, secret) == want
        except (OSError, SystemExit) as e:
            ok = False
            print(name, "problem:", e)
        print(f"{name}: {'right' if ok else 'NOT RIGHT'}  {folder}")
        bad += not ok
    print("certificate SHA-256", want)
    return bad


def copy_password() -> None:
    script = ("Add-Type -AssemblyName System.Windows.Forms; $t=[Console]::In.ReadToEnd(); $d=New-Object Windows.Forms.DataObject; $d.SetText($t);"
              "$z=New-Object IO.MemoryStream(,[byte[]](0,0,0,0)); 'ExcludeClipboardContentFromMonitorProcessing','CanIncludeInClipboardHistory','CanUploadToCloudClipboard'"
              " | % { $d.SetData($_,$z) }; [Windows.Forms.Clipboard]::SetDataObject($d,$true); Start-Sleep 60;"
              "if([Windows.Forms.Clipboard]::GetText() -ceq $t){[Windows.Forms.Clipboard]::Clear()}")
    print("The password is on the clipboard for 60 seconds. Save it in your password manager now.", flush=True)
    subprocess.run(["powershell.exe", "-NoProfile", "-STA", "-Command", script], input=password(), text=True, check=True, creationflags=QUIET)
    print("The clipboard was emptied.")


def restore(folder: Path) -> None:
    if home().exists():
        sys.exit(f"{home()} exists already; nothing was changed")
    secret = os.environ.get(VARIABLE) or getpass.getpass("Password from your password manager: ")
    if fingerprint(folder / STORE, secret) != config()["certificate_sha256"]:
        sys.exit("this is not the key of the published app")
    keep(outside(home()), folder / STORE, secret)
    print("restored and checked")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", choices=("create", "status", "copy-password", "restore"))
    ap.add_argument("folder", nargs="?", type=Path)
    a = ap.parse_args()
    if a.what == "restore" and not a.folder:
        ap.error("restore needs the folder of a copy")
    return {"create": create, "status": status, "copy-password": copy_password, "restore": lambda: restore(a.folder)}[a.what]() or 0


if __name__ == "__main__":
    sys.exit(main())
