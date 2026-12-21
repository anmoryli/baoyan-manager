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

    config.STATIC_DIR = root / "build/win/resources/static"
    app = create_app(False, False)
    app.testing = True
    db.set_setting("ops_user_id", "smoke")
    db.set_setting("onboarding_done", True)
    app.extensions["device_check"] = lambda: True
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    # 让学生端实际走一次模型客户端，测试资料只送到回环地址。
    calls = []

    @app.post("/v1/chat/completions")
    def local_model():
        calls.append(request.json["messages"][-1]["content"])
        return {"id": "smoke", "object": "chat.completion", "created": 1, "model": "demo",
                "choices": [{"index": 0, "finish_reason": "stop",
                             "message": {"role": "assistant", "content": "任务|核对竞赛资格|2027-03-02"}}]}

    srv = make_server("127.0.0.1", 0, app, threaded=True)
    os.environ.update(BYQ_AI_BASE_URL=f"http://127.0.0.1:{srv.server_port}/v1",
                      BYQ_AI_MODEL="demo", BYQ_AI_API_KEY="test-only")
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        subprocess.run(["node", str(root / "build/automation/growth-smoke.cjs"), str(srv.server_port)], check=True)
        assert len(calls) == 2 and "准备数学建模" in calls[0] and "测试科研" not in calls[0]
        assert "准备数学建模" not in calls[1]
    finally:
        srv.shutdown()
        db.close_all()
