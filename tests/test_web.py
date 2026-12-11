"""Tes API web/server.py (Chat2SQL Studio) tanpa Ollama: model diganti tiruan."""
import sqlite3
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "web"))

import server  # noqa: E402
from anime_db import create_anime_db  # noqa: E402

copilot = server.copilot


@pytest.fixture
def client(tmp_path, monkeypatch):
    db = tmp_path / "anime.db"
    create_anime_db(db)
    monkeypatch.setitem(copilot.DATABASES, server.SAMPLES["anime"], db)
    monkeypatch.setattr(server, "UPLOAD_DIR", tmp_path / "uploads")
    monkeypatch.setattr(server, "UPLOADS", {})
    monkeypatch.setattr(copilot, "_ollama_models", lambda: {"chat2sql-v3", "qwen2.5:1.5b", "qwen3.5:9b"})
    return TestClient(server.api)


def test_meta(client):
    m = client.get("/api/meta").json()
    assert m["ollama"] is True
    assert [d["id"] for d in m["databases"]] == ["ecommerce", "anime"]
    assert m["models"][0]["id"] == "chat2sql-v3"
    assert {a["id"] for a in m["approaches"]} == {"condense", "edit"}


def test_schema_and_table_preview(client):
    s = client.get("/api/schema/anime").json()
    anime = next(t for t in s["tables"] if t["name"] == "anime")
    assert anime["rows"] == 21 and anime["columns"][0] == {"name": "id_anime", "type": "INTEGER", "pk": True}
    assert s["examples"]
    r = client.get("/api/table/anime/studio").json()
    assert r["result"]["columns"][0] == "id_studio" and len(r["result"]["data"]) == 11
    assert client.get("/api/table/anime/tidak_ada").status_code == 404
    assert client.get("/api/schema/xyz").status_code == 404


def test_ask_and_run(client, monkeypatch):
    monkeypatch.setattr(copilot, "generate_sql", lambda *a, **k: ("SELECT judul FROM anime WHERE genre = 'Action'", ""))
    r = client.post("/api/ask", json={"db": "anime", "question": "Anime action?", "model": "m", "gate": False}).json()
    assert r["sql"].startswith("SELECT") and len(r["result"]["data"]) == 7 and r["status"].startswith("✅")
    r = client.post("/api/run", json={"db": "anime", "sql": "DROP TABLE anime"}).json()
    assert r["result"] is None and "ditolak" in r["status"]


def test_rewrite_generate_flow(client, monkeypatch):
    monkeypatch.setattr(copilot, "rewrite_question", lambda *a, **k: "Show the title of each anime.")
    monkeypatch.setattr(copilot, "generate_sql", lambda *a, **k: ("SELECT judul FROM anime", ""))
    r = client.post("/api/rewrite", json={"db": "anime", "text": "judul semua anime dong", "rewriter": "x"}).json()
    assert r["question"] == "Show the title of each anime."
    g = client.post("/api/generate", json={"db": "anime", "question": r["question"], "model": "m"}).json()
    assert g["sql"] == "SELECT judul FROM anime"


def test_chat_keeps_state(client, monkeypatch):
    monkeypatch.setattr(copilot, "generate_sql", lambda *a, **k: ("SELECT judul, skor FROM anime", ""))
    r1 = client.post("/api/chat", json={"db": "anime", "message": "Judul dan skor anime", "model": "m"}).json()
    assert r1["error"] is None and r1["state"]["sql"] == "SELECT judul, skor FROM anime"
    monkeypatch.setattr(copilot, "followup_sql",
                        lambda *a, **k: ("SELECT judul, skor FROM anime WHERE genre = 'Action'", "Only action."))
    r2 = client.post("/api/chat", json={"db": "anime", "message": "Yang action saja", "model": "m",
                                        "approach": "condense", "state": r1["state"]}).json()
    assert r2["understood"] == "Only action." and len(r2["result"]["data"]) == 7
    assert client.post("/api/chat", json={"db": "anime", "message": "  ", "model": "m"}).status_code == 400


def test_upload(client, tmp_path):
    src = tmp_path / "toko.db"
    conn = sqlite3.connect(src)
    conn.execute("CREATE TABLE produk (id INTEGER PRIMARY KEY, nama TEXT)")
    conn.execute("INSERT INTO produk VALUES (1, 'Kopi')")
    conn.commit()
    conn.close()
    r = client.post("/api/upload", files={"file": ("toko.db", src.read_bytes())}).json()
    assert r["label"] == "toko"
    s = client.get(f"/api/schema/{r['id']}").json()
    assert s["tables"][0]["name"] == "produk" and s["examples"] == []
    bad = client.post("/api/upload", files={"file": ("x.db", b"bukan sqlite")})
    assert bad.status_code == 400


def test_static_page(client):
    r = client.get("/")
    assert r.status_code == 200 and "Chat2SQL Studio" in r.text


def test_relations_inferred_from_column_names(client):
    rels = client.get("/api/schema/anime").json()["relations"]
    pairs = {(r["from_table"], r["from_column"], r["to_table"], r["inferred"]) for r in rels}
    assert pairs == {("anime", "id_studio", "studio", True), ("karakter", "id_anime", "anime", True),
                     ("tontonan", "id_anime", "anime", True)}


def test_relations_declared_fk_wins_and_id_naming(tmp_path):
    db = tmp_path / "toko.db"
    conn = sqlite3.connect(db)
    conn.executescript("""
        CREATE TABLE pelanggan (id INTEGER PRIMARY KEY, nama TEXT);
        CREATE TABLE produk (id INTEGER PRIMARY KEY, nama TEXT);
        CREATE TABLE pesanan (id INTEGER PRIMARY KEY, pembeli INTEGER REFERENCES pelanggan(id),
                              produk_id INTEGER, catatan TEXT);
    """)
    conn.close()
    rels = server.list_relations(server.list_tables(str(db)))
    assert {"from_table": "pesanan", "from_column": "pembeli", "to_table": "pelanggan", "to_column": "id",
            "inferred": False} in rels
    assert {"from_table": "pesanan", "from_column": "produk_id", "to_table": "produk", "to_column": "id",
            "inferred": True} in rels
    assert len(rels) == 2          # kolom "id" / "catatan" tidak dianggap relasi
