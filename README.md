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
the written LLM diagnosis. Tested on an Apple M2 with 8 GB RAM.

```bash
python3 -m venv .venv
.venv/bin/pip install -e ".[dev,notebook]"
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

### LLM setup (Ollama)

Install Ollama, start it as a background service and pull the default model (about 2 GB). On
macOS with Homebrew:

```bash
brew install ollama
brew services start ollama
ollama pull llama3.2:3b
```

On Linux or Windows, use the installer from [ollama.com](https://ollama.com). A different model can
be selected with the `CAN_DIAG_MODEL` environment variable, for example `qwen2.5:7b` on a machine
with 16 GB RAM or more. Without a running Ollama server, `diagnose` prints the evidence, the
similarity vote and the complete prompt instead of the LLM answer.

### Visual walkthrough

[`notebooks/walkthrough.ipynb`](notebooks/walkthrough.ipynb) runs the whole pipeline step by step
with plots: raw frames, decoded signals, window features, anomaly scores, the vector space, the
retrieval vote and the LLM answer. Open it in VS Code or Jupyter, select the `.venv` kernel and run
all cells. The notebook is generated from
[`notebooks/make_walkthrough.py`](notebooks/make_walkthrough.py).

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

![Nominal vs. overload measurement](docs/images/signals_nominal_vs_overload.png)

## Method

**Feature extraction.** Each 10 s window is described by features such as speed tracking error,
torque ripple, peak phase current, motor temperature and its slope, temperature rise per ampere,
a stuck-signal flag, the ratio of mechanical to electrical power, derating share, torque limit,
active fault code and fault state.

**Window vectors.** A window vector is `(feature - healthy median) / healthy spread`. The vector
length is the anomaly score; its direction characterises the type of deviation. Windows of the
library measurements (seeds 0 to 3) are stored with their fault label. Windows that are not
abnormal, for example before a fault starts, are stored as nominal. Each stored window also
carries the confirmed finding of its measurement, as a fault database would.

![Anomaly score per window](docs/images/anomaly_score.png)

**Documentation embeddings.** The machine manual, parameter table, fault code catalogue, fault
tree and investigation playbooks in [`knowledge/`](knowledge/) are split into 46 chunks and
embedded with `BAAI/bge-small-en-v1.5`. Both stores use LangChain's `InMemoryVectorStore` and are
saved to `data/vectorstore/`.

![Fault library projected to two dimensions](docs/images/vector_space.png)

**Retrieval and generation.** For a new measurement, windows above the anomaly threshold query the
fault store (cosine similarity, five neighbours each) and the neighbours vote for a fault. The
strongest deviations form a text query against the documentation store. A `ChatPromptTemplate`
combines the vote result with the confirmed finding of the closest past case, the measurement
summary, the most abnormal windows and the retrieved documentation. `ChatOllama` then generates a
report with class, root cause, evidence and recommendation. The model runs with temperature 0, an
8,192-token context window and a 500-token answer limit, which prevents small models from looping.

## Results

Evaluation on held-out measurements (seed 4), which are not part of the vector store:

| Fault | Abnormal windows | Similarity vote | LLM class | LLM root cause | LLM time |
|---|---|---|---|---|---|
| nominal | 0 / 59 | nominal | none | none | 33 s |
| kp_too_high | 58 / 59 | kp_too_high | calibration | `Kp_speed` | 32 s |
| derate_threshold_low | 43 / 59 | derate_threshold_low | calibration | `T_derate_start_degC` | 32 s |
| scaling_bug | 39 / 59 | scaling_bug | software | `Speed_rpm` scaling | 42 s |
| frozen_signal | 11 / 59 | frozen_signal | software | `MotorTemp_degC` transmission | 48 s |
| temp_sensor_drift | 38 / 59 | temp_sensor_drift | hardware | temperature sensor | 48 s |
| overload | 47 / 59 | overload | application | mechanical overload | 67 s |

The similarity vote identifies 7 of 7 faults, and `llama3.2:3b` names the correct class and root
cause in 7 of 7 cases (Apple M2, 8 GB RAM). The full LLM answers are in
[`reports/llm_diagnoses.md`](reports/llm_diagnoses.md); the expected diagnoses are listed in
[`benchmark/answer_key.md`](benchmark/answer_key.md).

## Repository structure

```
machine/      simulated e-drive, DBC, fault injection, BLF and MF4 export
diag/         diagnosis pipeline: features, vector stores, RAG, command line interface
knowledge/    technical documentation used for retrieval
notebooks/    visual walkthrough of the pipeline
reports/      generated LLM diagnoses
benchmark/    answer key for scoring
docs/images/  figures used in this README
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
- The LLM output is checked by hand against the answer key; automatic scoring is not built yet.
- With a 3B model the written evidence is sometimes generic; a larger model gives more specific
  reasoning.
- Possible extensions: a persistent vector store such as Chroma or FAISS, more fault types, and
  automated scoring of the generated reports.

## License

Released under the [MIT License](LICENSE).
