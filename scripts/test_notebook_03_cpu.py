"""Uji kode notebook 03 di CPU memakai model Qwen2 MINI (acak, beberapa MB).

Tujuannya hanya memastikan kodenya tidak error dengan versi library yang sama
seperti di Colab. Hasil training-nya tidak bermakna.

Butuh venv terpisah berisi torch (CPU), trl, transformers, peft, datasets, matplotlib.
    python scripts/test_notebook_03_cpu.py
"""
import json
import shutil
import tempfile
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

ROOT = Path(__file__).resolve().parent.parent
NB = ROOT / "notebooks" / "03_finetune_qlora.ipynb"
TINY_MODEL = "trl-internal-testing/tiny-Qwen2ForCausalLM-2.5"

# Cell muat-model versi CPU: tanpa 4-bit (bitsandbytes butuh GPU), tanpa fp16
CPU_MODEL_CELL = f"""
from transformers import AutoModelForCausalLM
model = AutoModelForCausalLM.from_pretrained("{TINY_MODEL}")
"""


def main():
    nb = json.loads(NB.read_text())
    tmp = Path(tempfile.mkdtemp())
    shutil.copytree(ROOT / "dataset", tmp / "dataset", ignore=shutil.ignore_patterns("*.json"))
    shutil.copytree(ROOT / "src", tmp / "src", ignore=shutil.ignore_patterns("__pycache__"))

    g = {"__name__": "__main__", "PROJECT_DIR": tmp}
    for i, cell in enumerate(nb["cells"]):
        if cell["cell_type"] != "code":
            continue
        src = "".join(cell["source"])
        if src.startswith("# @colab-only") or not src.strip() or src.lstrip().startswith("# from huggingface_hub"):
            continue
        if "BitsAndBytesConfig(" in src:
            src = CPU_MODEL_CELL
        src = src.replace("fp16=True, bf16=False", "fp16=False, bf16=False")
        print(f"\n===== cell {i} =====\n{src[:120]}...")
        exec(compile(src, f"cell{i}", "exec"), g)

    print("\n✅ Semua cell berjalan tanpa error.")
    shutil.rmtree(tmp)


if __name__ == "__main__":
    main()
