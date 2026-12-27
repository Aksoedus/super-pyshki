"""Windows DPAPI at-rest protection. Plaintext exists only in process pipes/memory."""
import json
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STORE = ROOT / ".local/secrets/mark1.amvera.dpapi"


def _powershell(code, data):
    if os.name != "nt":
        raise RuntimeError("This secret store requires the owner's Windows DPAPI account")
    result = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", code], input=data, capture_output=True, text=True, encoding="utf-8")
    if result.returncode:
        raise RuntimeError("DPAPI operation failed; details suppressed")
    return result.stdout.strip()


def save_bundle(values):
    encrypted = _powershell("$ErrorActionPreference='Stop'; $v=[Console]::In.ReadToEnd(); ConvertFrom-SecureString (ConvertTo-SecureString $v -AsPlainText -Force)", json.dumps(values))
    STORE.parent.mkdir(parents=True, exist_ok=True)
    with STORE.open("x", encoding="utf-8") as stream:
        stream.write(encrypted)


def load_bundle():
    encrypted = STORE.read_text(encoding="utf-8")
    result = _powershell("$ErrorActionPreference='Stop'; $v=[Console]::In.ReadToEnd(); $s=ConvertTo-SecureString $v; $c=New-Object System.Management.Automation.PSCredential('local',$s); [Console]::Write($c.GetNetworkCredential().Password)", encrypted)
    return json.loads(result)


def copy_setup_token():
    values = load_bundle()
    _powershell("$ErrorActionPreference='Stop'; $v=[Console]::In.ReadToEnd(); Set-Clipboard -Value $v", values["ADMIN_SETUP_TOKEN"])
