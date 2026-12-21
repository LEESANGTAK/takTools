"""Backward-compatible shim for DeformerSaver (formerly bSkinSaver)."""

import importlib
from . import deformer_saver

importlib.reload(deformer_saver)
from .deformer_saver import *  # noqa: F401,F403


def __getattr__(name):
    return getattr(deformer_saver, name)
