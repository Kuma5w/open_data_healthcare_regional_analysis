"""サイト（site/index.html）の作りの約束ごと。ブラウザを使わずに、文字列で確かめられるものだけ。"""

import re
from pathlib import Path

HTML = (Path(__file__).resolve().parents[1] / "site" / "index.html").read_text(encoding="utf-8")


def test_figure_tabs_and_save_buttons_use_different_markers():
    """図のタブ（data-ftab）と図の保存ボタン（data-fig と data-fmt）の目印は別。

    同じ目印だと、タブを押したときに保存の処理も動き、「.undefined」のファイルが落ちてくる（PR #16 で起きた）。
    """
    assert 'role="tab"' in HTML
    for tab in re.findall(r'<button[^>]*role="tab"[^>]*>', HTML):
        assert "data-fig=" not in tab and "data-ftab=" in tab
    # 保存の処理をつなぐのは、形式（data-fmt）のあるボタンだけ
    binds = re.findall(r'querySelectorAll\("([^"]*)"\)\.forEach\(\(b\) => b\.addEventListener\("click", \(\) => exportFigure', HTML)
    assert binds and all("[data-fmt]" in sel for sel in binds)
