import fitz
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

