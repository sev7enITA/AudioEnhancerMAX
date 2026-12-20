from types import SimpleNamespace
from unittest.mock import Mock

import pytest

pytest.importorskip("AppKit")
pytest.importorskip("WebKit")

from AppKit import NSMenuItem
from Foundation import NSURL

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


@pytest.mark.parametrize("body", [
    {"active": 1, "phase": "edit", "actions": []},
    {"active": True, "phase": "invalid", "actions": []},
    {"active": True, "phase": "edit", "actions": [{"id": "undo", "enabled": 1}]},
    {"active": True, "phase": "edit", "actions": [{"id": "other", "enabled": True}]},
    {"active": True, "phase": "mix", "actions": [{"id": "reset-timeline", "enabled": True}]},
    {"active": True, "phase": "mix", "actions": [{"id": "play", "enabled": True}] * 2},
    {"active": False, "phase": "mix", "actions": [{"id": "play", "enabled": True}]},
])
def test_studio_toolbar_rejects_malformed_or_unauthorized_context(body):
    with pytest.raises(ValueError):
        native_window._studio_toolbar_snapshot({"canResetTimeline": False, **body})


@pytest.fixture
def studio_bridge():
    delegate = native_window.NativeAppDelegate.alloc().init()
    delegate.frontend_url = "http://127.0.0.1:19011/"
    delegate.web_view = Mock()
    delegate.web_view.URL.return_value = NSURL.URLWithString_(delegate.frontend_url)
    delegate._studio_toolbar_controller = Mock()
    delegate._set_studio_toolbar_state = Mock()
    message = Mock()
    message.webView.return_value = delegate.web_view
    message.name.return_value = "studioToolbar"
    message.frameInfo.return_value.isMainFrame.return_value = True
    message.frameInfo.return_value.request.return_value.URL.return_value = delegate.web_view.URL()
    message.body.return_value = {
        "active": True, "phase": "mix", "actions": [{"id": "play", "enabled": False}],
        "canResetTimeline": False,
    }
    return delegate, message


def test_studio_toolbar_accepts_local_main_frame_and_preserves_enabled_state(studio_bridge):
    delegate, message = studio_bridge
    delegate.userContentController_didReceiveScriptMessage_(delegate._studio_toolbar_controller, message)
    delegate._set_studio_toolbar_state.assert_called_once_with(("mix", (("play", False),), False))


@pytest.mark.parametrize("untrusted", ["iframe", "view", "origin", "path", "handler"])
def test_studio_toolbar_ignores_messages_outside_workstation(studio_bridge, untrusted):
    delegate, message = studio_bridge
    if untrusted == "iframe":
        message.frameInfo.return_value.isMainFrame.return_value = False
    elif untrusted == "view":
        message.webView.return_value = Mock()
    elif untrusted == "origin":
        message.frameInfo.return_value.request.return_value.URL.return_value = NSURL.URLWithString_(
            "http://127.0.0.1:19012/"
        )
    elif untrusted == "path":
        message.frameInfo.return_value.request.return_value.URL.return_value = NSURL.URLWithString_(
            "http://127.0.0.1:19011/other"
        )
    else:
        message.name.return_value = "anotherHandler"
    delegate.userContentController_didReceiveScriptMessage_(delegate._studio_toolbar_controller, message)
    delegate._set_studio_toolbar_state.assert_not_called()


def test_studio_menu_commands_have_distinct_scope(studio_bridge):
    delegate, _message = studio_bridge
    delegate.window = Mock()
    reset_view = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_("Reset View", "resetStudioView:", "")
    reset_timeline = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(
        "Reset Timeline…", "resetStudioTimeline:", ""
    )
    assert not delegate.validateMenuItem_(reset_view)
    delegate.newStudioProject_(None)
    delegate.resetStudioView_(None)
    delegate.web_view.evaluateJavaScript_completionHandler_.assert_called_once_with(
        'window.aemStudioToolbar?.run("new-project")', None
    )

    delegate._studio_toolbar_state = "edit", (), False
    assert not delegate.validateMenuItem_(reset_timeline)
    delegate._studio_toolbar_state = "edit", (), True
    assert delegate.validateMenuItem_(reset_view)
    assert delegate.validateMenuItem_(reset_timeline)
    delegate.resetStudioView_(None)
    delegate.resetStudioTimeline_(None)
    scripts = [call.args[0] for call in delegate.web_view.evaluateJavaScript_completionHandler_.call_args_list]
    assert scripts[-2:] == [
        'window.aemStudioToolbar?.run("reset-view")', 'window.aemStudioToolbar?.run("reset-timeline")',
    ]
