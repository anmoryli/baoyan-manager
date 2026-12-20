import pymupdf as fitz
import pytest
from byq.api.projects_api import render_resume


def test_resume_keeps_chinese_and_breaks_pages():
    pdf = render_resume("大学经历", "中文开头\n" + "实习与竞赛\n" * 42 + "获奖证书")
    with fitz.open(stream=pdf, filetype="pdf") as doc:
        assert len(doc) == 2
        assert "中文开头" in doc[0].get_text()
        assert "获奖证书" in doc[-1].get_text()


def test_resume_rejects_empty_body():
    with pytest.raises(ValueError):
        render_resume("简历", "")


def test_resume_endpoint_uses_only_chosen_text(client):
    response = client.post("/api/projects/resume", json={
        "title": "甲校申请", "content": "光学实验\n项目复盘", "other": "私密笔记",
    })
    assert response.status_code == 200
    assert response.mimetype == "application/pdf"
    with fitz.open(stream=response.data, filetype="pdf") as doc:
        text = doc[0].get_text()
        assert text.index("光学实验") < text.index("项目复盘")
        assert "私密笔记" not in text
    assert client.post("/api/projects/resume", json={"title": "甲校申请"}).status_code == 400
