from types import SimpleNamespace
from unittest.mock import Mock

import pytest

pytest.importorskip("AppKit")
pytest.importorskip("WebKit")

from desktop import native_window


@pytest.mark.parametrize(
    ("reduce_transparency", "reduce_motion", "interactive_supported", "material", "interactive"),
    [
        (True, False, True, "solid", False),
        (False, True, True, "liquid-glass", False),
        (False, False, True, "liquid-glass", True),
        (False, False, False, "liquid-glass", False),
    ],
)
def test_native_workstation_honors_accessibility_preferences(
    monkeypatch, reduce_transparency, reduce_motion, interactive_supported, material, interactive
):
    workspace = SimpleNamespace(
        accessibilityDisplayShouldReduceTransparency=lambda: reduce_transparency,
        accessibilityDisplayShouldReduceMotion=lambda: reduce_motion,
    )
    monkeypatch.setattr(native_window, "NSWorkspace", SimpleNamespace(sharedWorkspace=lambda: workspace))
    delegate = native_window.NativeAppDelegate.alloc().init()
    glass = SimpleNamespace(instancesRespondToSelector_=lambda _: interactive_supported)
    container = object()
    lookup = Mock(side_effect={"NSGlassEffectView": glass, "NSGlassEffectContainerView": container}.__getitem__)
    monkeypatch.setattr(native_window.objc, "lookUpClass", lookup)

    appearance = delegate._workstation_appearance()

    assert appearance[:2] == (material, interactive)
    if reduce_transparency:
        assert appearance[2:] == (None, None)
        lookup.assert_not_called()
    else:
        assert appearance[2:] == (glass, container)


def test_native_workstation_falls_back_when_glass_class_is_unavailable(monkeypatch):
    workspace = SimpleNamespace(accessibilityDisplayShouldReduceTransparency=lambda: False)
    monkeypatch.setattr(native_window, "NSWorkspace", SimpleNamespace(sharedWorkspace=lambda: workspace))
    delegate = native_window.NativeAppDelegate.alloc().init()
    monkeypatch.setattr(native_window.objc, "lookUpClass", Mock(side_effect=native_window.objc.nosuchclass_error))

    assert delegate._workstation_appearance() == ("solid", False, None, None)
