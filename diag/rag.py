"""STEP 3 - Retrieval-augmented diagnosis with LangChain.

For a new measurement:
  1. compute its window features and vectors (steps 1 + 2)
  2. keep the abnormal windows (vector length above the threshold)
  3. RETRIEVE: for each abnormal window, find the most similar windows of past, labelled
     measurements -> they vote for a fault
  4. RETRIEVE: find the knowledge chunks (manual, DTCs, playbooks) that match the symptoms
  5. AUGMENT + GENERATE: put all of it into a prompt and let an LLM write the diagnosis

The LLM runs locally through Ollama (open source). Without Ollama the pipeline still runs and
prints the evidence, the similarity vote and the exact prompt it would have sent.
"""
from __future__ import annotations

import os
from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd
from langchain_core.prompts import ChatPromptTemplate

from .features import FEATURES, case_summary, describe, load_case, window_features
from .vectorstore import anomaly_score, load_all

OLLAMA_MODEL = os.environ.get("CAN_DIAG_MODEL", "llama3.2:3b")
K_NEIGHBOURS = 5
MIN_ABNORMAL_WINDOWS = 3      # fewer abnormal windows than this -> call it healthy

PROMPT = ChatPromptTemplate.from_messages([
    ("system",
     "You are a diagnosis engineer for an electric drive. You get evidence computed from a CAN "
     "measurement, the closest matching past cases with their confirmed root cause, and excerpts "
     "from the machine documentation. Classify the root cause as exactly one of: none, "
     "calibration, software, hardware, application.\n"
     "Rules:\n"
     "1. The similarity search result is the strongest evidence. Use its class and root cause "
     "unless the measurement clearly contradicts it.\n"
     "2. If no abnormal windows were found, the class is none: the drive is healthy.\n"
     "3. Use the documentation to explain the mechanism and the recommendation.\n"
     "4. Only use numbers that appear in the evidence."),
    ("human",
     "## Similarity search result\n{verdict}\n\n"
     "## Measurement summary\n{summary}\n\n"
     "## Most abnormal 10 s windows (feature values)\n{windows}\n\n"
     "## Feature meanings\n{feature_help}\n\n"
     "## Similar windows from past labelled measurements (vote)\n{similar}\n\n"
     "## Documentation excerpts\n{knowledge}\n\n"
     "Answer in this format:\n"
     "Class: <none|calibration|software|hardware|application>\n"
     "Root cause: <parameter, signal or component>\n"
     "Evidence: <3-5 bullet points with numbers from above>\n"
     "Recommendation: <next step>"),
])


def analyse(case_dir: Path | str, can_store, threshold: float) -> dict:
    """Steps 1-3: features, vectors, anomaly scores and the similarity vote."""
    feats = window_features(load_case(case_dir))
    emb = can_store.embeddings
    vecs = [emb.vector(r) for _, r in feats.iterrows()]
    feats["anomaly"] = [anomaly_score(v) for v in vecs]
    abnormal = feats[feats.anomaly > threshold]

    votes, examples = Counter(), []
    for i in abnormal.index:
        hits = can_store.similarity_search_with_score_by_vector(
            vecs[i], k=K_NEIGHBOURS, filter=lambda d: d.metadata["fault"] != "nominal")
        for doc, sim in hits:
            votes[(doc.metadata["fault"], doc.metadata["fault_class"])] += 1
        if hits:
            examples.append((float(feats.t_start_s[i]), hits[0]))

    if len(abnormal) < MIN_ABNORMAL_WINDOWS:
        verdict = ("nominal", "none")
    else:
        verdict = votes.most_common(1)[0][0]
    return {"features": feats, "abnormal": abnormal, "votes": votes, "examples": examples,
            "verdict": verdict, "summary": case_summary(feats), "vectors": vecs}


def symptom_query(result: dict) -> str:
    """Turn the strongest deviations into words, to search the documentation."""
    if result["abnormal"].empty:
        return "normal operation, no derating, no error code"
    mean_vec = np.mean([result["vectors"][i] for i in result["abnormal"].index], axis=0)
    names = list(FEATURES)
    strength = np.abs(mean_vec)
    # only the dominant deviations (at least half as strong as the strongest), max 3
    top = [j for j in np.argsort(-strength)[:3] if strength[j] >= 0.5 * strength.max()]
    words = [f"{'high' if mean_vec[j] > 0 else 'low'} {names[j]} ({FEATURES[names[j]]})" for j in top]
    return "Symptoms: " + "; ".join(words)


def build_prompt_inputs(result: dict, knowledge_store, k_docs: int = 5) -> dict:
    top = result["features"].sort_values("anomaly", ascending=False).head(6).sort_values("t_start_s")
    total = sum(result["votes"].values()) or 1
    vote_lines = [f"- {fault} ({cls}): {n} of {total} neighbour votes ({100 * n / total:.0f} %)"
                  for (fault, cls), n in result["votes"].most_common(4)]
    for t, (doc, sim) in result["examples"][:3]:
        vote_lines.append(f"- example: window t={t:.0f}s is most similar (cosine {sim:.2f}) to a past "
                          f"'{doc.metadata['fault']}' case: {doc.metadata['summary']}")
    query = symptom_query(result)
    docs = knowledge_store.similarity_search(query, k=k_docs)
    fault, cls = result["verdict"]
    if fault == "nominal":
        verdict = (f"No abnormal pattern: {len(result['abnormal'])} abnormal windows "
                   f"(at least {MIN_ABNORMAL_WINDOWS} needed). The measurement matches healthy "
                   "operation. Expected answer class: none.")
    else:
        share = 100 * result["votes"][(fault, cls)] / total
        finding = next((d.metadata["finding"] for _, (d, _) in result["examples"]
                        if d.metadata["fault"] == fault), "not recorded")
        verdict = (f"Closest known fault pattern: {fault}, class {cls} ({share:.0f} % of neighbour "
                   f"votes).\nConfirmed finding of that past case: {finding}")
    return {
        "verdict": verdict,
        "summary": "\n".join(f"- {k}: {v}" for k, v in result["summary"].items())
                   + f"\n- abnormal windows: {len(result['abnormal'])} of {len(result['features'])}",
        "windows": "\n".join(f"- {describe(r)}, anomaly={r.anomaly:.1f}" for _, r in top.iterrows()),
        "feature_help": "\n".join(f"- {k}: {v}" for k, v in FEATURES.items()),
        "similar": "\n".join(vote_lines) or "- no abnormal windows, nothing to compare",
        "knowledge": "\n\n".join(f"[{d.metadata['source']}]\n{d.page_content[:700]}" for d in docs),
    }


def get_llm():
    """Local open-source LLM through Ollama, or None if Ollama is not running."""
    try:
        import httpx
        httpx.get("http://localhost:11434/api/tags", timeout=1.0).raise_for_status()
    except Exception:
        return None
    from langchain_ollama import ChatOllama
    # num_ctx: room for the whole prompt (~3k tokens); num_predict: cap the answer length so a
    # small model can never loop forever; repeat_penalty discourages repeating the same lines
    return ChatOllama(model=OLLAMA_MODEL, temperature=0, num_ctx=8192, num_predict=500,
                      repeat_penalty=1.15)


def diagnose(case_dir: Path | str, use_llm: bool = True) -> dict:
    can_store, threshold, knowledge_store = load_all()
    result = analyse(case_dir, can_store, threshold)
    inputs = build_prompt_inputs(result, knowledge_store)
    llm = get_llm() if use_llm else None
    if llm is not None:
        chain = PROMPT | llm                     # LangChain: prompt template -> chat model
        result["answer"] = chain.invoke(inputs).content
    else:
        result["answer"] = None
    result["prompt"] = PROMPT.format(**inputs)
    return result


def evaluate(test_seed: int = 4) -> pd.DataFrame:
    """Benchmark the similarity vote (no LLM) on measurements that were NOT in the library."""
    from .vectorstore import DATA
    can_store, threshold, _ = load_all()
    idx = pd.read_csv(DATA / "ground_truth" / "index.csv")
    rows = []
    for _, r in idx[idx.seed == test_seed].iterrows():
        res = analyse(DATA / "cases" / r.case_id, can_store, threshold)
        fault, cls = res["verdict"]
        rows.append({"case_id": r.case_id, "true_fault": r.fault, "predicted": fault,
                     "predicted_class": cls, "abnormal_windows": len(res["abnormal"]),
                     "correct": fault == r.fault})
    return pd.DataFrame(rows)
