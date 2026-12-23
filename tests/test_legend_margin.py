"""범례는 어느 모서리에 놓여도 hwpx에서 잘리는 위아래 가장자리에 걸리지 않아야 한다."""
import matplotlib.pyplot as plt
import numpy as np
import pytest
from matplotlib.patches import Patch

from eia import layout
from eia.maps import base


@pytest.mark.parametrize("key", ["eco", "slope"])
@pytest.mark.parametrize("loc", ["lower right", "upper left", "lower left", "upper right"])
def test_legend_and_north_arrow_inside_crop(monkeypatch, key, loc):
    monkeypatch.setattr(base, "basemap", lambda x0, y0, x1, y1, *a, **k: (np.ones((2, 2, 3)), (x0, x1, y0, y1), 0))
    cv = base.MapCanvas((14150000, 4500000), 3000, layout.aspect(key))
    leg = cv.decorate(legend=[Patch(label=f"{i}등급") for i in range(7)], legend_kw={"loc": loc})
    h = cv.fig.bbox.height
    north = next(t for t in cv.ax.texts if t.get_text() == "N")
    for a in (leg, north):
        b = a.get_window_extent(cv._renderer())
        assert b.y0 > h * 0.02 and b.y1 < h * 0.98
    b = leg.get_window_extent(cv._renderer())
    assert b.y0 > h * 0.035 and b.y1 < h * 0.965
    plt.close(cv.fig)
