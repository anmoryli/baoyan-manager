"""桌面端全国轮查独立运行，某个学校响应慢时，其他官网仍能按原计划刷新。"""
import logging
import threading
import time

from .. import db
from . import desktop_catalog, devices, notices, recommended

LOG = logging.getLogger(__name__)
TOPIC = "desktop_chsi_topic"
CATALOG = "desktop_chsi_catalog"


def _save(source_id, items):
    source = {"id": source_id, "kind": "grad_school"}
    for item in items:
        # 一页全部处理后，生成器才会推进游标。中途退出可按链接安全重放。
        notices.upsert_notice(source, item, {"text": item["title"]})


def _topic():
    state = db.get_setting("desktop_topic", {})
    if time.time() < state.get("next", 0):
        return False
    try:
        _save(TOPIC, recommended.collect())
    except Exception as exc:
        LOG.warning("推免专栏刷新失败 %s", type(exc).__name__)
        state.update(error=True, next=time.time() + 60)
    else:
        state = dict(updated_at=db.now_iso(), next=time.time() + 300, error=False)
    db.set_setting("desktop_topic", state)
    return True


def _step():
    # 两个栏目共用研招网域名，轮流访问。每次调用结束后由外层统一限速。
    if not _topic():
        _save(CATALOG, desktop_catalog.step())


def start():
    def loop():
        while True:
            delay = 2
            try:
                if devices.allowed() and db.get_setting("auto_refresh", True):
                    _step()
                else:
                    delay = 5
            except Exception:
                LOG.exception("全国轮查失败，稍后从已保存的位置继续")
                delay = 15
            time.sleep(delay)

    threading.Thread(target=loop, name="byq-national", daemon=True).start()


def progress():
    result = desktop_catalog.summary()
    topic = db.get_setting("desktop_topic", {})
    result.update(enabled=bool(db.get_setting("auto_refresh", True)),
                  topic_updated=topic.get("updated_at", ""), topic_error=bool(topic.get("error")),
                  directory_error=bool(db.get_setting(desktop_catalog.KEY, {}).get("error")))
    counts = db.q1("""SELECT COUNT(*) AS total,
                      MAX(id) AS last_id FROM notices WHERE relevant=1 AND duplicate_of IS NULL""")
    # 单位目录还含科研院所。这里按学校全名与高校名录相交，统计有公告的高校。
    names = db.q("SELECT DISTINCT school FROM notices WHERE relevant=1 AND duplicate_of IS NULL AND school<>''")
    regions = desktop_catalog.regions()
    return dict(result, **counts, schools=sum(row["school"] in regions for row in names))
