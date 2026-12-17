"""单独运行的通知采集进程。只访问自己的采集库和公开的学校公告。"""
from contextlib import closing
from pathlib import Path
import json
import logging
import os
import sqlite3
import time
import uuid
from urllib.parse import urlsplit

from . import config, db
from .services import notices

LOG = logging.getLogger("collector")
DATA = Path(__file__).parent / "data"
NATIONAL = "chsi_national"


def prepare():
    if not os.environ.get("BYQ_DATA_DIR") or config.DATA_DIR.name != "collector":
        raise RuntimeError("请为独立采集进程指定以 collector 结尾的 BYQ_DATA_DIR")
    config.ensure_dirs()
    db.init_db()
    if not notices.load_builtin_sources():
        raise RuntimeError("缺少内置采集源")
    # 研招网有自己的轮转进度，禁止通用列表任务重复抓取。
    db.execute("""INSERT OR IGNORE INTO sources(id,name,list_url,enabled)
                  VALUES(?, '研招网 · 招生单位公告','https://yz.chsi.com.cn/sch/',0)""", (NATIONAL,))


def scan_national():
    from .services import national
    source = notices.get_source(NATIONAL)
    try:
        for item in national.collect():
            notices.upsert_notice(source, item, {"text": item["title"]})
        count = db.q1("SELECT COUNT(*) AS n FROM notices WHERE source_id=?", (NATIONAL,))["n"]
        db.execute("""UPDATE sources SET last_checked_at=?,last_status='ok',last_error='',item_count=?
                      WHERE id=?""", (db.now_iso(), count, NATIONAL))
    except Exception as exc:
        db.execute("UPDATE sources SET last_checked_at=?,last_status='error',last_error=? WHERE id=?",
                   (db.now_iso(), str(exc)[:300], NATIONAL))
        LOG.exception("研招网采集失败")


def publish(root: Path, catalog: list[dict]):
    """变更后才发新序号，客户端可从上次成功的页继续拉取。"""
    stamp = db.now_iso()
    schools = {s["school"]: dict(s, direct=0, ok=0, official=0, national=0, aggregated=0)
               for s in json.loads((DATA / "universities.json").read_text(encoding="utf8"))}
    sources = db.q("SELECT school,name,last_status,last_checked_at,last_error,item_count FROM sources")
    for source in sources:
        school = schools.get(source["school"])
        if school:
            school["direct"] += 1
            school["ok"] += int(source["last_status"] == "ok")
    for entry in catalog:
        school = schools.get(entry["school"])
        if school:
            school["catalog_status"] = entry["status"]
        if entry["status"] == "失败":
            sources.append(dict(school=entry["school"], name="研招网 · " + entry["school"],
                                last_status="error", last_checked_at=entry["checked_at"],
                                last_error=entry["error"], item_count=entry["matched"]))
    with closing(sqlite3.connect(root / "feed.db")) as out, out:
        out.execute("CREATE TABLE IF NOT EXISTS publication(generation TEXT PRIMARY KEY, updated TEXT)")
        out.execute("CREATE TABLE IF NOT EXISTS feed(seq INTEGER PRIMARY KEY AUTOINCREMENT, url TEXT UNIQUE, payload TEXT)")
        if not out.execute("SELECT 1 FROM publication").fetchone():
            out.execute("INSERT INTO publication VALUES(?,?)", (uuid.uuid4().hex, stamp))
        out.execute("CREATE TEMP TABLE active(url TEXT PRIMARY KEY)")
        # 只发布公告摘要字段，名单正文、附件内容和个人信息不进入同步接口。
        for row in db.get_conn().execute("""SELECT source_id,url,title,school,college,region,year,
                stage,program,published_at AS date,apply_start,apply_end,is_aggregator
                FROM notices WHERE relevant=1 AND duplicate_of IS NULL ORDER BY id"""):
            item = dict(row)
            if urlsplit(item["url"]).scheme not in ("http", "https"):
                continue
            kind = "aggregated" if item.pop("is_aggregator") else (
                "national" if item["source_id"] == NATIONAL else "official")
            item["kind"] = kind
            if item["school"] in schools:
                schools[item["school"]][kind] += 1
            out.execute("INSERT INTO active VALUES(?)", (item["url"],))
            payload = db.jdumps(item)
            out.execute("""INSERT OR REPLACE INTO feed(url,payload) SELECT ?,?
                           WHERE NOT EXISTS(SELECT 1 FROM feed WHERE url=? AND payload=?)""",
                        (item["url"], payload, item["url"], payload))
        # 本轮取消展示或被合并的公告从公开库下架。
        out.execute("DELETE FROM feed WHERE url NOT IN (SELECT url FROM active)")
        out.execute("UPDATE publication SET updated=?", (stamp,))
    snapshot = dict(updated_at=stamp, schools=list(schools.values()), sources=sources)
    temp = root / "coverage.tmp"
    temp.write_text(db.jdumps(snapshot), encoding="utf8")
    temp.replace(root / "coverage.json")


def main():
    from .services import national
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    prepare()
    while True:
        try:
            scan_national()
            publish(config.DATA_DIR, national.catalog())
            result = notices.refresh_all(max_details=4)
            publish(config.DATA_DIR, national.catalog())
            LOG.info("新增 %s，失败来源 %s", result["new"], result["failed_sources"])
        except Exception:
            LOG.exception("本轮采集异常，下一轮重试")
        time.sleep(300)


if __name__ == "__main__":
    main()

