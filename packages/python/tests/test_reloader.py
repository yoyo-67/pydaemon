"""Reloader unit tests — mtime-based reload path, no watcher involved."""
from __future__ import annotations

import importlib
import os
import sys
import time
import types
from unittest.mock import MagicMock

import pytest

from pydaemon.reloader import Reloader, once, _once_fired


@pytest.fixture
def tmp_module(tmp_path, monkeypatch):
    """Factory: creates throwaway .py modules in tmpdir. Cleans sys.modules after test."""
    monkeypatch.syspath_prepend(str(tmp_path))
    created: list[str] = []

    def make(name: str, body: str) -> str:
        path = tmp_path / f"{name}.py"
        path.write_text(body)
        created.append(name)
        return str(path)

    yield make

    for name in created:
        sys.modules.pop(name, None)


def _bump(path: str) -> None:
    """Force mtime forward — handles fast tests on coarse-mtime FS."""
    st = os.stat(path)
    os.utime(path, (st.st_atime, st.st_mtime + 2))


@pytest.fixture
def reloader(tmp_module):
    r = Reloader()
    r.freeze_bootstrap()
    return r


def _snap(r: Reloader) -> None:
    """Record mtimes of newly-imported modules (simulates post-execute snapshot)."""
    r.snapshot_new_modules()


def test_edit_function_body_reflected(tmp_module, reloader):
    path = tmp_module("rl_fn", "def greet(): return 'a'\n")
    mod = importlib.import_module("rl_fn")
    assert mod.greet() == "a"
    _snap(reloader)

    path_obj = open(path, "w")
    path_obj.write("def greet(): return 'b'\n")
    path_obj.close()
    _bump(path)

    dropped, errors = reloader.drain_and_apply()
    assert errors == []
    assert "rl_fn" in dropped
    assert sys.modules["rl_fn"].greet() == "b"


def test_function_identity_preserved(tmp_module, reloader):
    path = tmp_module("rl_ident", "def f(): return 1\n")
    importlib.import_module("rl_ident")
    from rl_ident import f as f_before
    _snap(reloader)

    with open(path, "w") as fh:
        fh.write("def f(): return 2\n")
    _bump(path)

    reloader.drain_and_apply()
    # Reference bound before reload now returns new value — __code__ swapped
    assert f_before() == 2


def test_instance_class_swap(tmp_module, reloader):
    path = tmp_module("rl_cls", "class Thing:\n    def m(self): return 'old'\n")
    mod = importlib.import_module("rl_cls")
    inst = mod.Thing()
    assert inst.m() == "old"
    _snap(reloader)

    with open(path, "w") as fh:
        fh.write("class Thing:\n    def m(self): return 'new'\n")
    _bump(path)

    reloader.drain_and_apply()
    # Pre-existing instance sees new method
    assert inst.m() == "new"
    # isinstance still works against the new class
    assert isinstance(inst, sys.modules["rl_cls"].Thing)


def test_frozen_modules_never_reload(tmp_module):
    path = tmp_module("rl_frozen", "VALUE = 1\n")
    importlib.import_module("rl_frozen")

    r = Reloader()
    r.freeze_bootstrap()  # snapshot INCLUDES rl_frozen — now frozen
    r.snapshot_new_modules()
    assert "rl_frozen" in r.frozen

    with open(path, "w") as fh:
        fh.write("VALUE = 2\n")
    _bump(path)

    dropped, errors = r.drain_and_apply()
    assert dropped == []
    assert sys.modules["rl_frozen"].VALUE == 1


def test_hook_invoked_before_drop(tmp_module, reloader):
    path = tmp_module("rl_hook", "X = 1\n")
    importlib.import_module("rl_hook")
    _snap(reloader)

    seen: list[types.ModuleType] = []
    reloader.on_before_drop(lambda m: seen.append(m))

    with open(path, "w") as fh:
        fh.write("X = 2\n")
    _bump(path)

    reloader.drain_and_apply()
    assert len(seen) == 1
    assert seen[0].__name__ == "rl_hook"


def test_hook_exception_isolated(tmp_module, reloader):
    path = tmp_module("rl_hook_err", "X = 1\n")
    importlib.import_module("rl_hook_err")
    _snap(reloader)

    calls: list[str] = []

    def bad_hook(m):
        calls.append("bad")
        raise RuntimeError("boom")

    def good_hook(m):
        calls.append("good")

    reloader.on_before_drop(bad_hook)
    reloader.on_before_drop(good_hook)

    with open(path, "w") as fh:
        fh.write("X = 2\n")
    _bump(path)

    dropped, errors = reloader.drain_and_apply()
    assert calls == ["bad", "good"]
    assert any(e["phase"] == "hook" for e in errors)
    # Reload proceeded despite hook failure
    assert "rl_hook_err" in dropped
    assert sys.modules["rl_hook_err"].X == 2


def test_syntax_error_keeps_old_code(tmp_module, reloader):
    path = tmp_module("rl_syntax", "def f(): return 1\n")
    importlib.import_module("rl_syntax")
    _snap(reloader)

    with open(path, "w") as fh:
        fh.write("def f(: bad\n")
    _bump(path)

    dropped, errors = reloader.drain_and_apply()
    assert any(e["phase"] == "reload" for e in errors)
    # Old function still callable
    assert sys.modules["rl_syntax"].f() == 1

    # Fix syntax, reload again
    time.sleep(0.01)
    with open(path, "w") as fh:
        fh.write("def f(): return 2\n")
    _bump(path)

    dropped2, errors2 = reloader.drain_and_apply()
    assert errors2 == []
    assert "rl_syntax" in dropped2
    assert sys.modules["rl_syntax"].f() == 2


def test_skip_c_extensions(reloader):
    """sys module (.so under the hood) must not be reloaded."""
    # sys is frozen at bootstrap anyway, but also has no .py file → _source_file None
    dropped, errors = reloader.drain_and_apply()
    assert "sys" not in dropped


def test_new_method_added(tmp_module, reloader):
    path = tmp_module("rl_add", "class C:\n    def a(self): return 1\n")
    mod = importlib.import_module("rl_add")
    inst = mod.C()
    _snap(reloader)

    with open(path, "w") as fh:
        fh.write("class C:\n    def a(self): return 1\n    def b(self): return 2\n")
    _bump(path)

    reloader.drain_and_apply()
    # New method visible on existing instance
    assert inst.b() == 2


def test_enqueue_paths_thread_safe(tmp_module, reloader):
    path = tmp_module("rl_enq", "X = 1\n")
    importlib.import_module("rl_enq")
    _snap(reloader)

    with open(path, "w") as fh:
        fh.write("X = 2\n")
    _bump(path)

    reloader.enqueue_paths({path})
    dropped, errors = reloader.drain_and_apply()
    assert "rl_enq" in dropped


def test_enqueue_unknown_path_ignored(reloader):
    reloader.enqueue_paths({"/nonexistent/foo.py"})
    dropped, errors = reloader.drain_and_apply()
    assert dropped == []
    assert errors == []


def test_no_changes_no_work(reloader):
    dropped, errors = reloader.drain_and_apply()
    assert dropped == []
    assert errors == []


def test_once_fires_first_time_only():
    _once_fired.clear()
    assert once("test_key_a") is True
    assert once("test_key_a") is False
    assert once("test_key_a") is False


def test_once_distinct_keys_independent():
    _once_fired.clear()
    assert once("k1") is True
    assert once("k2") is True
    assert once("k1") is False
    assert once("k2") is False


def test_once_default_key_per_callsite():
    _once_fired.clear()
    # Two distinct source lines → two distinct keys
    a = once()  # line N
    b = once()  # line N+1
    assert a is True
    assert b is True
    # Same line called twice — uses file:line key, which differs by callsite
    # (this call, a third line, gets its own True)
    assert once() is True


def test_once_survives_module_reload(tmp_module, reloader):
    """once() state persists across module reloads — that's the whole point."""
    _once_fired.clear()
    path = tmp_module(
        "rl_once",
        "from pydaemon.reloader import once\n"
        "side_effects = []\n"
        "if once('rl_once:setup'):\n"
        "    side_effects.append('fired')\n",
    )
    importlib.import_module("rl_once")
    assert sys.modules["rl_once"].side_effects == ["fired"]
    _snap(reloader)

    # Edit + reload
    with open(path, "w") as fh:
        fh.write(
            "from pydaemon.reloader import once\n"
            "side_effects = []\n"
            "if once('rl_once:setup'):\n"
            "    side_effects.append('fired')\n"
            "X = 'new'\n"
        )
    _bump(path)
    reloader.drain_and_apply()

    # Side effect did NOT fire again
    assert sys.modules["rl_once"].side_effects == []
    # Other edits still applied
    assert sys.modules["rl_once"].X == "new"


def test_django_hook_noop_without_django():
    """hooks.django.unregister_models is safe to call with no Django installed."""
    from pydaemon.hooks.django import unregister_models
    fake_mod = types.ModuleType("fake")
    fake_mod.something = 42
    unregister_models(fake_mod)  # must not raise


def test_django_hook_removes_model_from_registry(monkeypatch):
    """Simulate Django installed; hook pops model from apps.all_models."""
    from pydaemon.hooks import django as django_hook

    # Build a fake Model class with _meta
    class FakeModel:
        pass

    class FakeInstance(FakeModel):
        pass

    FakeInstance._meta = MagicMock(app_label="app1", model_name="fakemodel", abstract=False)

    # Build fake django.apps and django.db.models
    fake_apps = MagicMock()
    fake_apps.all_models = {"app1": {"fakemodel": FakeInstance}}
    fake_db_models = MagicMock()
    fake_db_models.Model = FakeModel

    fake_django = types.ModuleType("django")
    fake_django_apps = types.ModuleType("django.apps")
    fake_django_apps.apps = fake_apps
    fake_django_db = types.ModuleType("django.db")
    fake_django_db_models = types.ModuleType("django.db.models")
    fake_django_db_models.Model = FakeModel

    monkeypatch.setitem(sys.modules, "django", fake_django)
    monkeypatch.setitem(sys.modules, "django.apps", fake_django_apps)
    monkeypatch.setitem(sys.modules, "django.db", fake_django_db)
    monkeypatch.setitem(sys.modules, "django.db.models", fake_django_db_models)

    # Module that "defines" the model
    user_mod = types.ModuleType("users.models")
    user_mod.FakeInstance = FakeInstance

    django_hook.unregister_models(user_mod)
    assert "fakemodel" not in fake_apps.all_models["app1"]


def test_cascade_reloads_importer(tmp_module, reloader):
    """Editing B should also reload A that does `from B import X`."""
    b_path = tmp_module("rl_dep_b", "VALUE = 100\n")
    a_path = tmp_module("rl_dep_a", "from rl_dep_b import VALUE\n\ndef get(): return VALUE\n")
    importlib.import_module("rl_dep_a")
    assert sys.modules["rl_dep_a"].get() == 100
    _snap(reloader)

    with open(b_path, "w") as fh:
        fh.write("VALUE = 200\n")
    _bump(b_path)

    dropped, errors = reloader.drain_and_apply()
    assert errors == []
    assert "rl_dep_b" in dropped
    assert "rl_dep_a" in dropped  # cascaded
    assert sys.modules["rl_dep_a"].get() == 200  # A sees new B


def test_cascade_topological_order(tmp_module, reloader):
    """C imports B imports A. Edit A. Order must be A → B → C."""
    a_path = tmp_module("rl_c_a", "X = 1\n")
    tmp_module("rl_c_b", "from rl_c_a import X\nY = X + 10\n")
    tmp_module("rl_c_c", "from rl_c_b import Y\nZ = Y + 100\n")
    importlib.import_module("rl_c_c")
    assert sys.modules["rl_c_c"].Z == 111
    _snap(reloader)

    with open(a_path, "w") as fh:
        fh.write("X = 5\n")
    _bump(a_path)

    dropped, errors = reloader.drain_and_apply()
    assert errors == []
    # All three reloaded, in A → B → C order
    assert dropped.index("rl_c_a") < dropped.index("rl_c_b") < dropped.index("rl_c_c")
    assert sys.modules["rl_c_c"].Z == 115  # 5 + 10 + 100


def test_cascade_cycle_no_deadlock(tmp_module, reloader):
    """A imports from B, B imports from A. Edit one. No hang."""
    a_path = tmp_module("rl_cy_a", "from rl_cy_b import VALUE as _  # noqa\nX = 1\n")
    tmp_module("rl_cy_b", "VALUE = 1\nfrom rl_cy_a import X as _  # noqa\n")
    # Cycles in real code usually go through lazy imports; here the test just
    # confirms the graph handles a cycle without hanging.
    try:
        importlib.import_module("rl_cy_a")
    except ImportError:
        # Cycle at import time — expected; we only need imports_from populated.
        pass
    _snap(reloader)

    with open(a_path, "w") as fh:
        fh.write("from rl_cy_b import VALUE as _  # noqa\nX = 2\n")
    _bump(a_path)

    # Should complete, not hang
    dropped, errors = reloader.drain_and_apply()
    # Either succeeds fully or reports errors — key: no infinite loop
    assert isinstance(dropped, list)


def test_module_deleted_file_no_crash(tmp_module, reloader):
    path = tmp_module("rl_del", "X = 1\n")
    importlib.import_module("rl_del")
    os.remove(path)

    dropped, errors = reloader.drain_and_apply()
    # File gone → mtime scan returns None → module skipped, no crash
    assert "rl_del" not in dropped
