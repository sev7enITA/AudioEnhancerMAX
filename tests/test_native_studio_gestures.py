from unittest.mock import Mock

import pytest

pytest.importorskip("AppKit")
pytest.importorskip("WebKit")

from AppKit import NSEventTypeMagnify, NSMakePoint, NSMakeRect
from Foundation import NSURL

from desktop import native_window


@pytest.fixture
def studio():
    delegate = native_window.NativeAppDelegate.alloc().init()
    delegate.frontend_url = "http://127.0.0.1:8000/"
    delegate.window = object()
    view = delegate.web_view = Mock()
    view.URL.return_value = NSURL.URLWithString_(delegate.frontend_url)
    view.bounds.return_value = NSMakeRect(0, 0, 800, 600)
    view.convertPoint_fromView_.return_value = NSMakePoint(120, 450)
    event = Mock()
    event.window.return_value = delegate.window
    event.type.return_value = native_window.NSEventTypeSmartMagnify
    return delegate, view, event


@pytest.mark.parametrize(("flipped", "y"), [(True, 450.0), (False, 150.0)])
def test_smart_zoom_uses_webview_coordinates(studio, flipped, y):
    delegate, view, event = studio
    view.isFlipped.return_value = flipped
    assert delegate._forward_studio_gesture(event) is event
    view.evaluateJavaScript_completionHandler_.assert_called_once_with(
        f'window.aemStudioTimeline?.nativeGesture(...["smart", 120.0, {y}, 0])', None
    )
    event.magnification.assert_not_called()


def test_pinch_forwards_incremental_magnification(studio):
    delegate, view, event = studio
    view.isFlipped.return_value = True
    event.type.return_value = NSEventTypeMagnify
    event.magnification.return_value = -0.07
    assert delegate._forward_studio_gesture(event) is event
    view.evaluateJavaScript_completionHandler_.assert_called_once_with(
        'window.aemStudioTimeline?.nativeGesture(...["magnify", 120.0, 450.0, -0.07])', None
    )


@pytest.mark.parametrize("target", ["different-window", "different-page", "outside-view", "zero-delta"])
def test_gesture_keeps_native_event_and_skips_unrelated_targets(studio, target):
    delegate, view, event = studio
    view.isFlipped.return_value = True
    if target == "different-window":
        event.window.return_value = object()
    elif target == "different-page":
        view.URL.return_value = NSURL.URLWithString_("http://127.0.0.1:8000/other")
    elif target == "outside-view":
        view.convertPoint_fromView_.return_value = NSMakePoint(-12, 450)
    else:
        event.type.return_value = NSEventTypeMagnify
        event.magnification.return_value = 0
    assert delegate._forward_studio_gesture(event) is event
    view.evaluateJavaScript_completionHandler_.assert_not_called()


def test_force_click_is_forwarded_once_per_deep_press(studio):
    delegate, view, event = studio
    view.isFlipped.return_value = True
    event.type.return_value = native_window.NSEventTypePressure
    for stage in (1, 2, 2, 1, 2, 0):
        event.stage.return_value = stage
        assert delegate._forward_studio_gesture(event) is event
    forwarded = view.evaluateJavaScript_completionHandler_.call_args_list
    assert len(forwarded) == 2
    assert all(call.args == ('window.aemStudioTimeline?.nativeGesture(...["inspect", 120.0, 450.0, 0])', None)
               for call in forwarded)
