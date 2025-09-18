"""ONNX copy of the Rules model, used by the API when the serving endpoint is cold or down.

Input "x": (N, 8) float32 in the order of `INPUTS` (seven signal means and the loaded share
over 60 minutes). Outputs: "score" (N,) and "contributions" (N, 8), each signal's band
exceedance in units of the band width.
"""

from __future__ import annotations

import numpy as np
import onnx
from onnx import TensorProto, helper, numpy_helper

from sfm.ml.approaches import RULE_DUTY, RULE_SIGNALS, RulesModel

INPUTS = RULE_SIGNALS + [RULE_DUTY]


def build(model: RulesModel) -> onnx.ModelProto:
    lo = np.array([model.bands[c][0] for c in INPUTS], dtype=np.float32)
    hi = np.array([model.bands[c][1] for c in INPUTS], dtype=np.float32)
    width = np.maximum(hi - lo, 1e-6).astype(np.float32)
    inits = [numpy_helper.from_array(lo, "lo"), numpy_helper.from_array(hi, "hi"),
             numpy_helper.from_array(width, "width"),
             numpy_helper.from_array(np.array([1], dtype=np.int64), "axis")]
    nodes = [
        helper.make_node("Sub", ["lo", "x"], ["below"]),
        helper.make_node("Sub", ["x", "hi"], ["above"]),
        helper.make_node("Max", ["below", "above"], ["outside"]),
        helper.make_node("Relu", ["outside"], ["exceed"]),
        helper.make_node("Div", ["exceed", "width"], ["contributions"]),
        helper.make_node("ReduceMax", ["contributions", "axis"], ["score"], keepdims=0),
    ]
    graph = helper.make_graph(
        nodes, "rules_model",
        [helper.make_tensor_value_info("x", TensorProto.FLOAT, ["N", len(INPUTS)])],
        [helper.make_tensor_value_info("score", TensorProto.FLOAT, ["N"]),
         helper.make_tensor_value_info("contributions", TensorProto.FLOAT, ["N", len(INPUTS)])],
        initializer=inits)
    m = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 18)],
                          producer_name="shopfloor-mlops")
    m.ir_version = 9
    m.metadata_props.append(onnx.StringStringEntryProto(key="inputs", value=",".join(INPUTS)))
    onnx.checker.check_model(m)
    return m
