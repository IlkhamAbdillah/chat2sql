"""Tes src/conversation.py (tanpa Ollama)."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import conversation  # noqa: E402


class Resp:
    def __init__(self, text): self.text = text
    def raise_for_status(self): pass
    def json(self): return {"message": {"content": self.text}}


def test_condense_sends_history_and_cleans(monkeypatch):
    sent = {}

    def post(url, timeout, json):
        sent.update(json)
        return Resp('"Show the name of customers from \'Bandung\'."')

    monkeypatch.setattr(conversation.requests, "post", post)
    out = conversation.condense_question("CREATE TABLE p (nama VARCHAR)", "Tampilkan nama pelanggan.", "Hanya Bandung")
    assert out == "Show the name of customers from 'Bandung'."
    last = sent["messages"][-1]["content"]
    assert "Previous question: Tampilkan nama pelanggan." in last and "Follow-up: Hanya Bandung" in last
    assert sent["think"] is False


def test_condense_not_answerable(monkeypatch):
    monkeypatch.setattr(conversation.requests, "post", lambda *a, **k: Resp("NOT_ANSWERABLE"))
    assert conversation.condense_question("S", "q", "Siapa presiden?") == conversation.NOT_ANSWERABLE
    monkeypatch.setattr(conversation, "condense_question", lambda *a, **k: conversation.NOT_ANSWERABLE)
    assert conversation.followup_sql("S", "x", approach="condense", model="m", previous_question="q") == \
        ("", conversation.NOT_ANSWERABLE)


def test_edit_approach_packs_previous_sql(monkeypatch):
    got = {}
    monkeypatch.setattr(conversation, "generate_sql", lambda schema, q, model: (got.update(q=q) or "SELECT 1", ""))
    sql, q = conversation.followup_sql("S", "Hanya yang dari Bandung.", approach="edit", model="m",
                                       previous_sql="SELECT nama FROM p")
    assert sql == "SELECT 1"
    assert got["q"] == "Previous SQL query: SELECT nama FROM p\nModify it so that: Hanya yang dari Bandung."


def test_unknown_approach():
    with pytest.raises(ValueError):
        conversation.followup_sql("S", "x", approach="magic", model="m")
