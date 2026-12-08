"""Mengelompokkan kesalahan prediksi SQL secara otomatis (heuristik sederhana).

Dipakai di Fase 4 (baseline) dan Fase 6 (model hasil fine-tuning) supaya
pola kesalahan kedua model bisa dibandingkan dengan cara yang sama.
"""

from __future__ import annotations

import re
from collections import Counter

_AGG_RE = re.compile(r"\b(COUNT|SUM|AVG|MIN|MAX)\s*\(", re.I)
_STR_RE = re.compile(r"'((?:[^']|'')*)'|\"([^\"]*)\"")


def _aggs(sql: str) -> Counter:
    return Counter(m.upper() for m in _AGG_RE.findall(sql))


def _select_part(sql: str) -> str:
    m = re.search(r"SELECT\s+(.*?)\s+FROM\b", sql, re.I | re.S)
    part = m.group(1) if m else ""
    part = re.sub(r"\b\w+\.", "", part)           # buang alias tabel T1.
    return re.sub(r"\s+", "", part).lower()


def _strings(sql: str) -> list[str]:
    return [a or b for a, b in _STR_RE.findall(sql)]


def classify_error(gold: str, pred: str, valid: bool, error: str | None) -> str:
    """Tebak jenis kesalahan sebuah prediksi yang EX-nya salah."""
    if not valid:
        e = (error or "").lower()
        if "guardrail" in e:
            return "ditolak guardrail"
        if "no such column" in e:
            return "error: kolom tidak ada"
        if "no such table" in e:
            return "error: tabel tidak ada"
        if "syntax" in e or "incomplete" in e:
            return "error: sintaks"
        return "error: lainnya"

    gs, ps = _strings(gold), _strings(pred)
    if gs != ps and [s.lower() for s in gs] == [s.lower() for s in ps]:
        return "nilai teks beda huruf besar/kecil"
    if _aggs(gold) != _aggs(pred):
        return "fungsi agregasi salah"
    if _select_part(gold) != _select_part(pred):
        return "kolom SELECT salah"
    if sorted(gs) != sorted(ps):
        return "nilai teks di WHERE salah"
    if ("JOIN" in gold.upper()) != ("JOIN" in pred.upper()):
        return "JOIN salah / tidak dipakai"
    return "logika lain (WHERE/JOIN/GROUP BY)"
