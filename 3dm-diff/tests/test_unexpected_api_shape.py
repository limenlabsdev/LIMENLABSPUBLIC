"""An rhino3dm API shape the compatibility shim does not handle must not look like "differences found".

Exit code 1 means "differences found" (and git's textconv shows the output), so an
unexpected exception from the shim is reported on one stderr line naming the rhino3dm
version, with exit 2 and no traceback, as 3dm-layers/-tags/-duplicates already do.
"""
import pytest
import rhino3dm

from diff3dm import _rh

LINE = __import__("pathlib").Path(__file__).resolve().parent / "data" / "line_v9.3dm"


def _boom(*args, **kwargs):
    raise AttributeError("injected: unknown API shape")


@pytest.mark.parametrize("args", [("--textconv", LINE), (LINE, LINE), (LINE, LINE, "--format", "json")])
def test_unexpected_shim_error_exits_2_with_one_line(monkeypatch, run, args):
    monkeypatch.setattr(_rh, "object_id", _boom)
    code, out, err = run(*args)
    assert code == 2
    assert out == ""
    assert "Traceback" not in err and err.count("\n") == 1
    assert f"rhino3dm {getattr(rhino3dm, '__version__', 'unknown')}" in err
    assert "AttributeError: injected: unknown API shape" in err
