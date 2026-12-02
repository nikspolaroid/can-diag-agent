# can-diag-agent

Root-cause diagnosis of CAN measurements with feature vectors, retrieval-augmented generation (RAG)
and a local LLM.

The project analyses CAN logs of an electric drive, embeds the measurement into vectors, retrieves
similar labelled fault cases and matching technical documentation, and lets an LLM write a
diagnosis. Each root cause is classified as **calibration**, **software**, **hardware** or
**application**. Everything runs locally with open-source components.

## Pipeline

```mermaid
flowchart LR
    A[CAN log<br/>BLF / MF4] --> B[Step 1<br/>Feature extraction<br/>cantools, pandas]
    B --> C[Step 2<br/>Window vectors]
    K[Documentation<br/>knowledge/] --> E[Text embeddings<br/>FastEmbed]
    C --> D[(Vector stores<br/>LangChain)]
    E --> D
    D --> F[Step 3<br/>Retrieval + prompt]
    F --> G[Local LLM<br/>Ollama]
    G --> H[Diagnosis report]
```

| Step | Module | What it does |
|---|---|---|
| 1. Analyse | [`diag/features.py`](diag/features.py) | Reads the decoded signals, cuts them into 10 s windows and computes 13 engineering features per window |
| 2. Embed | [`diag/vectorstore.py`](diag/vectorstore.py) | Converts each window into a normalised feature vector and stores labelled windows; embeds the documentation with a text model |
| 3. Diagnose | [`diag/rag.py`](diag/rag.py) | Detects abnormal windows, retrieves similar fault windows and relevant documentation, and generates the diagnosis with LangChain |

## Getting started

Requirements: Python 3.11 or newer. [Ollama](https://ollama.com) is optional and only needed for
the written LLM diagnosis.

```bash
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
```

Generate the measurements, build the vector stores and run the evaluation:

```bash
.venv/bin/python -m machine.generate --out data --variants 5
.venv/bin/python -m diag build
.venv/bin/python -m diag evaluate
```

Diagnose a single measurement:

```bash
.venv/bin/python -m diag diagnose data/cases/case_104fa1e3
```

To enable the LLM step, start Ollama and pull a model. A different model can be selected with the
`CAN_DIAG_MODEL` environment variable (default `llama3.2:3b`).

```bash
ollama pull llama3.2:3b
```

Without a running Ollama server, `diagnose` prints the evidence, the similarity vote and the
complete prompt instead of the LLM answer.

## Dataset

The data comes from a simulated electric drive in [`machine/`](machine/): a PI speed controller
closed over CAN, motor and inverter thermal models, temperature derating and overtemperature
fault codes. The CAN layout is defined in [`machine/edrive.dbc`](machine/edrive.dbc).

Each measurement is 10 minutes long and is written as a logger would record it:

```
data/cases/<case_id>/raw.blf       raw CAN frames
data/cases/<case_id>/signals.mf4   decoded physical signals
data/ground_truth/<case_id>.json   injected fault (used for labelling and scoring only)
```

Case folders have opaque names, so the folder name does not reveal the fault. Six faults can be
injected:

| Fault | Class | Effect on the measurement |
|---|---|---|
| `kp_too_high` | calibration | Controller gain too high; speed and torque oscillate at about 15 Hz |
| `derate_threshold_low` | calibration | Derating starts at 75 °C instead of 130 °C |
| `scaling_bug` | software | Speed is sent with a factor of 1.25; the power balance no longer closes |
| `frozen_signal` | software | Motor temperature stops updating on CAN after 200 s |
| `temp_sensor_drift` | hardware | Temperature sensor drifts upwards; false derating and fault code 0x1001 |
| `overload` | application | Additional 130 Nm load; real overheating and derating |

## Method

**Feature extraction.** Each 10 s window is described by features such as speed tracking error,
torque ripple, peak phase current, motor temperature and its slope, temperature rise per ampere,
a stuck-signal flag, the ratio of mechanical to electrical power, derating share, torque limit,
active fault code and fault state.

**Window vectors.** A window vector is `(feature - healthy median) / healthy spread`. The vector
length is the anomaly score; its direction characterises the type of deviation. Windows of the
library measurements (seeds 0 to 3) are stored with their fault label. Windows that are not
abnormal, for example before a fault starts, are stored as nominal.

**Documentation embeddings.** The machine manual, parameter table, fault code catalogue, fault
tree and investigation playbooks in [`knowledge/`](knowledge/) are split into 46 chunks and
embedded with `BAAI/bge-small-en-v1.5`. Both stores use LangChain's `InMemoryVectorStore` and are
saved to `data/vectorstore/`.

**Retrieval and generation.** For a new measurement, windows above the anomaly threshold query the
fault store (cosine similarity, five neighbours each) and the neighbours vote for a fault. The
strongest deviations form a text query against the documentation store. A `ChatPromptTemplate`
combines the measurement summary, the most abnormal windows, the vote and the retrieved
documentation, and `ChatOllama` generates a report with class, root cause, evidence and
recommendation.

## Results

Evaluation on held-out measurements (seed 4), which are not part of the vector store:

| Fault | Abnormal windows | Predicted | Correct |
|---|---|---|---|
| nominal | 0 / 59 | nominal | yes |
| kp_too_high | 58 / 59 | kp_too_high | yes |
| derate_threshold_low | 43 / 59 | derate_threshold_low | yes |
| scaling_bug | 39 / 59 | scaling_bug | yes |
| frozen_signal | 11 / 59 | frozen_signal | yes |
| temp_sensor_drift | 38 / 59 | temp_sensor_drift | yes |
| overload | 47 / 59 | overload | yes |

The similarity vote identifies 7 of 7 faults. The expected diagnoses used for scoring are listed
in [`benchmark/answer_key.md`](benchmark/answer_key.md).

## Repository structure

```
machine/      simulated e-drive, DBC, fault injection, BLF and MF4 export
diag/         diagnosis pipeline: features, vector stores, RAG, command line interface
knowledge/    technical documentation used for retrieval
benchmark/    answer key for scoring
data/         generated measurements and ground truth (measurements are not versioned)
tests/        pytest suite for the simulator, the knowledge base and the pipeline
```

## Testing

```bash
.venv/bin/pytest -q
```

## Limitations and next steps

- The data is simulated; real measurements would need more signals and feature tuning.
- The fault library contains one example per fault type and seed; unknown fault types are
  matched to the closest known one.
- The LLM output is not yet scored automatically against the answer key.
- Possible extensions: a persistent vector store such as Chroma or FAISS, more fault types, and
  automated scoring of the generated reports.

## License

Released under the [MIT License](LICENSE).
