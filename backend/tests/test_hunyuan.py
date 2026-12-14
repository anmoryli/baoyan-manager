"""混元普通消息接入，测试用虚构的通知和配置。"""
import json

import pytest

from byq.services import agent, llm


@pytest.mark.parametrize("reply", ["{}", "不是 JSON", "[]", '{"keyword":"%"}', '{"keyword":"虚构大学"}'])
def test_filters_reject_unknown_content(reply):
    assert agent._notice_filters(reply, "查询上海的预推免通知") == {}


def test_filters_only_copy_words_from_question():
    fields = {"region": "上海", "batch": "预推免", "tool": "read_material", "keyword": "北京"}
    assert agent._notice_filters(json.dumps(fields), "查询上海的预推免通知") == {"region": "上海", "batch": "预推免"}


def test_bundled_key_stays_on_original_host(monkeypatch, tmp_path):
    bundled = tmp_path / "bundled.json"
    runtime = tmp_path / "runtime.json"
    monkeypatch.setattr(llm, "BUNDLED_CONFIG", bundled)
    monkeypatch.setattr(llm, "RUNTIME_CONFIG", runtime)
    bundled.write_text(json.dumps({"base_url": "https://one.invalid/v1", "api_key": "demo", "model": "demo"}))
    assert llm.is_configured()
    llm.save_runtime_config({"base_url": "https://two.invalid/v1"})
    assert not llm.is_configured()
    llm.save_runtime_config({"api_key": "custom"})
    assert llm.is_configured()
