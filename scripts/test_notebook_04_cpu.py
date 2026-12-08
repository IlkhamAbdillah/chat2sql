"""Uji kode notebook 04 di CPU memakai model Qwen2 MINI + adapter LoRA acak.

Hanya memastikan kodenya tidak error; hasil evaluasinya tidak bermakna.
    python scripts/test_notebook_04_cpu.py   (butuh venv berisi torch, peft, transformers)
"""
import json
import shutil
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NB = ROOT / "notebooks" / "04_evaluasi_finetune.ipynb"
TINY = "trl-internal-testing/tiny-Qwen2ForCausalLM-2.5"


def make_tiny_adapter(path: Path):
    from peft import LoraConfig, get_peft_model
    from transformers import AutoModelForCausalLM
    m = AutoModelForCausalLM.from_pretrained(TINY)
    get_peft_model(m, LoraConfig(r=4, target_modules=["q_proj", "v_proj"], task_type="CAUSAL_LM")).save_pretrained(path)


def main():
    nb = json.loads(NB.read_text())
    tmp = Path(tempfile.mkdtemp())
    shutil.copytree(ROOT / "dataset", tmp / "dataset", ignore=shutil.ignore_patterns("*.json"))
    shutil.copytree(ROOT / "src", tmp / "src", ignore=shutil.ignore_patterns("__pycache__"))
    make_tiny_adapter(tmp / "adapter")

    g = {"__name__": "__main__", "PROJECT_DIR": tmp}
    for i, cell in enumerate(nb["cells"]):
        if cell["cell_type"] != "code":
            continue
        src = "".join(cell["source"])
        if src.startswith("# @colab-only"):
            continue
        src = (src.replace('"USERNAME/qwen2.5-1.5b-chat2sql-lora"', repr(str(tmp / "adapter")))
                  .replace("N_TEST     = 50", "N_TEST     = 20")
                  .replace("MAX_NEW_TOKENS = 160", "MAX_NEW_TOKENS = 20")
                  .replace("AutoModelForCausalLM.from_pretrained(BASE_MODEL, dtype=torch.float16, device_map={\"\": 0})",
                           f"AutoModelForCausalLM.from_pretrained({TINY!r})")
                  .replace("torch.cuda.memory_allocated() / 1e9", "0.0"))
        print(f"\n===== cell {i} =====")
        exec(compile(src, f"cell{i}", "exec"), g)
    print("\n✅ Semua cell berjalan tanpa error.")
    shutil.rmtree(tmp)


if __name__ == "__main__":
    main()
