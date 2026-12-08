"""Fase 8.3 — Membuat models/Modelfile untuk Ollama.

SYSTEM prompt diambil langsung dari src/prompt.py supaya SAMA PERSIS dengan
yang dipakai saat training. Template chat mengikuti format Qwen2.5
(<|im_start|> ... <|im_end|>), versi ringkas tanpa fitur tool-calling.

    python scripts/make_modelfile.py
    ollama create chat2sql -q q4_K_M -f models/Modelfile

    # versi lain (mis. v2):
    python scripts/make_modelfile.py --gguf chat2sql-v2-f16.gguf --out models/Modelfile.v2
    ollama create chat2sql-v2 -q q4_K_M -f models/Modelfile.v2
"""
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from prompt import SYSTEM  # noqa: E402

TEMPLATE = '''{{- if .Messages }}
{{- if .System }}<|im_start|>system
{{ .System }}<|im_end|>
{{ end }}
{{- range $i, $_ := .Messages }}
{{- $last := eq (len (slice $.Messages $i)) 1 -}}
{{- if eq .Role "user" }}<|im_start|>user
{{ .Content }}<|im_end|>
{{ else if eq .Role "assistant" }}<|im_start|>assistant
{{ .Content }}{{ if not $last }}<|im_end|>
{{ end }}
{{- end }}
{{- if and (ne .Role "assistant") $last }}<|im_start|>assistant
{{ end }}
{{- end }}
{{- else }}
{{- if .System }}<|im_start|>system
{{ .System }}<|im_end|>
{{ end }}{{ if .Prompt }}<|im_start|>user
{{ .Prompt }}<|im_end|>
{{ end }}<|im_start|>assistant
{{ end }}{{ .Response }}{{ if .Response }}<|im_end|>{{ end }}'''

MODELFILE = f'''# Chat2SQL: Qwen2.5-1.5B-Instruct + adapter QLoRA Text-to-SQL
# Dibuat oleh scripts/make_modelfile.py, jangan diedit manual.
FROM ./{{GGUF}}

TEMPLATE """{TEMPLATE}"""

SYSTEM """{SYSTEM}"""

PARAMETER temperature 0
PARAMETER num_predict 256
PARAMETER stop "<|im_end|>"
PARAMETER stop "<|im_start|>"
PARAMETER stop "<|endoftext|>"
'''

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--gguf", default="chat2sql-f16.gguf",
                    help="nama file GGUF, relatif terhadap folder Modelfile")
    ap.add_argument("--out", default=str(ROOT / "models" / "Modelfile"))
    args = ap.parse_args()
    out = Path(args.out)
    out.parent.mkdir(exist_ok=True)
    out.write_text(MODELFILE.replace("{GGUF}", args.gguf))
    print("Tersimpan:", out)
