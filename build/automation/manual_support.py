"""手册截图用的本地演示模型接口（OpenAI 兼容）。仅用于生成手册中的 AI 界面截图。

用法：python manual_support.py  → 打印 base_url，然后保持运行。
"""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
from tests.fakes import FakeLlm  # noqa: E402

ANSWER = (
    "根据你的档案和本机通知，建议把示例大学计算机科学与技术学院作为第一志愿：\n"
    "1. 硬性条件：通知要求专业排名前 20%、英语六级 425 分以上，你都满足。\n"
    "2. 匹配理由：你的科研经历是分布式事务调度，与该院的研究方向一致。\n"
    "3. 下一步：在 2027 年 1 月 15 日前完成报名，并按清单准备成绩单、排名证明和个人陈述。\n"
    "提醒：以上条件来自通知原文的解析结果，最终请以官网原文为准。"
)
TOOL_ARGS = {
    "school": "示例大学",
    "college": "计算机科学与技术学院",
    "program": "计算机科学与技术",
    "batch": "预推免",
    "reason": "你的排名 5/120（前 4.2%）和六级 560 分都满足通知里的明文条件；学院方向与你的科研经历一致。",
    "next_step": "在 2027 年 1 月 15 日前提交成绩单、排名证明和个人陈述",
}
llm = FakeLlm(answer=ANSWER, tool_args=TOOL_ARGS, token_delay=0.06)
print(json.dumps({"base_url": llm.base_url, "model": "demo-model"}), flush=True)
try:
    while True:
        time.sleep(3600)
except KeyboardInterrupt:
    pass
