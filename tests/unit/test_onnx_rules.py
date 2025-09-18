"""The ONNX copy of the Rules model gives the same scores as the Python model."""

import numpy as np
import onnxruntime as ort
import pandas as pd
import pytest

from sfm.ml.approaches import RulesModel
from sfm.ml.onnx_rules import INPUTS, build


@pytest.fixture
def model_and_data():
    rng = np.random.default_rng(3)
    df = pd.DataFrame(rng.normal(size=(2000, len(INPUTS))), columns=INPUTS)
    df["loaded_share_60"] = rng.uniform(0, 1, 2000)
    m = RulesModel().fit(df.iloc[:1500])
    return m, df.iloc[1500:]


def test_onnx_scores_equal_python_scores(model_and_data):
    m, test = model_and_data
    sess = ort.InferenceSession(build(m).SerializeToString())
    score, contrib = sess.run(None, {"x": test[INPUTS].to_numpy(dtype=np.float32)})
    assert score == pytest.approx(m.score(test), rel=1e-5, abs=1e-5)
    assert contrib == pytest.approx(m.contributions(test).to_numpy(), rel=1e-5, abs=1e-5)


def test_inside_all_bands_scores_zero(model_and_data):
    m, _ = model_and_data
    mid = np.array([[(m.bands[c][0] + m.bands[c][1]) / 2 for c in INPUTS]], dtype=np.float32)
    sess = ort.InferenceSession(build(m).SerializeToString())
    assert sess.run(["score"], {"x": mid})[0][0] == 0.0
