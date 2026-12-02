"""STEP 2 - Turn CAN windows and fault knowledge into vectors and store them.

Two vector stores (both LangChain `InMemoryVectorStore`, saved as JSON files):

1. **CAN store**: every 10 s window of every *labelled* past measurement becomes a vector.
   The "embedding model" here is simple and fully explainable: subtract the healthy average
   and divide by the spread (z-score). So a vector says "how far, and in which direction,
   does this window deviate from a healthy drive?".
     - the *length* of the vector = how abnormal the window is (anomaly score)
     - the *direction* of the vector = what kind of fault it looks like
   Each stored window carries its label (which fault the measurement had).

2. **Knowledge store**: the manual, DTC catalogue, fault tree and playbooks in `knowledge/`,
   split into chunks and embedded with a small open-source text model (FastEmbed, bge-small).

Build both:  python -m diag build
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings
from langchain_core.vectorstores import InMemoryVectorStore

from .features import FEATURES, describe, load_case, window_features

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
STORE = DATA / "vectorstore"
KNOWLEDGE = ROOT / "knowledge"
TEXT_MODEL = "BAAI/bge-small-en-v1.5"
LIBRARY_SEEDS = (0, 1, 2, 3)      # measurements the system learns from; seed 4 is kept for testing


# --------------------------------------------------------------------------- CAN windows
class CanFeatureEmbeddings(Embeddings):
    """Embedding 'model' for CAN windows: z-score relative to healthy windows.

    A document is the JSON of one feature row, so LangChain can call it like any embedder.
    """

    def __init__(self, center: dict, scale: dict):
        self.center, self.scale = center, scale

    @classmethod
    def fit(cls, healthy: pd.DataFrame, everything: pd.DataFrame) -> "CanFeatureEmbeddings":
        cols = list(FEATURES)
        center = healthy[cols].median()
        # unit = normal spread of a healthy drive, so "3" means "3x more than normal noise".
        # Features that never move when healthy (flags) get 10 % of their overall spread.
        floor = 0.1 * everything[cols].std()
        scale = np.maximum(healthy[cols].std().fillna(0), floor).replace(0, 1.0)
        return cls(center.to_dict(), scale.to_dict())

    def vector(self, row) -> list[float]:
        v = [(row[f] if pd.notna(row[f]) else self.center[f]) for f in FEATURES]   # missing -> healthy
        c = np.array([self.center[f] for f in FEATURES])
        s = np.array([self.scale[f] for f in FEATURES])
        return ((np.array(v, dtype=float) - c) / s).tolist()

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self.vector(json.loads(t)) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self.vector(json.loads(text))


def anomaly_score(vec) -> float:
    """Length of the vector = distance from a healthy drive."""
    return float(np.linalg.norm(vec))


def library_index(seeds=LIBRARY_SEEDS) -> pd.DataFrame:
    """Which labelled cases form the library. Labels come from data/ground_truth (benchmark data)."""
    idx = pd.read_csv(DATA / "ground_truth" / "index.csv")
    return idx[idx.seed.isin(seeds)]


def build_can_store(seeds=LIBRARY_SEEDS) -> tuple[InMemoryVectorStore, float]:
    """Embed all windows of the labelled library cases. Returns the store and the anomaly threshold."""
    frames = []
    for _, r in library_index(seeds).iterrows():
        gt = json.loads((DATA / "ground_truth" / f"{r.case_id}.json").read_text())
        f = window_features(load_case(DATA / "cases" / r.case_id))
        f["case_id"], f["fault"], f["fault_class"] = r.case_id, gt["fault"], gt["fault_class"]
        # the confirmed finding of that past case, as an engineer would have written it down
        f["finding"] = f"{gt['description']} Root cause: {gt['root_cause']}."
        frames.append(f)
    allw = pd.concat(frames, ignore_index=True)
    healthy = allw[allw.fault == "nominal"]
    emb = CanFeatureEmbeddings.fit(healthy, allw)

    # threshold: a bit above the most abnormal *healthy* window
    healthy_scores = [anomaly_score(emb.vector(r)) for _, r in healthy.iterrows()]
    threshold = 1.5 * float(np.percentile(healthy_scores, 99))

    docs = []
    for _, r in allw.iterrows():
        score = anomaly_score(emb.vector(r))
        # a window of a faulty measurement that still looks healthy (e.g. before the fault
        # started) is stored as "nominal" - otherwise it would teach the wrong lesson
        label = r.fault if score > threshold else "nominal"
        cls = r.fault_class if score > threshold else "none"
        finding = r.finding if score > threshold else "Healthy operation."
        docs.append(Document(
            page_content=json.dumps({f: (None if pd.isna(r[f]) else float(r[f])) for f in FEATURES}),
            metadata={"case_id": r.case_id, "t_start_s": float(r.t_start_s), "fault": label,
                      "fault_class": cls, "anomaly": round(score, 2), "summary": describe(r),
                      "finding": finding}))
    store = InMemoryVectorStore(embedding=emb)
    store.add_documents(docs)
    return store, threshold


# --------------------------------------------------------------------------- knowledge text
class FastEmbedText(Embeddings):
    """Small local text-embedding model (downloads ~70 MB once, then runs offline)."""

    def __init__(self, model_name: str = TEXT_MODEL):
        from fastembed import TextEmbedding
        self.model = TextEmbedding(model_name=model_name)

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [v.tolist() for v in self.model.embed(texts)]

    def embed_query(self, text: str) -> list[float]:
        return next(iter(self.model.query_embed(text))).tolist()


def knowledge_chunks(folder: Path = KNOWLEDGE) -> list[Document]:
    """Split markdown files at headings and CSV files into one chunk per row."""
    docs = []
    for path in sorted(folder.rglob("*")):
        src = str(path.relative_to(folder))
        if path.suffix == ".md":
            title, buf = path.stem, []
            for line in path.read_text().splitlines() + ["# end"]:
                if line.startswith("#"):
                    text = "\n".join(buf).strip()
                    if text:
                        docs.append(Document(page_content=f"{title}\n{text}", metadata={"source": src}))
                    title, buf = line.lstrip("# "), []
                else:
                    buf.append(line)
        elif path.suffix == ".csv":
            df = pd.read_csv(path)
            for _, row in df.iterrows():
                text = "; ".join(f"{k}: {v}" for k, v in row.items() if pd.notna(v))
                docs.append(Document(page_content=f"{path.stem}: {text}", metadata={"source": src}))
    return docs


def build_knowledge_store() -> InMemoryVectorStore:
    store = InMemoryVectorStore(embedding=FastEmbedText())
    store.add_documents(knowledge_chunks())
    return store


# --------------------------------------------------------------------------- save / load
def build_all(out: Path = STORE) -> None:
    out.mkdir(parents=True, exist_ok=True)
    can_store, threshold = build_can_store()
    can_store.dump(str(out / "can_windows.json"))
    emb: CanFeatureEmbeddings = can_store.embeddings
    (out / "can_embedding.json").write_text(json.dumps(
        {"center": emb.center, "scale": emb.scale, "threshold": threshold}, indent=2))
    build_knowledge_store().dump(str(out / "knowledge.json"))
    n = len(can_store.store)
    print(f"CAN store: {n} windows, anomaly threshold {threshold:.2f}  ->  {out}")


def load_all(folder: Path = STORE) -> tuple[InMemoryVectorStore, float, InMemoryVectorStore]:
    if not (folder / "can_windows.json").exists():
        raise FileNotFoundError("vector store missing - run:  python -m diag build")
    cfg = json.loads((folder / "can_embedding.json").read_text())
    emb = CanFeatureEmbeddings(cfg["center"], cfg["scale"])
    can_store = InMemoryVectorStore.load(str(folder / "can_windows.json"), embedding=emb)
    know = InMemoryVectorStore.load(str(folder / "knowledge.json"), embedding=FastEmbedText())
    return can_store, cfg["threshold"], know
