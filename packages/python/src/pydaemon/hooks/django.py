"""Django reload hook. Unregisters model classes before the module is dropped.

Without this, reloading a models.py triggers Django's "Model class X was
already registered" warning (or RuntimeError in strict mode) when the new
module re-imports and re-creates the model classes.

Usage:

    from pydaemon.hooks.django import unregister_models

    server.reloader.on_before_drop(unregister_models)

Safe to register even if Django isn't installed — no-ops in that case.
"""
from __future__ import annotations

import types


def unregister_models(mod: types.ModuleType) -> None:
    """Remove any Django Model subclasses defined in `mod` from the app registry."""
    try:
        from django.apps import apps
        from django.db.models import Model
    except ImportError:
        return

    for obj in list(vars(mod).values()):
        if not isinstance(obj, type):
            continue
        try:
            is_model = issubclass(obj, Model) and obj is not Model
        except TypeError:
            continue
        if not is_model:
            continue
        meta = getattr(obj, "_meta", None)
        if meta is None or getattr(meta, "abstract", False):
            continue
        app_models = apps.all_models.get(meta.app_label, {})
        app_models.pop(meta.model_name, None)
