"""用模拟设备和凭据库测试，全程不接触主机网卡或真实密钥。"""
import hashlib
from unittest.mock import Mock

import pytest

from byq.services import device_identity as identity


def card(address, bus="PCI", **overrides):
    return dict({"HardwareInterface": True, "Virtual": False, "InterfaceType": 71,
                 "PermanentAddress": address, "PnPDeviceID": bus + "\\DEV"}, **overrides)


def test_keep_selected_adapter(monkeypatch):
    cards = [card("001122334455", "USB"), card("a0-bb-cc-dd-ee-ff"), card("D0:AA:BB:CC:DD:EE")]
    settings = {}
    monkeypatch.setattr(identity, "_adapters", lambda: cards)
    monkeypatch.setattr(identity.db, "get_setting", settings.get)
    monkeypatch.setattr(identity.db, "set_setting", settings.__setitem__)
    selected = identity.permanent_mac()
    assert selected == "A0:BB:CC:DD:EE:FF"
    assert list(settings.values()) == [hashlib.sha256(selected.encode()).hexdigest()]
    cards.reverse()
    cards.append(card("00:11:22:33:44:56", InterfaceType=6))
    assert identity.permanent_mac() == selected
    cards.pop(1)
    assert identity.permanent_mac() == "00:11:22:33:44:56"


def test_no_eligible_mac(monkeypatch):
    monkeypatch.setattr(identity.db, "get_setting", lambda _: None)
    monkeypatch.setattr(identity, "_adapters", lambda: [
        card(None), card("000000000000"), card("021122334455"), card("011122334455"),
        card("001122334455", Virtual=True), card("001122334455", HardwareInterface=False),
        card("001122334455", InterfaceType=24),
    ])
    with pytest.raises(ValueError, match="实体网卡"):
        identity.permanent_mac()


def test_device_key_reuse_and_read_failure(monkeypatch):
    vault = Mock()
    keys = Mock()
    monkeypatch.setattr(identity, "keyring", vault)
    monkeypatch.setattr(identity, "Ed25519PrivateKey", keys)
    keys.generate.return_value.private_bytes_raw.return_value = b"mock"
    vault.get_password.return_value = None
    assert identity.device_key() is keys.generate.return_value
    vault.get_password.return_value = vault.set_password.call_args.args[2]
    assert identity.device_key() is keys.from_private_bytes.return_value
    keys.from_private_bytes.assert_called_once_with(b"mock")
    vault.get_password.side_effect = RuntimeError("凭据库被锁定")
    with pytest.raises(RuntimeError):
        identity.device_key()
    keys.generate.assert_called_once()
    vault.set_password.assert_called_once()
