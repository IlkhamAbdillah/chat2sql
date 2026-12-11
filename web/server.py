"""Chat2SQL Studio: backend FastAPI untuk frontend web di web/static/.

Semua logika (SQL, rewriter, percakapan, guardrail) dipakai ulang dari app/app.py;
file ini hanya menjadikannya API JSON dan menyajikan halaman web.

    python web/server.py        → buka http://localhost:8000
    (Ollama harus menyala, sama seperti demo Gradio)
"""
from __future__ import annotations

import json
import shutil
import sqlite3
import sys
import tempfile
import uuid
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "app"))

import app as copilot  # noqa: E402  (app/app.py)

STATIC = Path(__file__).resolve().parent / "static"
UPLOAD_DIR = Path(tempfile.gettempdir()) / "chat2sql_uploads"
MAX_UPLOAD = 50 * 1024 * 1024          # 50 MB
TABLE_PREVIEW = 100

SAMPLES = {   # id → label di copilot.DATABASES
    "ecommerce": "🛒 E-commerce Indonesia",
    "anime": "🎌 Koleksi Anime",
}
UPLOADS: dict[str, dict] = {}         # id → {"label", "path"}  (hilang saat server dimatikan)

api = FastAPI(title="Chat2SQL Studio API")


# ----------------------------------------------------------------------------- helpers

def db_path(db: str) -> str:
    if db in SAMPLES:
        return str(copilot.DATABASES[SAMPLES[db]])
    if db in UPLOADS:
        return UPLOADS[db]["path"]
    raise HTTPException(404, f"Database '{db}' tidak dikenal.")


def frame(df) -> dict | None:
    """DataFrame → {"columns": [...], "data": [[...], ...]} yang aman untuk JSON."""
    if df is None:
        return None
    split = json.loads(df.to_json(orient="split", index=False))
    return {"columns": split["columns"], "data": split["data"]}


def list_tables(path: str) -> list[dict]:
    """Nama tabel, kolom (+ tipe), dan jumlah baris. Koneksi mode=ro, tanpa authorizer."""
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        names = [r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        tables = []
        for name in names:
            q = name.replace('"', '""')
            cols = [{"name": c[1], "type": (c[2] or "").upper(), "pk": bool(c[5])}
                    for c in conn.execute(f'PRAGMA table_info("{q}")')]
            rows = conn.execute(f'SELECT COUNT(*) FROM "{q}"').fetchone()[0]
            fks = [{"column": f[3], "ref_table": f[2], "ref_column": f[4]}
                   for f in conn.execute(f'PRAGMA foreign_key_list("{q}")')]
            tables.append({"name": name, "rows": rows, "columns": cols, "fks": fks})
        return tables
    finally:
        conn.close()


def list_relations(tables: list[dict]) -> list[dict]:
    """Relasi antartabel untuk diagram skema.

    1. FOREIGN KEY yang dideklarasikan (inferred=False).
    2. Kalau tidak ada, ditebak dari nama kolom (inferred=True): kolom bukan-PK yang namanya sama
       dengan PK tabel lain (anime.id_studio → studio.id_studio), atau `<tabel>_id` / `id_<tabel>`
       ketika PK tabel itu bernama `id`.
    """
    names = {t["name"].lower(): t for t in tables}
    rels, seen = [], set()

    def add(src, col, dst, ref, inferred):
        key = (src, col, dst)
        if key not in seen and dst.lower() in names:
            seen.add(key)
            rels.append({"from_table": src, "from_column": col, "to_table": names[dst.lower()]["name"],
                         "to_column": ref, "inferred": inferred})

    for t in tables:
        for fk in t.get("fks", []):
            pks = [c["name"] for c in names.get(fk["ref_table"].lower(), {}).get("columns", []) if c["pk"]]
            add(t["name"], fk["column"], fk["ref_table"], fk["ref_column"] or (pks[0] if pks else "?"), False)
    declared = {(r["from_table"], r["from_column"]) for r in rels}
    pk_owner = {}
    for t in tables:
        for c in t["columns"]:
            if c["pk"]:
                pk_owner.setdefault(c["name"].lower(), []).append(t)
    for t in tables:
        for c in t["columns"]:
            if c["pk"] or (t["name"], c["name"]) in declared:
                continue
            col = c["name"].lower()
            for owner in pk_owner.get(col, []):
                if col != "id" and owner is not t:
                    add(t["name"], c["name"], owner["name"], c["name"], True)
            for u in tables:
                pk = next((x["name"] for x in u["columns"] if x["pk"]), None)
                un = u["name"].lower()
                if u is not t and pk and pk.lower() == "id" and col in (f"{un}_id", f"id_{un}"):
                    add(t["name"], c["name"], u["name"], pk, True)
    return rels


# ----------------------------------------------------------------------------- schema request body

class AskBody(BaseModel):
    db: str
    question: str
    model: str
    gate: bool = True
    values: bool = False


class RunBody(BaseModel):
    db: str
    sql: str


class RewriteBody(BaseModel):
    db: str
    text: str
    rewriter: str


class GenerateBody(BaseModel):
    db: str
    question: str
    model: str


class ChatBody(BaseModel):
    db: str
    message: str
    model: str
    approach: str = "condense"
    state: dict = {}


# ----------------------------------------------------------------------------- endpoint

@api.get("/api/meta")
def meta():
    """Daftar database, model, rewriter, dan status Ollama untuk mengisi tampilan."""
    online = copilot._ollama_models() is not None
    dbs = [{"id": k, "label": v.split(" ", 1)[1], "icon": v.split(" ", 1)[0], "upload": False}
           for k, v in SAMPLES.items()]
    dbs += [{"id": k, "label": v["label"], "icon": "📁", "upload": True} for k, v in UPLOADS.items()]
    return {
        "ollama": online,
        "databases": dbs,
        "models": [{"id": m, "info": copilot.MODEL_INFO.get(m, "")} for m in copilot.list_models()],
        "rewriters": copilot.list_rewriters(),
        "approaches": [{"id": v, "label": k} for k, v in copilot.APPROACHES.items()],
        "max_rows": copilot.MAX_SHOW,
    }


@api.get("/api/schema/{db}")
def schema(db: str):
    path = db_path(db)
    label = SAMPLES.get(db)
    tables = list_tables(path)
    return {"tables": tables, "relations": list_relations(tables), "examples": copilot.EXAMPLES.get(label, [])}


@api.get("/api/table/{db}/{table}")
def table_rows(db: str, table: str):
    path = db_path(db)
    if table not in {t["name"] for t in list_tables(path)}:
        raise HTTPException(404, f"Tabel '{table}' tidak ada.")
    sql = f'SELECT * FROM "{table.replace(chr(34), chr(34) * 2)}" LIMIT {TABLE_PREVIEW}'
    df, status = copilot.execute(sql, path)
    return {"sql": sql, "status": status, "result": frame(df)}


@api.post("/api/upload")
async def upload(file: UploadFile = File(...)):
    data = await file.read()
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, "File lebih dari 50 MB.")
    if not data.startswith(b"SQLite format 3\x00"):
        raise HTTPException(400, "Ini bukan file database SQLite (.db / .sqlite).")
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    db_id = "up-" + uuid.uuid4().hex[:8]
    path = UPLOAD_DIR / f"{db_id}.db"
    path.write_bytes(data)
    try:
        tables = list_tables(str(path))
    except sqlite3.DatabaseError as e:
        path.unlink(missing_ok=True)
        raise HTTPException(400, f"Gagal membaca database: {e}") from e
    if not tables:
        path.unlink(missing_ok=True)
        raise HTTPException(400, "Database tidak berisi tabel.")
    UPLOADS[db_id] = {"label": Path(file.filename or "database").stem, "path": str(path)}
    return {"id": db_id, "label": UPLOADS[db_id]["label"]}


@api.post("/api/ask")
def ask(b: AskBody):
    """Pertanyaan → [penyaring] → SQL → hasil (sama dengan tab ⚡ Langsung)."""
    sql, df, status = copilot.ask(b.question, db_path(b.db), b.model, with_values=b.values, gate=b.gate)
    return {"sql": sql, "status": status, "result": frame(df)}


@api.post("/api/run")
def run(b: RunBody):
    df, status = copilot.execute(b.sql, db_path(b.db))
    return {"status": status, "result": frame(df)}


@api.post("/api/rewrite")
def rewrite(b: RewriteBody):
    question, status = copilot.step_rewrite(b.text, db_path(b.db), b.rewriter)
    return {"question": question, "status": status}


@api.post("/api/generate")
def generate(b: GenerateBody):
    sql, status = copilot.step_sql(b.question, db_path(b.db), b.model)
    return {"sql": sql, "status": status}


@api.post("/api/chat")
def chat(b: ChatBody):
    if not b.message.strip():
        raise HTTPException(400, "Pesan kosong.")
    t = copilot.chat_turn(b.message, b.state, db_path(b.db), b.model, b.approach)
    return {"error": t["error"], "understood": t["understood"], "sql": t["sql"], "status": t["status"],
            "result": frame(t["df"]), "state": t["state"]}


api.mount("/", StaticFiles(directory=STATIC, html=True), name="static")


if __name__ == "__main__":
    import uvicorn

    copilot.ensure_sample_dbs()
    shutil.rmtree(UPLOAD_DIR, ignore_errors=True)     # upload sesi sebelumnya dibuang
    print("Chat2SQL Studio → http://localhost:8000")
    uvicorn.run(api, host="127.0.0.1", port=8000)
