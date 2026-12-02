"""Builds notebooks/walkthrough.ipynb (run: python notebooks/make_walkthrough.py)."""
from pathlib import Path

import nbformat as nbf

cells = []
md = lambda s: cells.append(nbf.v4.new_markdown_cell(s.strip()))
code = lambda s: cells.append(nbf.v4.new_code_cell(s.strip()))

md("""
# CAN fault diagnosis: visual walkthrough

This notebook walks through the three steps of the pipeline on real files from `data/`:

1. **Analyse** the CAN log with cantools and pandas
2. **Embed** measurement windows and documentation into vectors
3. **Diagnose** with retrieval-augmented generation (LangChain + Ollama)

Prerequisites: `python -m machine.generate --out data --variants 5` and `python -m diag build`.
""")
code("""
import os, sys, warnings
from pathlib import Path
warnings.filterwarnings("ignore")
ROOT = Path.cwd() if (Path.cwd() / "diag").exists() else Path.cwd().parent
os.chdir(ROOT); sys.path.insert(0, str(ROOT))

import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
plt.rcParams.update({"figure.dpi": 110, "axes.grid": True, "grid.alpha": 0.3})

index = pd.read_csv("data/ground_truth/index.csv")
test_cases = index[index.seed == 4].set_index("fault").case_id   # never seen by the vector store
test_cases
""")

md("""
## Step 1a: raw CAN frames

A logger records raw frames: a timestamp, an identifier and 8 data bytes. The DBC file
describes how to turn the bytes into physical values.
""")
code("""
from machine.can_io import load_dbc, read_log
db = load_dbc()
case = Path("data/cases") / test_cases["overload"]
frames = read_log(case / "raw.blf")
print(f"{len(frames):,} frames in {case.name}/raw.blf\\n")
for m in frames[:6]:
    msg = db.get_message_by_frame_id(m.arbitration_id)
    print(f"t={m.timestamp:7.4f}s  id=0x{m.arbitration_id:03X} {msg.name:12s} data={m.data.hex(' ')}")
print("\\nDecoded DriveStatus frame:", db.decode_message(frames[1].arbitration_id, frames[1].data))
""")

md("""
## Step 1b: decoded signals

`signals.mf4` holds the decoded signals. We load them into a pandas DataFrame with one row
every 10 ms, and compare a healthy drive with the overload case.
""")
code("""
from diag.features import load_case
healthy = load_case(Path("data/cases") / test_cases["nominal"])
overload = load_case(case)

fig, ax = plt.subplots(4, 1, figsize=(11, 9), sharex=True)
for df, name, c in [(healthy, "nominal", "tab:blue"), (overload, "overload", "tab:red")]:
    ax[0].plot(df.index, df.Speed_rpm, c, lw=0.7, label=name)
    ax[1].plot(df.index, df.PhaseCurrent_A, c, lw=0.5)
    ax[2].plot(df.index, df.MotorTemp_degC, c)
    ax[3].plot(df.index, df.TorqueLimit_Nm, c)
ax[0].plot(healthy.index, healthy.SpeedReq_rpm, "k--", lw=0.6, label="speed request")
for a, y in zip(ax, ["Speed [rpm]", "Phase current [A]", "Motor temp [°C]", "Torque limit [Nm]"]):
    a.set_ylabel(y)
ax[0].legend(loc="upper right"); ax[-1].set_xlabel("time [s]")
fig.suptitle("Nominal vs. overload measurement"); fig.tight_layout()
""")

md("""
## Step 1c: window features

The measurement is cut into 10 s windows, and every window is described by 13 features.
""")
code("""
from diag.features import FEATURES, window_features
pd.DataFrame({"meaning": FEATURES})
""")
code("""
feats = {f: window_features(load_case(Path("data/cases") / cid)) for f, cid in test_cases.items()}
feats["overload"].head(8).round(2)
""")
code("""
show = ["torque_ripple_Nm", "power_ratio", "motor_temp_degC", "derate_fraction", "temp_frozen", "dtc_active"]
fig, ax = plt.subplots(len(show), 1, figsize=(11, 11), sharex=True)
for fault, f in feats.items():
    for a, col in zip(ax, show):
        a.plot(f.t_start_s, f[col], lw=1.2, label=fault)
for a, col in zip(ax, show):
    a.set_ylabel(col, fontsize=8)
ax[0].legend(ncol=4, fontsize=8, loc="upper left"); ax[-1].set_xlabel("window start [s]")
fig.suptitle("Each fault shows up in a different feature"); fig.tight_layout()
""")

md("""
## Step 2a: window vectors and anomaly score

Each window becomes a vector `(feature - healthy median) / healthy spread`.
The **length** of the vector is the anomaly score; above the threshold the window is abnormal.
""")
code("""
from diag.vectorstore import load_all, anomaly_score
can_store, threshold, knowledge_store = load_all()
emb = can_store.embeddings
fig, ax = plt.subplots(figsize=(11, 4))
for fault, f in feats.items():
    ax.plot(f.t_start_s, [anomaly_score(emb.vector(r)) for _, r in f.iterrows()], label=fault)
ax.axhline(threshold, color="k", ls="--", label=f"threshold {threshold:.1f}")
ax.set_yscale("log"); ax.set_xlabel("window start [s]"); ax.set_ylabel("anomaly score (log)")
ax.legend(ncol=4, fontsize=8); ax.set_title("Anomaly score per window (held-out measurements)")
""")

md("""
## Step 2b: the vector space

The fault library holds 1,652 window vectors. Projected onto two dimensions (PCA), windows of the
same fault form clusters: the direction of a vector tells the type of fault.
""")
code("""
docs = list(can_store.store.values())
X = np.array([d["vector"] for d in docs])
labels = np.array([d["metadata"]["fault"] for d in docs])
Xs = np.sign(X) * np.log1p(np.abs(X))                 # compress large values for display
Xc = Xs - Xs.mean(0)
_, _, Vt = np.linalg.svd(Xc, full_matrices=False)
P = Xc @ Vt[:2].T
fig, ax = plt.subplots(figsize=(9, 7))
for lab in sorted(set(labels)):
    m = labels == lab
    ax.scatter(P[m, 0], P[m, 1], s=8, alpha=0.6, label=f"{lab} ({m.sum()})")
ax.set_xlabel("PC 1"); ax.set_ylabel("PC 2"); ax.legend(fontsize=8)
ax.set_title("Fault library: window vectors projected to 2D")
""")

md("""
## Step 2c: documentation chunks

The documentation in `knowledge/` is split into chunks and embedded with a text model.
""")
code("""
kdocs = list(knowledge_store.store.values())
print(len(kdocs), "chunks, vector size", len(kdocs[0]["vector"]))
pd.Series([d["metadata"]["source"] for d in kdocs]).value_counts().plot.barh(figsize=(8, 4), title="Chunks per document");
""")

md("""
## Step 3a: retrieval for one held-out measurement

Abnormal windows look up their nearest fault windows in the library and vote. The strongest
deviations become a text query for the documentation.
""")
code("""
from diag.rag import analyse, build_prompt_inputs, symptom_query
target = "derate_threshold_low"
result = analyse(Path("data/cases") / test_cases[target], can_store, threshold)
votes = pd.Series({f"{f} ({c})": n for (f, c), n in result["votes"].items()}).sort_values()
votes.plot.barh(figsize=(8, 2.5), title=f"Neighbour votes for the held-out '{target}' case")
plt.show()
q = symptom_query(result)
print(q, "\\n")
for d in knowledge_store.similarity_search(q, k=4):
    print(f"[{d.metadata['source']}] {d.page_content[:140]!r}")
""")

md("""
## Step 3b: prompt and LLM diagnosis

All evidence goes into a LangChain prompt template. If Ollama is running, the local LLM writes
the diagnosis; otherwise the prompt is shown.
""")
code("""
from diag.rag import PROMPT, get_llm
inputs = build_prompt_inputs(result, knowledge_store)
llm = get_llm()
if llm is None:
    print("Ollama not running - prompt only:\\n")
    print(PROMPT.format(**inputs)[:3000])
else:
    print((PROMPT | llm).invoke(inputs).content)
""")

md("## Evaluation on all held-out measurements")
code("""
from diag.rag import evaluate
ev = evaluate(test_seed=4)
print(f"accuracy {ev.correct.mean():.0%}")
ev
""")

nb = nbf.v4.new_notebook(cells=cells, metadata={
    "kernelspec": {"name": "python3", "display_name": "Python 3 (.venv)", "language": "python"}})
out = Path(__file__).with_name("walkthrough.ipynb")
nbf.write(nb, out)
print("wrote", out)
