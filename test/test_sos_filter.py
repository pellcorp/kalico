import math
import sys

import pytest

from klippy.extras.load_cell import sos_filter

# scipy.signal.butter(order, 0.5, "highpass", fs=80, output="sos") and its
# sosfilt_zi
SCIPY_HIGHPASS = {
    1: (
        [0.98074073, -0.98074073, 0.0, 1.0, -0.96148145, 0.0],
        [-0.98074073, 0.0],
    ),
    2: (
        [0.97261390, -1.94522780, 0.97261390, 1.0, -1.94447766, 0.94597794],
        [-0.97261390, 0.97261390],
    ),
}


@pytest.fixture
def no_scipy(monkeypatch):
    # None makes "import scipy" fail, as on a printer that does not have it
    monkeypatch.setitem(sys.modules, "scipy", None)
    monkeypatch.setitem(sys.modules, "scipy.signal", None)


@pytest.mark.parametrize("order", [1, 2])
def test_drift_filter_without_scipy(no_scipy, order):
    design = sos_filter.DigitalFilter(80, ValueError, 0.5, order)
    sos, zi = SCIPY_HIGHPASS[order]
    assert design.get_filter_sections()[0] == pytest.approx(sos, abs=1e-7)
    assert design.get_initial_state()[0] == pytest.approx(zi, abs=1e-7)


@pytest.mark.parametrize(
    "kwargs", [{"lowpass": 30.0}, {"notches": [20.0]}], ids=["buzz", "notch"]
)
def test_other_filters_still_need_scipy(no_scipy, kwargs):
    with pytest.raises(ValueError, match="SciPy"):
        sos_filter.DigitalFilter(80, ValueError, 0.5, **kwargs)


# A slow climb, as the load cells of a K1C give over a long Z move, is
# removed. A touch is not.
def test_drift_is_removed_and_touch_is_kept(no_scipy):
    design = sos_filter.DigitalFilter(80, ValueError, 0.5, 2)
    b0, b1, b2, _, a1, a2 = design.get_filter_sections()[0]
    s0, s1 = 0.0, 0.0
    force = [7.0 * i / 80 for i in range(80 * 25)]
    force += [force[-1] + 80.0 * i for i in range(1, 5)]
    out = []
    for x in force:
        y = b0 * x + s0
        s0, s1 = b1 * x - a1 * y + s1, b2 * x - a2 * y
        out.append(y)
    assert max(map(math.fabs, out[: 80 * 25])) < 20.0
    assert out[-1] > 160.0
