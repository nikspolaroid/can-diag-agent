"""The 3-step pipeline: features, vectors, retrieval."""
import numpy as np
import pandas as pd
import pytest

from diag.features import FEATURES, load_case, window_features
from diag.vectorstore import STORE, CanFeatureEmbeddings, anomaly_score, knowledge_chunks
from machine.generate import generate_case


@pytest.fixture(scope="module")
def feats(tmp_path_factory):
    out = tmp_path_factory.mktemp("cases")
    return {f: window_features(load_case(generate_case(f, seed=0, cases_dir=out, duration=120)))
            for f in ["nominal", "scaling_bug", "kp_too_high"]}


def test_one_row_per_window_with_all_features(feats):
    f = feats["nominal"]
    assert len(f) == 11 and set(FEATURES) <= set(f.columns)


def test_features_show_the_fault(feats):
    assert feats["nominal"].power_ratio.median() == pytest.approx(0.97, abs=0.03)
    assert feats["scaling_bug"].power_ratio.median() == pytest.approx(1.22, abs=0.04)
    assert feats["kp_too_high"].torque_ripple_Nm.median() > 20 * feats["nominal"].torque_ripple_Nm.median()


def test_embedding_is_zero_for_a_healthy_median_window(feats):
    f = feats["nominal"]
    emb = CanFeatureEmbeddings.fit(f, pd.concat(feats.values()))
    assert anomaly_score(emb.vector(f[list(FEATURES)].median())) == pytest.approx(0, abs=1e-9)
    # the scaling bug points mostly along the power_ratio axis
    v = np.array(emb.vector(feats["scaling_bug"].iloc[5]))
    assert list(FEATURES)[int(np.argmax(np.abs(v)))] == "power_ratio"


def test_knowledge_chunks():
    docs = knowledge_chunks()
    assert len(docs) > 20 and all(d.page_content.strip() for d in docs)


@pytest.mark.skipif(not (STORE / "can_windows.json").exists(), reason="run `python -m diag build` first")
def test_vote_recognises_unseen_measurements():
    from diag.rag import evaluate
    assert evaluate(test_seed=4).correct.all()
