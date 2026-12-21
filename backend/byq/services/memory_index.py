"""各路在当前账号的可见条目中检索，向量由本机计算，不传原文。"""
import hashlib
import math
import re
from collections import Counter, defaultdict
from datetime import datetime


def age(timestamp, now):
    return max(0, (now - datetime.fromisoformat(timestamp).timestamp()) / 86400)


def visits(row, now):
    if not row["lastAccess"]:
        return 0
    return min(1, math.log1p(row["accessCount"]) / math.log(21)) * 2 ** (-age(row["lastAccess"], now) / 30)


def eviction(row, now):
    return .4 * (1 - row["importance"]) + .3 * (1 - visits(row, now)) + .3 * min(1, age(row["validFrom"], now) / 180)


def _vector(features):
    # 固定哈希桶和正负号让本机重启后相同的特征仍落在同一维。
    values = Counter()
    for feature in features:
        code = int.from_bytes(hashlib.blake2s(feature.encode(), digest_size=4).digest(), "big")
        values[code % 8192] += 1 if code & 8192 else -1
    norm = math.sqrt(sum(x*x for x in values.values())) or 1
    return {i: v / norm for i, v in values.items()}


def rank(rows, query, tokens, themes, now):
    if not rows:
        return []
    words, concepts = tokens(query), themes(query)
    docs, graph = [], defaultdict(set)
    freq = Counter()
    for i, row in enumerate(rows):
        text = row["title"] + " " + row["content"]
        terms = Counter(tokens(text))
        terms.update(tokens(row["title"]))
        freq.update(terms.keys())
        docs.append(terms)
        if not row["sensitive"]:
            for concept in themes(text):
                graph[concept].add(i)
    # 主题节点连接相关条目，例如「选课」经「学业」找到目标绩点。
    paths = Counter(i for concept in concepts for i in graph[concept])
    qvector = _vector(words | {"主题" + c for c in concepts})
    avg = sum(map(lambda doc: sum(doc.values()), docs)) / len(docs) or 1
    bm25, cosine = {}, {}
    for i, doc in enumerate(docs):
        overlap = words.intersection(doc)
        if overlap:
            k = 1.2 * (.25 + .75 * sum(doc.values()) / avg)
            bm25[i] = sum(math.log1p((len(docs)-freq[w]+.5)/(freq[w]+.5)) * doc[w]*2.2/(doc[w]+k) for w in overlap)
        if overlap or i in paths:
            features = list(doc.elements()) + ["主题" + c for c in concepts if i in graph[c]]
            vector = _vector(features)
            sim = sum(v*vector.get(j, 0) for j, v in qvector.items())
            if sim > 0:
                cosine[i] = sim
    # 用名次融合三路分数，防止某一路的量纲主导结果。
    fused = Counter()
    for route in (bm25, cosine, paths):
        for pos, i in enumerate(sorted(route, key=route.get, reverse=True)[:50], 1):
            fused[i] += 1 / (60 + pos)
    peak = max(fused.values(), default=1)
    candidates = dict(fused.most_common(50))
    for i, row in enumerate(rows):
        if row["pinned"] or (row["title"] == "回答偏好" and not row["sensitive"]):
            candidates.setdefault(i, peak)
    def score(i):
        row = rows[i]
        relevance = candidates[i] / peak
        freshness = 2 ** (-age(row["validFrom"], now) / 90)
        value = .55 * relevance + .2 * freshness + .2 * row["importance"] + .05 * visits(row, now)
        return row["pinned"], value + (.08 if row["protected"] else 0)
    return [rows[i] for i in sorted(candidates, key=score, reverse=True)]
