"""在独立测试库启动本机服务，网页关闭后立即释放测试库。"""
import logging
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading

root = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(root / "backend"), str(root / "resources/backend/site-packages")]
with tempfile.TemporaryDirectory() as folder:
    os.environ["BYQ_DATA_DIR"] = folder
    os.environ.pop("BYQ_TOKEN", None)
    from byq import db, config
    from byq.app import create_app
    from werkzeug.serving import make_server
    from flask import request
    import pymupdf

    # 模拟教务系统按列逆序写入的双栏成绩单。
    transcript = Path(folder) / "成绩单.pdf"
    with pymupdf.open() as doc:
        page = doc.new_page(width=800)
        for i, row in enumerate([["课程名称", "学分", "成绩", "绩点"] * 2,
                                 ["第一学期", "", "", "", "第二学期"],
                                 ["高等数学", "3", "90", "4", "大学英语", "2", "80", "3"]]):
            for j, value in reversed(list(enumerate(row))):
                page.insert_text((20 + j * 95, 40 + i * 22), value, fontname="china-s", fontsize=10)
        doc.save(transcript)

    config.STATIC_DIR = root / "build/win/resources/static"
    app = create_app(False, False)
    app.testing = True
    db.set_setting("ops_user_id", "smoke")
    db.set_setting("onboarding_done", True)
    app.extensions["device_check"] = lambda: True
    # 只隔离学校网站。浏览器走真实的授权上传、选材、合并、预览和下载接口。
    from byq.services import official_lookup
    official_lookup.search = lambda *a, **kw: []
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    # 让学生端实际走一次模型客户端，测试资料只送到回环地址。
    calls, extractions = [], []

    @app.post("/v1/chat/completions")
    def local_model():
        messages = request.json["messages"]
        if "长期记忆意图判断" in messages[0]["content"]:
            extractions.append(messages[1]["content"])
            return {"choices": [{"message": {"role": "assistant", "content": '{"facts":[]}'}}]}
        calls.append(messages[-1]["content"])
        # 首轮只问模型，第二轮才允许看到指定日期的任务。
        if len(calls)==1:
            return {"choices":[{"message":{"role":"assistant","content":
                    'BYQ_QUERY {"source":"日程","start":"2027-03-01","days":1}'}}]}
        return {"id": "smoke", "object": "chat.completion", "created": 1, "model": "demo",
                "choices": [{"index": 0, "finish_reason": "stop",
                             "message": {"role": "assistant", "content": "任务|核对竞赛资格|2027-03-02"}}]}

    srv = make_server("127.0.0.1", 0, app, threaded=True)
    os.environ.update(BYQ_AI_BASE_URL=f"http://127.0.0.1:{srv.server_port}/v1",
                      BYQ_AI_MODEL="demo", BYQ_AI_API_KEY="test-only")
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        subprocess.run(["node", str(root / "build/automation/growth-smoke.cjs"), str(srv.server_port), str(transcript)], check=True)
        assert len(extractions) == 1 and extractions[0] in calls[0]
        assert len(calls) == 3 and "准备数学建模" not in calls[0]
        assert "准备数学建模" in calls[1] and "测试科研" not in calls[1]
        assert "准备数学建模" not in calls[2]
    finally:
        srv.shutdown()
        db.close_all()
