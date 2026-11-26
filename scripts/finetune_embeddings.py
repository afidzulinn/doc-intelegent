"""Fine-tune local multilingual-e5-small on curated (query, positive, negative) triplets — offline, CPU.

Input is the ``embedding_triplets`` export from ``POST /api/v1/datasets/export``: either the raw JSON
response (``{"records": [...]}``) or JSONL with one ``{"query", "positive", "negative"}`` per line.
Training runs on CPU so the RTX 3050's 4 GB VRAM stays reserved for llama-server.

    python -m scripts.finetune_embeddings triplets.jsonl \
        --output models/multilingual-e5-small-finetuned --epochs 1
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import time
from pathlib import Path
from typing import Any

from app.config import REPO_ROOT, settings
from app.security import enable_offline_network_guard

os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")

DEFAULT_OUTPUT = REPO_ROOT / "models" / "multilingual-e5-small-finetuned"


def load_triplets(path: Path) -> list[dict[str, str]]:
    raw = path.read_text(encoding="utf-8").strip()
    if not raw:
        return []
    if raw.startswith("{") and '"records"' in raw.split("\n", 1)[0]:
        records = json.loads(raw)["records"]
    else:
        records = [json.loads(line) for line in raw.splitlines() if line.strip()]
    triplets = []
    for rec in records:
        q, pos, neg = (str(rec.get(k) or "").strip() for k in ("query", "positive", "negative"))
        if q and pos and neg and pos != neg:
            triplets.append({"query": q, "positive": pos, "negative": neg})
    return triplets


def finetune_e5_from_triplets(
    triplets_path: Path,
    base_model_path: Path,
    output_dir: Path,
    *,
    epochs: int = 1,
    batch_size: int = 4,
    learning_rate: float = 2e-5,
    max_steps: int | None = None,
) -> dict[str, Any]:
    """Train with MultipleNegativesRankingLoss keeping E5 ``query: ``/``passage: `` prefixes."""
    triplets = load_triplets(triplets_path)
    if not triplets:
        raise ValueError("Tidak ada triplet valid (query, positive, negative) untuk dilatih")

    with enable_offline_network_guard():
        from sentence_transformers import InputExample, SentenceTransformer, losses
        from torch.utils.data import DataLoader

        model = SentenceTransformer(str(base_model_path), device="cpu", local_files_only=True)
        examples = [
            InputExample(texts=[f"query: {t['query']}", f"passage: {t['positive']}", f"passage: {t['negative']}"])
            for t in triplets
        ]
        loader = DataLoader(examples, shuffle=True, batch_size=batch_size)
        loss = losses.MultipleNegativesRankingLoss(model)
        steps_per_epoch = min(len(loader), max_steps) if max_steps else len(loader)

        started = time.perf_counter()
        model.fit(
            train_objectives=[(loader, loss)],
            epochs=epochs,
            steps_per_epoch=steps_per_epoch,
            warmup_steps=0,
            optimizer_params={"lr": learning_rate},
            show_progress_bar=False,
            use_amp=False,
        )
        train_seconds = time.perf_counter() - started

        # Write to a sibling temp dir first so a crash never leaves a half-written checkpoint in place.
        output_dir = Path(output_dir)
        staging = output_dir.with_name(output_dir.name + ".tmp")
        if staging.exists():
            shutil.rmtree(staging)
        model.save(str(staging), safe_serialization=True)
        if output_dir.exists():
            shutil.rmtree(output_dir)
        staging.rename(output_dir)

    return {
        "base_model": str(base_model_path),
        "output_dir": str(output_dir),
        "triplets": len(triplets),
        "epochs": epochs,
        "steps_per_epoch": steps_per_epoch,
        "batch_size": batch_size,
        "learning_rate": learning_rate,
        "device": "cpu",
        "train_seconds": round(train_seconds, 2),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("triplets", type=Path)
    parser.add_argument("--base-model", type=Path, default=settings.embedding_model_path)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--epochs", type=int, default=1)
    parser.add_argument("--batch-size", type=int, default=4)
    parser.add_argument("--learning-rate", type=float, default=2e-5)
    parser.add_argument("--max-steps", type=int)
    args = parser.parse_args()
    report = finetune_e5_from_triplets(
        args.triplets, args.base_model, args.output,
        epochs=args.epochs, batch_size=args.batch_size, learning_rate=args.learning_rate, max_steps=args.max_steps,
    )
    print(json.dumps(report, indent=2))
    print(
        f"\nLangkah berikutnya: python -m scripts.reindex_embeddings --model {report['output_dir']}\n"
        f"lalu set EMBEDDING_MODEL_PATH={report['output_dir']} dan restart API + worker."
    )


if __name__ == "__main__":
    main()
