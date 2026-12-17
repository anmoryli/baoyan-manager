"""验证公开通知的分页、换库重置和异常参数。"""
import sqlite3


def test_notice_feed(client, db_path):
    url = "/api/v1/notices"
    assert client.get(url).status_code == 503
    for query in ("limit=101", "after=-1", "after=bad"):
        assert client.get(url + "?" + query).status_code == 400
    folder = db_path.parent / "collector"
    folder.mkdir()
    conn = sqlite3.connect(folder / "feed.db")
    conn.executescript("""
        CREATE TABLE publication(generation TEXT, updated TEXT);
        INSERT INTO publication VALUES('new','today');
        CREATE TABLE feed(seq INTEGER PRIMARY KEY, payload TEXT);
        INSERT INTO feed VALUES(3,'{"title":"A"}'),(7,'{"title":"B"}');
    """)
    conn.close()
    first = client.get(url + "?limit=1&after=99&generation=old").get_json()
    assert first["items"] == [{"title": "A"}]
    assert first["more"] and first["after"] == 3
    last = client.get(url + "?limit=1&after=3&generation=new").get_json()
    assert last["items"] == [{"title": "B"}]
    assert not last["more"] and last["after"] == 7
