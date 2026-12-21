"""通过本机 HTTP 服务验证协商、分页、流事件和取消。"""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from byq.services import mcp_client as mcp


@pytest.fixture
def endpoint(app):
    received = []
    called = threading.Event()
    cancelled = threading.Event()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            method = req["method"]
            received.append((method, self.headers, req["params"]))
            if method.startswith("notifications/"):
                if method == "notifications/cancelled":
                    cancelled.set()
                self.send_response(202)
                self.end_headers()
                return
            streaming = False
            if method == "initialize":
                result = dict(protocolVersion="2025-06-18", capabilities={"tools":{}})
            elif method == "tools/list":
                if req["params"].get("cursor") == "more":
                    result = {"tools":[]}
                else:
                    result = {"tools":[{"name":"find","description":"查询公开目录",
                        "inputSchema":{"type":"object","required":["q"],"properties":{
                            "q":{"type":"string","minLength":1}}}}],"nextCursor":"more"}
            elif method == "tools/call":
                called.set()
                if req["params"]["arguments"]["q"] == "wait":
                    cancelled.wait(2)
                streaming = True
                result = {"content":[{"type":"text","text":"竞赛"}]}
            else:
                self.send_error(400)
                return
            body=json.dumps(dict(jsonrpc="2.0",id=req["id"],result=result)).encode()
            if streaming:
                body=b": ping\n\ndata: "+body+b"\n\n"
            self.send_response(200)
            self.send_header("Content-Type","text/event-stream" if streaming else "application/json")
            self.send_header("Content-Length",str(len(body)))
            if method=="initialize":
                self.send_header("Mcp-Session-Id","abc")
            self.end_headers()
            self.wfile.write(body)

    with ThreadingHTTPServer(("127.0.0.1",0),Handler) as server:
        threading.Thread(target=server.serve_forever,daemon=True).start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/mcp",received,called,cancelled
        finally:
            server.shutdown()


def enable(owner,url):
    item=mcp.discover(owner,dict(name="清单",url=url))
    key=item["tools"][0]["key"]
    assert not mcp.tools(owner)
    mcp.authorize(owner,dict(id=item["id"],revision=item["revision"],allowed=[key]))
    return key


def test_mcp_flow(endpoint):
    url,seen,_,_=endpoint
    key=enable("mcp-test-a",url)
    assert [r[0] for r in seen]==["initialize","notifications/initialized","tools/list","tools/list"]
    assert seen[2][1]["MCP-Protocol-Version"]=="2025-06-18"
    assert seen[2][1]["Mcp-Session-Id"]=="abc"
    assert mcp.tools("mcp-test-a")[0]["function"]["name"]==key
    assert mcp.preview("mcp-test-a",key,{"q":"公开信息"})["url"]==url
    with pytest.raises(PermissionError):
        mcp.call("mcp-test-b",key,{"q":"分类"},threading.Event())
    for args in ({},{"q":12},{"q":"a","id":1}):
        with pytest.raises(ValueError):
            mcp.call("mcp-test-a",key,args,threading.Event())
    assert len(seen)==4
    result=mcp.call("mcp-test-a",key,{"q":"分类"},threading.Event())
    assert "竞赛" in result
    assert seen[-1][2]=={"name":"find","arguments":{"q":"分类"}}
    mcp.discover("mcp-test-a",dict(name="清单",url=url))
    assert not mcp.tools("mcp-test-a")


def test_cancel(endpoint):
    url,_,called,cancelled=endpoint
    key=enable("mcp-test-c",url)
    cancel=threading.Event()
    def stop():
        # 等初始化和握手完成，取消通知本身仍须在两秒内收到。
        if called.wait(20):
            cancel.set()
    threading.Thread(target=stop,daemon=True).start()
    with pytest.raises(RuntimeError,match="取消"):
        mcp.call("mcp-test-c",key,{"q":"wait"},cancel)
    assert cancelled.wait(2)


@pytest.mark.parametrize("url",["http://example.org/mcp","https://bad:pass@example.org","https://example.org?token=x"])
def test_block_unsafe_endpoint(url):
    with pytest.raises(ValueError):
        mcp.discover("user",dict(name="错误地址",url=url))
