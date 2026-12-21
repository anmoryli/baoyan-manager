"""用真实 PDF 检查清单顺序、草稿和权限。"""
import asyncio
import threading

import pymupdf
import pytest

from byq.services import applications, assistant_bundle as bundle, materials
from tests.conftest import make_pdf


def source(folder, name, text):
    path = folder/name
    make_pdf(path,[text])
    return path


def notice(*items):
    return dict(school="示例大学", verified=True, materials=list(items), text="合并为一个PDF，不超过 20MB。")


def test_merge_and_guard(clean_db, tmp_path):
    files = [source(tmp_path,n+".pdf",t) for n,t in
             [("获奖证书A","First"),("获奖证书B","Second"),("本科成绩单","Grade")]]
    plan = bundle.plan("a",notice("本科成绩单","获奖证书","科研证明（如有）"),files)
    assert plan["max_bytes"] == 20*1024**2 and not plan["draft"]
    result = tmp_path/"out.pdf"
    with pytest.raises(PermissionError):
        bundle.export("b",plan,result)
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(asyncio.CancelledError):
        bundle.export("a",plan,result,cancel)
    assert not result.exists()
    assert bundle.export("a",plan,result)==3
    with pymupdf.open(result) as doc:
        assert [p.get_text().strip() for p in doc]==["Grade","First","Second"]
    with pytest.raises(FileExistsError):
        bundle.export("a",plan,result)
    plan["max_bytes"]=1
    with pytest.raises(ValueError,match="超出官网"):
        bundle.export("a",plan,tmp_path/"too-big.pdf")
    assert not (tmp_path/"too-big.pdf").exists()


def test_scope_and_revocation(clean_db,tmp_path):
    school = applications.ensure_school("示例大学")
    other = applications.ensure_school("其他大学")
    path = source(tmp_path,"a.pdf","CV")
    m = materials.import_material(path,path.name,category="简历",scope_type="dedicated",
                                  scopes=[dict(school_id=school)],sync=True)
    plan = bundle.plan("a",notice("个人简历","成绩单"))
    assert plan["missing"]==["成绩单"] and plan["draft"]
    result = tmp_path/"draft.pdf"
    assert bundle.export("a",plan,result)==2
    with pymupdf.open(result) as doc:
        assert "草稿" in doc[0].get_text()
    materials.update_material(m["id"],dict(scopes=[dict(school_id=other)]))
    assert bundle.plan("a",notice("简历"))["missing"]==["简历"]
    with pytest.raises(PermissionError):
        bundle.export("a",plan,tmp_path/"revoked.pdf")


def test_ambiguous_and_changed(clean_db,tmp_path):
    files = [source(tmp_path,name+".pdf",name) for name in ("简历一","简历二")]
    assert bundle.plan("a",notice("个人简历"),files)["missing"]==["简历"]
    plan = bundle.plan("a",dict(notice("个人简历"),verified=False),files[:1])
    assert plan["draft"] and not plan["missing"]
    files[0].write_bytes(b"changed")
    with pytest.raises(ValueError,match="变更"):
        bundle.export("a",plan,tmp_path/"changed.pdf")
