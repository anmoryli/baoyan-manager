"""只请用户选中的本机模型辨认陌生列名。分数、学分和课名一律从原表读取。"""
import asyncio
import json
import logging
import re

from . import assistant_stream, model_profiles


def local_mapper(owner, aliases):
    catalog = model_profiles.catalog(owner)
    choice = next((m for m in catalog["items"] if m["id"] == catalog["selected"]), None)
    if not choice or not choice.get("base_url") or not model_profiles._endpoint(choice["base_url"]):
        return None
    cache = {}
    required = {"name", "credit", "score"}
    allowed = set(aliases.values())

    def map_columns(cells):
        if not 3 <= len(cells) <= 18:
            return []
        labels = tuple(c[2] for c in cells)
        known = [aliases.get(re.sub(r"\s+", "", v).casefold()) for v in labels]
        # 至少两个关键表头已知才能请求，带数字的明细行不进入模型。
        if len(required.intersection(known)) != 2 or any(len(v)>28 or re.search(r"\d|@|:",v) for v in labels):
            return []
        if labels not in cache and len(cache)<2:
            cache[labels] = []
            prompt = ("按顺序给成绩单表头分配字段。只返回等长 JSON 字符串数组。"
                      "name课程名 credit学分 score成绩 gpa绩点 code课程号 term学期 year学年 "
                      "category类别 exam考核方式 attempt次数 其余用_。")
            messages = [dict(role="system",content=prompt),dict(role="user",content=json.dumps(labels,ensure_ascii=False))]
            chunks = []
            try:
                cfg = model_profiles.resolve(owner, choice["id"])
                if cfg["base_url"] != choice["base_url"]:
                    return []
                cfg["max_output_tokens"] = 160
                asyncio.run(asyncio.wait_for(assistant_stream.complete(cfg, messages, [], chunks.append), timeout=8))
                keys = json.loads("".join(chunks))
                if (isinstance(keys,list) and len(keys)==len(labels)
                        and all(isinstance(k,str) and k in allowed and (not old or k==old)
                                for k,old in zip(keys,known))
                        and all(keys.count(k)==1 for k in required)):
                    cache[labels] = keys
            except Exception as exc:
                logging.warning("本机模型表头识别失败，继续按版面解析 %s",type(exc).__name__)
        return [((c[0]+c[1])/2,k) for c,k in zip(cells,cache.get(labels,[]))]

    return map_columns
