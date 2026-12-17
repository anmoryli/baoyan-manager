"""Windows 设备标识。数据库只记所选网卡的摘要，私钥交给系统凭据库。"""
import base64
import hashlib
import json
import os
import re
import subprocess
import threading

import keyring
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from .. import config, db

_SELECTION = "device_permanent_mac_sha256"
_KEY_NAME = "device-ed25519"
_KEY_LOCK = threading.Lock()


def _adapters():
    if os.name != "nt":
        raise ValueError("请在 Windows 电脑上读取实体网卡。")
    command = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$cards = Get-CimInstance -Namespace root/StandardCimv2 -ClassName MSFT_NetAdapter |
    Select-Object HardwareInterface,Virtual,InterfaceType,PermanentAddress,PnPDeviceID
ConvertTo-Json -InputObject @($cards) -Compress
"""
    executable = os.path.join(os.environ["SystemRoot"], "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
    try:
        result = subprocess.run(
            [executable, "-NoProfile", "-NonInteractive", "-Command", command],
            capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW, timeout=15, check=True,
        )
        return json.loads(result.stdout)
    except (OSError, subprocess.SubprocessError, ValueError):
        raise ValueError("读取网卡失败，请检查 Windows 管理服务和网卡驱动。") from None


def permanent_mac() -> str:
    """优先选内置网卡。上次选中的网卡还在，就沿用原来的选择。"""
    previous = db.get_setting(_SELECTION)
    candidates = []
    for card in _adapters():
        if (card["HardwareInterface"] is not True or card["Virtual"] is not False
                or card["InterfaceType"] not in (6, 71)):
            continue
        address = re.sub("[:-]", "", card["PermanentAddress"] or "").upper()
        # 排除全零、组播和本地管理地址，只使用厂商分配的单播地址。
        if not re.fullmatch("[0-9A-F]{12}", address) or not int(address, 16) or int(address[:2], 16) & 3:
            continue
        mac = ":".join(address[i:i+2] for i in range(0, 12, 2))
        digest = hashlib.sha256(mac.encode("ascii")).hexdigest()
        internal = (card["PnPDeviceID"] or "").upper().startswith(("PCI\\", "ACPI\\", "SD\\"))
        candidates.append((digest != previous, not internal, mac, digest))
    if not candidates:
        raise ValueError("未找到实体网卡的永久地址，请启用有线或无线网卡并检查驱动。")
    changed, _, mac, digest = min(candidates)
    if changed:
        db.set_setting(_SELECTION, digest)
    return mac


def device_key() -> Ed25519PrivateKey:
    """只在首次使用时生成，凭据库异常或数据损坏时直接报错。"""
    with _KEY_LOCK:
        saved = keyring.get_password(config.KEYRING_SERVICE, _KEY_NAME)
        if saved is not None:
            return Ed25519PrivateKey.from_private_bytes(base64.b64decode(saved, validate=True))
        key = Ed25519PrivateKey.generate()
        encoded = base64.b64encode(key.private_bytes_raw()).decode("ascii")
        keyring.set_password(config.KEYRING_SERVICE, _KEY_NAME, encoded)
        return key
