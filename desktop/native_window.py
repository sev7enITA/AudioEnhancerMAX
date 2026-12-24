"""Native AppKit/WebKit window used by the packaged macOS application."""

from __future__ import annotations

import json
import logging
import math
import os
import sys
import threading
import time
from html import escape
from pathlib import Path
from urllib.parse import urlparse

from app.config import ALLOWED_EXTENSIONS, STUDIO_MEDIA_EXTENSIONS
from app.release import RELEASE_LABEL

import objc
from AppKit import (
    NSAlert,
    NSAlertFirstButtonReturn,
    NSApplication,
    NSApplicationActivationPolicyRegular,
    NSAppearance,
    NSAppearanceNameDarkAqua,
    NSBackingStoreBuffered,
    NSButton,
    NSColor,
    NSEvent,
    NSEventMaskMagnify,
    NSEventMaskKeyDown,
    NSEventMaskKeyUp,
    NSEventModifierFlagCommand,
    NSEventModifierFlagControl,
    NSEventModifierFlagOption,
    NSEventModifierFlagShift,
    NSEventTypeKeyDown,
    NSEventMaskPressure,
    NSEventMaskSmartMagnify,
    NSEventTypePressure,
    NSEventTypeSmartMagnify,
    NSFont,
    NSFontWeightSemibold,
    NSMakeRect,
    NSMenu,
    NSMenuItem,
    NSModalResponseOK,
    NSOpenPanel,
    NSPopUpButton,
    NSSavePanel,
    NSTextField,
    NSToolbar,
    NSToolbarDisplayModeIconOnly,
    NSToolbarItem,
    NSView,
    NSWindow,
    NSWindowStyleMaskClosable,
    NSWindowStyleMaskMiniaturizable,
    NSWindowStyleMaskResizable,
    NSWindowStyleMaskTitled,
    NSWindowToolbarStyleUnifiedCompact,
    NSWorkspace,
    NSWorkspaceAccessibilityDisplayOptionsDidChangeNotification,
)
from Foundation import NSArray, NSDictionary, NSURL, NSURLRequest
from WebKit import (
    WKContentWorld,
    WKNavigationActionPolicyAllow,
    WKNavigationActionPolicyCancel,
    WKNavigationActionPolicyDownload,
    WKNavigationResponsePolicyAllow,
    WKNavigationResponsePolicyDownload,
    WKUserScript,
    WKUserScriptInjectionTimeAtDocumentStart,
    WKWebView,
    WKWebViewConfiguration,
)


LOGGER = logging.getLogger(__name__)
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}
WINDOW_STYLE = (
    NSWindowStyleMaskTitled
    | NSWindowStyleMaskClosable
    | NSWindowStyleMaskMiniaturizable
    | NSWindowStyleMaskResizable
)
WORKSTATION_TOOLBAR_ITEM = "AudioEnhancerMAX.Workstation"
STUDIO_TOOLBAR_HANDLER = "studioToolbar"
STUDIO_PHASES = {"record": "Record", "edit": "Edit", "mix": "Mix", "export": "Export"}
STUDIO_ACTIONS = {
    "new-project": ("New Project…", "Start a new empty Studio project"),
    "reset-view": ("Reset View", "Restore the Studio layout and timeline navigation"),
    "audio-devices": ("Audio Devices…", "Choose recording input and playback outputs"),
    "reset-timeline": ("Reset Timeline…", "Review and clear this project's timeline"),
    "import": ("Import Media…", "Import media into Studio"),
    "add-track": ("Add Track", "Add an audio track to the timeline"),
    "add-marker": ("Add Marker", "Add a marker at the playhead"),
    "split": ("Split Clip", "Split the selected clip at the playhead"),
    "undo": ("Undo", "Undo the last timeline edit"),
    "redo": ("Redo", "Redo the last timeline edit"),
    "play": ("Play", "Start timeline playback"),
    "pause": ("Pause", "Pause timeline playback"),
    "stop": ("Stop", "Stop timeline playback"),
    "record-start": ("Record…", "Choose the recording input and start recording"),
    "record-stop": ("Stop Recording", "Stop recording"),
    "stream-preview": ("Mix Preview", "Preview the Studio mix"),
    "export": ("Export…", "Open Studio export options"),
    "panels": ("Panels", "Show the Studio panels menu"),
}
STUDIO_CONTEXT_ACTIONS = {
    "record": {"import", "record-start", "record-stop", "add-track"},
    "edit": {"split", "add-track", "add-marker", "undo", "redo"},
    "mix": {"play", "pause", "stop", "stream-preview"},
    "export": {"export", "stream-preview", "panels"},
}
TOOLBAR_DELEGATE = objc.protocolNamed("NSToolbarDelegate")

# Commands route into the same local views as the web controls.
WORKSTATION_ACTIONS = (
    (
        "Clean",
        "Open the recording workspace",
        """switchPanel('upload-panel');
        const inspector = document.getElementById('credentials-inspector');
        if (inspector?.open) inspector.open = false;
        window.aemWorkspace?.selectStage('clean', true);
        const upload = document.getElementById('upload-zone');
        if (upload?.getClientRects().length) upload.focus();""",
    ),
    (
        "Studio",
        "Open the multitrack editor",
        """switchPanel('project-studio-panel');
        const heading = document.getElementById('project-studio-title');
        if (heading) { heading.tabIndex = -1; heading.focus(); }""",
    ),
    (
        "Verify",
        "Open local content verification",
        """switchPanel('upload-panel');
        if (window.aemWorkspace?.openVerifier()) return;
        window.aemCredentialsReady?.then(() => {
            if (!document.getElementById('upload-panel')?.classList.contains('active')) return;
            if (!window.aemWorkspace?.openVerifier()) {
                showToast('error', 'Local verification is unavailable.');
            }
        });""",
    ),
)


def _studio_toolbar_snapshot(body):
    keys = {"active", "phase", "actions", "canResetTimeline"}
    if not isinstance(body, (dict, NSDictionary)) or set(body) != keys:
        raise ValueError("Invalid Studio toolbar message")
    active, phase, actions = body["active"], body["phase"], body["actions"]
    can_reset = body["canResetTimeline"]
    if (
        type(active) is not bool or type(can_reset) is not bool
        or not isinstance(phase, str) or phase not in STUDIO_PHASES
        or not isinstance(actions, (tuple, list, NSArray)) or len(actions) > 3
        or (not active and (len(actions) or can_reset))
    ):
        raise ValueError("Invalid Studio toolbar context")
    if not active:
        return None

    checked = {}
    for action in actions:
        if not isinstance(action, (dict, NSDictionary)) or set(action) != {"id", "enabled"}:
            raise ValueError("Invalid Studio toolbar action")
        action_id, enabled = action["id"], action["enabled"]
        if (
            not isinstance(action_id, str) or action_id not in STUDIO_CONTEXT_ACTIONS[phase]
            or action_id in checked or type(enabled) is not bool
        ):
            raise ValueError("Invalid Studio toolbar action")
        checked[str(action_id)] = enabled
    return str(phase), tuple(checked.items()), can_reset


def _toolbar_bootstrap(material, studio_toolbar=False):
    return rf"""
(() => {{
    const host = window.location.hostname.replace(/^\[|\]$/g, "");
    if (!{json.dumps(sorted(LOCAL_HOSTS))}.includes(host)) return;
    const apply = () => {{
        const root = document.documentElement;
        if (!root) return false;
        root.dataset.aemNativeToolbar = "true";
        root.dataset.aemToolbarMaterial = {json.dumps(material)};
        root.dataset.aemNativeStudioToolbar = {json.dumps(str(studio_toolbar).lower())};
        return true;
    }};
    if (!apply()) {{
        const observer = new MutationObserver(() => {{ if (apply()) observer.disconnect(); }});
        observer.observe(document, {{ childList: true }});
    }}
}})();
"""


WORKSPACE_PICKER_WORLD = "AudioEnhancerMAXWorkspaceFilePicker"
WORKSPACE_PICKER_SCRIPT = """
(() => {
    let workspaceInput = false;
    document.addEventListener("click", ({ target }) => {
        if (target instanceof HTMLInputElement && target.type === "file") {
            workspaceInput = ({
                "file-input": "workspace", "studio-file-input": "studio",
                "studio-relink-input": "studio", "studio-bundle-input": "bundle",
            })[target.id] || false;
        }
    }, true);
    window.takeWorkspaceFilePickerIntent = () => {
        const intent = workspaceInput;
        workspaceInput = false;
        return intent;
    };
})();
"""


def _workspace_file_url(url, extensions=ALLOWED_EXTENSIONS) -> bool:
    return bool(
        url is not None and url.isFileURL() and not url.hasDirectoryPath()
        and Path(str(url.lastPathComponent())).suffix.lower() in extensions
    )


class WorkspaceFilePanelDelegate(
    objc.lookUpClass("NSObject"), protocols=[objc.protocolNamed("NSOpenSavePanelDelegate")]
):
    def panel_shouldEnableURL_(self, _panel, url):
        # Folders must stay available for navigation. The panel separately
        # disables choosing a directory as the recording.
        return bool(url.isFileURL() and url.hasDirectoryPath()) or _workspace_file_url(
            url, getattr(self, "extensions", ALLOWED_EXTENSIONS)
        )


def _is_local_url(value: str) -> bool:
    parsed = urlparse(value)
    return parsed.scheme in {"http", "https"} and parsed.hostname in LOCAL_HOSTS


def _frontend_resource_dir() -> Path:
    bundle_root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
    return bundle_root / "frontend"


def _about_html(*, version: str, build_number: str, distribution: str) -> str:
    edition = "Mac App Store" if distribution == "app-store" else "Direct download"
    version = escape(version)
    build_number = escape(build_number)
    return f"""
    <!doctype html>
    <html lang="en">
      <head>
        <meta charset="utf-8">
        <meta name="color-scheme" content="dark">
        <meta name="viewport" content="width=device-width, initial-scale=1">
        <style>
          :root {{ --bg:#080b0f; --card:#11171d; --line:#28333d; --text:#eef3f6;
                  --muted:#9aa7b3; --cyan:#43dce5; --purple:#aa83ff; --coral:#ff766d; }}
          * {{ box-sizing:border-box; }}
          body {{ margin:0; background:var(--bg); color:var(--text);
                  font:14px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif; }}
          main {{ max-width:880px; margin:0 auto; padding:34px; }}
          .hero {{ display:grid; grid-template-columns:92px 1fr; gap:22px; align-items:center;
                   padding-bottom:26px; border-bottom:1px solid var(--line); }}
          .logo {{ width:88px; height:88px; border-radius:20px; }}
          .kicker {{ color:var(--cyan); font-size:11px; font-weight:700; letter-spacing:.12em;
                     text-transform:uppercase; }}
          h1 {{ font-size:30px; line-height:1.15; margin:4px 0 6px; }}
          h2 {{ font-size:18px; margin:0 0 12px; }}
          h3 {{ font-size:14px; margin:0 0 5px; }}
          p {{ margin:5px 0; }}
          .byline,.muted {{ color:var(--muted); }}
          .meta {{ display:grid; grid-template-columns:repeat(4,1fr); gap:10px; margin:22px 0; }}
          .meta div,.card {{ background:var(--card); border:1px solid var(--line); border-radius:12px; }}
          .meta div {{ padding:12px; }}
          .meta span {{ display:block; color:var(--muted); font-size:11px; text-transform:uppercase; }}
          .meta strong {{ display:block; margin-top:3px; }}
          section {{ padding:22px 0; border-top:1px solid var(--line); }}
          .grid {{ display:grid; grid-template-columns:repeat(2,1fr); gap:12px; }}
          .card {{ padding:15px; }}
          ul,ol {{ margin:8px 0 0; padding-left:20px; }}
          code {{ color:var(--cyan); }}
          .notice {{ border-left:3px solid var(--coral); padding:9px 12px; margin-top:14px;
                     color:#ffd3cf; background:#271516; border-radius:0 8px 8px 0; }}
          .actions {{ display:flex; flex-wrap:wrap; gap:9px; margin-top:14px; }}
          a.button {{ color:var(--text); text-decoration:none; border:1px solid #3a4a57;
                     background:#162029; border-radius:8px; padding:8px 11px; font-weight:600; }}
          a.button.primary {{ border-color:#238e95; color:#9af5fa; }}
          footer {{ color:var(--muted); font-size:12px; padding-top:22px; border-top:1px solid var(--line); }}
          @media(max-width:700px) {{ .meta,.grid {{ grid-template-columns:1fr 1fr; }} }}
        </style>
      </head>
      <body>
        <main>
          <div class="hero">
            <img class="logo" src="img/audioenhancermax-logo.png" alt="AudioEnhancerMAX logo">
            <div><span class="kicker">Local-first audio workspace</span>
              <h1>AudioEnhancerMAX</h1>
              <p>Clean audio, compare revisions, and export with a report linked to the result.</p>
              <p class="byline">Created and maintained by <strong>Fabrizio Degni</strong></p>
            </div>
          </div>

          <div class="meta">
            <div><span>Version</span><strong>{version} · build {build_number}</strong></div>
            <div><span>Channel</span><strong>{RELEASE_LABEL}</strong></div>
            <div><span>Distribution</span><strong>{edition}</strong></div>
            <div><span>License</span><strong>MIT</strong></div>
          </div>

          <section><h2>Purpose and core capabilities</h2>
            <div class="grid">
              <div class="card"><h3>Enhance audio locally</h3><p class="muted">Import, inspect, clean, compare and export recordings while preserving the original.</p></div>
              <div class="card"><h3>Speech tools</h3><p class="muted">Local Faster-Whisper transcription plus clearly identified optional speech services.</p></div>
              <div class="card"><h3>Native macOS experience</h3><p class="muted">Apple Silicon app with native Open and Save panels and no Terminal command required.</p></div>
              <div class="card"><h3>Companion pairing</h3><p class="muted">Find the Mac from the companion or invite a discoverable phone from the Mac. Confirm the same code on both devices before transferring audio.</p></div>
            </div>
          </section>

          <section><h2>Privacy and data flow</h2>
            <div class="grid">
              <div class="card"><h3>Local by default</h3><p class="muted">Core audio processing and packaged transcription run on this Mac. The private desktop service listens only on <code>127.0.0.1</code> and stops with the app.</p></div>
              <div class="card"><h3>Network features are optional</h3><p class="muted">Online speech services, companion transfers and C2PA timestamping use the network when you select those features. The timestamp authority receives a fingerprint.</p></div>
              <div class="card"><h3>No maintainer telemetry</h3><p class="muted">Recordings, outputs and diagnostics are not automatically uploaded to the maintainer.</p></div>
              <div class="card"><h3>User-controlled files</h3><p class="muted">You choose source files and export destinations with standard macOS panels.</p></div>
            </div>
            <div class="actions">
              <a class="button primary" href="https://www.fabriziodegni.com/AudioEnhancerMAX/privacy.html" target="_blank">Privacy notice</a>
              <a class="button" href="https://www.fabriziodegni.com/AudioEnhancerMAX/accessibility.html" target="_blank">Accessibility</a>
            </div>
          </section>

          <section><h2>System requirements and supported files</h2>
            <ul>
              <li>Apple Silicon Mac (arm64), macOS 13.0 or later.</li>
              <li>Core Mac App Store workflow is self-contained; optional Ollama, online TTS and LAN workers are not required.</li>
              <li>Import limit: 500 MB per file.</li>
              <li>Supported inputs include WAV, MP3, MP4, FLAC, OGG, M4A, AAC and WMA.</li>
            </ul>
          </section>

          <section><h2>Support and issue reporting</h2>
            <p>Support is community-based and does not require an AudioEnhancerMAX account. Search existing GitHub tickets before opening a new issue.</p>
            <p class="muted">Include the app version and distribution, macOS version, Mac model and chip, exact reproduction steps, selected modules, output format and the complete redacted error message.</p>
            <div class="notice"><strong>Do not publish sensitive material.</strong><br>Never attach confidential recordings, transcripts, credentials, personal identifiers or unreviewed logs to a public ticket. Use a synthetic or redacted sample.</div>
            <div class="actions">
              <a class="button primary" href="https://www.fabriziodegni.com/AudioEnhancerMAX/support.html" target="_blank">Official support page</a>
              <a class="button" href="https://github.com/sev7enITA/AudioEnhancerMAX/issues/new/choose" target="_blank">Open support ticket</a>
              <a class="button" href="https://github.com/sev7enITA/AudioEnhancerMAX/issues" target="_blank">Search tickets</a>
              <a class="button" href="https://github.com/sev7enITA/AudioEnhancerMAX/releases" target="_blank">Releases</a>
            </div>
          </section>

          <section><h2>Architecture</h2>
            <div class="grid">
              <div class="card"><h3>Backend</h3><p class="muted">FastAPI + Python 3.11</p></div>
              <div class="card"><h3>Native shell</h3><p class="muted">AppKit + WKWebView</p></div>
              <div class="card"><h3>Audio and AI</h3><p class="muted">PyAV, SciPy and Pedalboard. The app shows which optional model engines and hardware backends are available.</p></div>
              <div class="card"><h3>Project</h3><p class="muted">Source code, documentation and release history are available on GitHub.</p></div>
            </div>
            <div class="actions"><a class="button" href="https://github.com/sev7enITA/AudioEnhancerMAX" target="_blank">GitHub repository</a><a class="button" href="https://sourceforge.net/projects/audioenhancermax/" target="_blank">SourceForge project</a></div>
          </section>

          <section><h2>Support scope and warranty</h2>
            <p class="muted">Support is provided on a reasonable-effort basis by the maintainer and contributors. No guaranteed response or resolution time is offered unless a separate written agreement exists. AudioEnhancerMAX is provided under the MIT License without warranty.</p>
          </section>

          <footer><strong>AudioEnhancerMAX {version} (build {build_number})</strong><br>
            Copyright (c) 2026 Fabrizio Degni. Open source under the MIT License.</footer>
        </main>
      </body>
    </html>
    """


class NativeAppDelegate(
    objc.lookUpClass("NSObject"), protocols=[
        TOOLBAR_DELEGATE, objc.protocolNamed("WKScriptMessageHandler"),
        objc.protocolNamed("NSMenuItemValidation"),
    ]
):
    """Own the native window and coordinate it with the embedded server."""

    def init(self):
        self = objc.super(NativeAppDelegate, self).init()
        if self is None:
            return None
        self.app_name = "AudioEnhancerMAX"
        self.app_version = "3.8.2"
        self.build_number = "development"
        self.distribution = "direct"
        self.frontend_url = None
        self.health_check = None
        self.server = None
        self.server_thread = None
        self.shutdown_callback = None
        self.window = None
        self.web_view = None
        self.about_window = None
        self.about_web_view = None
        self._ready_thread = None
        self._terminating = False
        self._open_panel = None
        self._workstation_controls = {}
        self._workstation_toolbar = None
        self._workstation_item = None
        self._workstation_rendering = None
        self._workspace_notification_center = None
        self._studio_gesture_monitor = None
        self._studio_force_pressed = False
        self._studio_toolbar_state = None
        self._studio_toolbar_controller = None
        self._global_dictation_monitor = None
        self._local_dictation_monitor = None
        self._dictation_held = False
        return self

    def applicationDidFinishLaunching_(self, _notification):
        application = NSApplication.sharedApplication()
        application.setActivationPolicy_(NSApplicationActivationPolicyRegular)
        self._build_menu(application)

        frame = NSMakeRect(0.0, 0.0, 1440.0, 900.0)
        self.window = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            frame,
            WINDOW_STYLE,
            NSBackingStoreBuffered,
            False,
        )
        self.window.setTitle_(self.app_name)
        self.window.setAppearance_(NSAppearance.appearanceNamed_(NSAppearanceNameDarkAqua))
        self.window.setBackgroundColor_(NSColor.colorWithSRGBRed_green_blue_alpha_(0.065, 0.095, 0.13, 1))
        self.window.setTitlebarAppearsTransparent_(True)
        self.window.setMinSize_((1024.0, 700.0))
        self.window.setFrameAutosaveName_("AudioEnhancerMAXMainWindow")
        self.window.setRestorable_(False)
        self.window.setDelegate_(self)

        configuration = WKWebViewConfiguration.alloc().init()
        world = WKContentWorld.worldWithName_(WORKSPACE_PICKER_WORLD)
        picker_script = WKUserScript.alloc().initWithSource_injectionTime_forMainFrameOnly_inContentWorld_(
            WORKSPACE_PICKER_SCRIPT, WKUserScriptInjectionTimeAtDocumentStart, True, world
        )
        controller = configuration.userContentController()
        controller.addUserScript_(picker_script)
        gesture_script = WKUserScript.alloc().initWithSource_injectionTime_forMainFrameOnly_(
            "window.aemNativeTimelineGestures = true;", WKUserScriptInjectionTimeAtDocumentStart, True
        )
        controller.addUserScript_(gesture_script)
        material, _interactive, _glass, _container = self._workstation_appearance()
        toolbar_script = WKUserScript.alloc().initWithSource_injectionTime_forMainFrameOnly_(
            _toolbar_bootstrap(material), WKUserScriptInjectionTimeAtDocumentStart, True
        )
        controller.addUserScript_(toolbar_script)
        controller.addScriptMessageHandler_name_(self, STUDIO_TOOLBAR_HANDLER)
        controller.addScriptMessageHandler_name_(self, "aemWatchFolder")
        controller.addScriptMessageHandler_name_(self, "aemDictationShortcut")
        self._studio_toolbar_controller = controller
        self.web_view = WKWebView.alloc().initWithFrame_configuration_(frame, configuration)
        self.web_view.setNavigationDelegate_(self)
        self.web_view.setUIDelegate_(self)
        self.window.setContentView_(self.web_view)
        self.web_view.setAllowsMagnification_(False)
        self._studio_gesture_monitor = NSEvent.addLocalMonitorForEventsMatchingMask_handler_(
            NSEventMaskMagnify | NSEventMaskSmartMagnify | NSEventMaskPressure,
            self._forward_studio_gesture,
        )
        self._install_workstation_controls()
        self._show_loading_screen()

        self.window.center()
        self.window.makeKeyAndOrderFront_(None)
        application.activateIgnoringOtherApps_(True)

        self._ready_thread = threading.Thread(
            target=self._wait_for_server,
            name="AudioEnhancerMAX readiness",
            daemon=True,
        )
        self._ready_thread.start()

    @objc.python_method
    def _workstation_appearance(self):
        workspace = NSWorkspace.sharedWorkspace()
        if workspace.accessibilityDisplayShouldReduceTransparency():
            return "solid", False, None, None
        try:
            glass_class = objc.lookUpClass("NSGlassEffectView")
            container_class = objc.lookUpClass("NSGlassEffectContainerView")
        except objc.nosuchclass_error:
            return "solid", False, None, None
        interactive = (
            not workspace.accessibilityDisplayShouldReduceMotion()
            and glass_class.instancesRespondToSelector_("setEffectIsInteractive:")
        )
        return "liquid-glass", interactive, glass_class, container_class

    @objc.python_method
    def _install_workstation_controls(self):
        toolbar = NSToolbar.alloc().initWithIdentifier_(WORKSTATION_TOOLBAR_ITEM)
        toolbar.setDelegate_(self)
        toolbar.setAllowsUserCustomization_(False)
        toolbar.setAutosavesConfiguration_(False)
        toolbar.setDisplayMode_(NSToolbarDisplayModeIconOnly)
        if toolbar.respondsToSelector_("setCenteredItemIdentifiers:"):
            toolbar.setCenteredItemIdentifiers_({WORKSTATION_TOOLBAR_ITEM})
        self._workstation_toolbar = toolbar
        self.window.setToolbarStyle_(NSWindowToolbarStyleUnifiedCompact)
        self.window.setToolbar_(toolbar)

        self._workspace_notification_center = NSWorkspace.sharedWorkspace().notificationCenter()
        self._workspace_notification_center.addObserver_selector_name_object_(
            self, "workstationAccessibilityChanged:",
            NSWorkspaceAccessibilityDisplayOptionsDidChangeNotification, None,
        )

    def toolbarAllowedItemIdentifiers_(self, _toolbar):
        return [WORKSTATION_TOOLBAR_ITEM]

    def toolbarDefaultItemIdentifiers_(self, _toolbar):
        return [WORKSTATION_TOOLBAR_ITEM]

    @objc.typedSelector(TOOLBAR_DELEGATE.descriptionForInstanceMethod_(
        b"toolbar:itemForItemIdentifier:willBeInsertedIntoToolbar:"
    )[1])
    def toolbar_itemForItemIdentifier_willBeInsertedIntoToolbar_(self, _toolbar, identifier, inserting):
        if identifier != WORKSTATION_TOOLBAR_ITEM:
            return None
        item = NSToolbarItem.alloc().initWithItemIdentifier_(identifier)
        item.setLabel_("Workspace")
        item.setPaletteLabel_("Workspace")
        item.setAutovalidates_(False)
        # The view supplies its own shared material. Keep the toolbar item
        # borderless so AppKit does not add a second glass background.
        item.setBordered_(False)
        appearance = self._workstation_appearance()
        view, controls = self._make_workstation_view(appearance)
        item.setView_(view)
        if inserting:
            self._workstation_item = item
            self._workstation_controls = controls
            self._record_workstation_appearance(appearance)
        return item

    @objc.python_method
    def _workstation_navigation(self):
        enabled = self._is_workstation_page(self.web_view)
        controls = {}
        for index, (title, help_text, _) in enumerate(WORKSTATION_ACTIONS):
            button = NSButton.buttonWithTitle_target_action_(title, self, "openWorkstation:")
            button.setTag_(index)
            button.setToolTip_(help_text)
            button.setFont_(NSFont.systemFontOfSize_weight_(13, NSFontWeightSemibold))
            button.setEnabled_(enabled)
            controls[title] = button
        return controls, [86.0] * len(controls)

    @objc.python_method
    def _studio_toolbar_controls(self):
        phase, actions, _can_reset = self._studio_toolbar_state
        controls = {}
        font = NSFont.systemFontOfSize_weight_(13, NSFontWeightSemibold)
        for action_id, enabled in (("new-project", True), *actions):
            title, help_text = STUDIO_ACTIONS[action_id]
            button = NSButton.buttonWithTitle_target_action_(title, self, "runStudioToolbarAction:")
            button.setToolTip_(help_text)
            button.setFont_(font)
            button.setEnabled_(enabled)
            controls[action_id] = button
            if action_id == "new-project":
                popup = NSPopUpButton.alloc().initWithFrame_pullsDown_(NSMakeRect(0, 0, 96, 30), False)
                popup.addItemsWithTitles_(list(STUDIO_PHASES.values()))
                popup.selectItemWithTitle_(STUDIO_PHASES[phase])
                popup.setToolTip_("Choose the Studio mode")
                popup.setAccessibilityLabel_("Studio mode")
                popup.setFont_(font)
                popup.setTarget_(self)
                popup.setAction_("selectStudioToolbarPhase:")
                controls["phase"] = popup
        return controls, [max(78.0, control.fittingSize().width + 12.0) for control in controls.values()]

    @objc.python_method
    def _make_workstation_view(self, appearance):
        _material, interactive, glass_class, container_class = appearance
        if self._studio_toolbar_state is None:
            controls, widths = self._workstation_navigation()
        else:
            controls, widths = self._studio_toolbar_controls()
        button_height, gap = 30.0, 6.0
        group_width = sum(widths) + gap * (len(widths) - 1)
        group_frame = NSMakeRect(0, 0, group_width, button_height)
        group_content = NSView.alloc().initWithFrame_(group_frame)
        group = group_content
        if container_class is not None:
            group = container_class.alloc().initWithFrame_(group_frame)
            group.setSpacing_(gap)
            group.setContentView_(group_content)
        group.widthAnchor().constraintEqualToConstant_(group_width).setActive_(True)
        group.heightAnchor().constraintEqualToConstant_(button_height).setActive_(True)

        x = 0.0
        for control, width in zip(controls.values(), widths):
            frame = NSMakeRect(x, 0, width, button_height)
            x += width + gap
            if glass_class is None:
                control.setFrame_(frame)
                group_content.addSubview_(control)
                continue
            glass = glass_class.alloc().initWithFrame_(frame)
            glass.setCornerRadius_(button_height / 2)
            if interactive:
                glass.setEffectIsInteractive_(True)
            control.setBordered_(False)
            control.setFrame_(NSMakeRect(0, 0, width, button_height))
            glass.setContentView_(control)
            group_content.addSubview_(glass)
        return group, controls

    @objc.python_method
    def _rebuild_workstation_controls(self, appearance):
        if self._workstation_item is None:
            return
        responder = self.window.firstResponder()
        focused = next((name for name, old in self._workstation_controls.items() if old == responder), None)
        view, controls = self._make_workstation_view(appearance)
        self._workstation_item.setView_(view)
        self._workstation_controls = controls
        if focused is not None:
            next_control = controls.get(focused)
            if next_control is None or not next_control.isEnabled():
                next_control = controls.get("phase", controls.get("Studio"))
            if next_control is not None and next_control.isEnabled():
                self.window.makeFirstResponder_(next_control)

    @objc.python_method
    def _record_workstation_appearance(self, appearance):
        self._workstation_rendering = appearance[:2]
        LOGGER.info(
            "Workstation toolbar: %s (%s)",
            "AppKit Liquid Glass, shared compositor" if appearance[2] else "solid AppKit buttons",
            "interactive" if appearance[1] else "no interactive glass animation",
        )

    def workstationAccessibilityChanged_(self, _notification):
        if not self._terminating:
            self.performSelectorOnMainThread_withObject_waitUntilDone_(
                "refreshWorkstationAppearance:", None, False
            )

    def refreshWorkstationAppearance_(self, _sender):
        if self._terminating or self._workstation_item is None:
            return
        appearance = self._workstation_appearance()
        if appearance[:2] == self._workstation_rendering:
            return
        self._rebuild_workstation_controls(appearance)
        self._record_workstation_appearance(appearance)
        self._update_workstation_bridge()

    @objc.python_method
    def _update_workstation_bridge(self):
        if self._workstation_rendering and self._is_workstation_page(self.web_view):
            self.web_view.evaluateJavaScript_completionHandler_(
                _toolbar_bootstrap(self._workstation_rendering[0], self._studio_toolbar_state is not None), None
            )

    @objc.python_method
    def _matches_workstation_url(self, url):
        if url is None or not self.frontend_url:
            return False
        value = str(url.absoluteString())
        if not _is_local_url(value):
            return False
        current = urlparse(value)
        expected = urlparse(self.frontend_url)
        return (current.scheme, current.netloc, current.path) == (
            expected.scheme, expected.netloc, expected.path,
        )

    @objc.python_method
    def _is_workstation_page(self, view):
        return view is not None and view == self.web_view and self._matches_workstation_url(view.URL())

    @objc.python_method
    def _set_studio_toolbar_state(self, state):
        previous = self._studio_toolbar_state
        if state == previous:
            return
        self._studio_toolbar_state = state
        switched_workspace = state is None or previous is None
        if not switched_workspace and tuple(dict(state[1])) == tuple(dict(previous[1])):
            self._workstation_controls["phase"].selectItemWithTitle_(STUDIO_PHASES[state[0]])
            for action_id, enabled in state[1]:
                control = self._workstation_controls[action_id]
                if not enabled and control == self.window.firstResponder():
                    self.window.makeFirstResponder_(self._workstation_controls["phase"])
                control.setEnabled_(enabled)
        else:
            self._rebuild_workstation_controls(self._workstation_appearance())
        if switched_workspace:
            self._update_workstation_bridge()

    def userContentController_didReceiveScriptMessage_(self, controller, message):
        if (
            self._terminating or controller != self._studio_toolbar_controller
            or message.name() not in {STUDIO_TOOLBAR_HANDLER, "aemWatchFolder", "aemDictationShortcut"}
            or not self._is_workstation_page(message.webView())
        ):
            return
        frame = message.frameInfo()
        if not frame.isMainFrame() or not self._matches_workstation_url(frame.request().URL()):
            return
        if message.name() == "aemWatchFolder":
            self._choose_batch_folder()
            return
        if message.name() == "aemDictationShortcut":
            self._configure_dictation_shortcut(str(message.body()) == "enable")
            return
        try:
            state = _studio_toolbar_snapshot(message.body())
        except ValueError:
            LOGGER.debug("Ignored malformed Studio toolbar snapshot")
            return
        self._set_studio_toolbar_state(state)

    @objc.python_method
    def _dispatch_dictation(self, event, detail):
        if self._is_workstation_page(self.web_view):
            args = json.dumps([event, detail])
            self.web_view.evaluateJavaScript_completionHandler_(
                f"(([name,detail])=>window.dispatchEvent(new CustomEvent(name,{{detail}})))({args});", None,
            )

    @objc.python_method
    def _configure_dictation_shortcut(self, enable):
        for name in ("_global_dictation_monitor", "_local_dictation_monitor"):
            monitor = getattr(self, name)
            if monitor is not None:
                NSEvent.removeMonitor_(monitor)
                setattr(self, name, None)
        if self._dictation_held:
            self._dictation_held = False
            self._dispatch_dictation("aem-dictation-key", "stop")
        if not enable:
            self._dispatch_dictation("aem-dictation-status", {"active": False})
            return
        from Quartz import AXIsProcessTrusted

        if not AXIsProcessTrusted():
            self._dispatch_dictation("aem-dictation-status", {"active": False, "requires_accessibility": True})
            return
        mask = NSEventMaskKeyDown | NSEventMaskKeyUp
        self._global_dictation_monitor = NSEvent.addGlobalMonitorForEventsMatchingMask_handler_(mask, self._dictation_key)

        def in_app(event):
            self._dictation_key(event)
            return event

        self._local_dictation_monitor = NSEvent.addLocalMonitorForEventsMatchingMask_handler_(mask, in_app)
        self._dispatch_dictation("aem-dictation-status", {"active": self._global_dictation_monitor is not None})

    @objc.python_method
    def _dictation_key(self, event):
        # Physical D is stable on macOS, regardless of the active keyboard layout.
        if event.keyCode() != 2 or not self._is_workstation_page(self.web_view):
            return
        if event.type() == NSEventTypeKeyDown:
            required = NSEventModifierFlagControl | NSEventModifierFlagOption | NSEventModifierFlagCommand
            modifiers = event.modifierFlags() & (required | NSEventModifierFlagShift)
            if modifiers == required and not event.isARepeat() and not self._dictation_held:
                self._dictation_held = True
                self._dispatch_dictation("aem-dictation-key", "start")
        elif self._dictation_held:
            self._dictation_held = False
            self._dispatch_dictation("aem-dictation-key", "stop")

    @objc.python_method
    def _choose_batch_folder(self):
        from app.services.folder_intake import register_native

        if self._open_panel is not None:
            return
        panel = NSOpenPanel.alloc().init()
        panel.setCanChooseDirectories_(True)
        panel.setCanChooseFiles_(False)
        panel.setAllowsMultipleSelection_(False)
        panel.setMessage_("Select the source folder AudioEnhancerMAX may read for batch intake.")
        self._open_panel = (panel, None)

        def selected(result):
            self._open_panel = None
            if not self._is_workstation_page(self.web_view):
                return
            payload = None
            try:
                if result == NSModalResponseOK and panel.URL() is not None:
                    payload = register_native(Path(str(panel.URL().path())))
            except (OSError, ValueError):
                payload = {"error": "Could not open this folder for local intake."}
            script = "window.dispatchEvent(new CustomEvent('aem-watch-folder', {detail:" + json.dumps(payload) + "}));"
            self.web_view.evaluateJavaScript_completionHandler_(script, None)

        panel.beginSheetModalForWindow_completionHandler_(self.window, selected)

    @objc.python_method
    def _forward_studio_gesture(self, event):
        event_type = event.type()
        force_click = event_type == NSEventTypePressure
        if force_click:
            pressed = event.stage() >= 2
            began = pressed and not self._studio_force_pressed
            self._studio_force_pressed = pressed
            if not began:
                return event

        view = self.web_view
        if event.window() != self.window or not self._is_workstation_page(view):
            return event

        point = view.convertPoint_fromView_(event.locationInWindow(), None)
        bounds = view.bounds()
        x = point.x - bounds.origin.x
        y = point.y - bounds.origin.y
        if not view.isFlipped():
            y = bounds.size.height - y
        if not (0 <= x < bounds.size.width and 0 <= y < bounds.size.height):
            return event

        kind = "inspect" if force_click else "smart" if event_type == NSEventTypeSmartMagnify else "magnify"
        delta = event.magnification() if kind == "magnify" else 0
        if kind != "magnify" or (math.isfinite(delta) and delta != 0):
            arguments = json.dumps([kind, x, y, delta])
            view.evaluateJavaScript_completionHandler_(
                f"window.aemStudioTimeline?.nativeGesture(...{arguments})", None
            )
        return event

    def openWorkstation_(self, sender):
        if not self._is_workstation_page(self.web_view):
            return
        script = WORKSTATION_ACTIONS[sender.tag()][2]
        self.window.makeFirstResponder_(self.web_view)
        self.web_view.evaluateJavaScript_completionHandler_(
            "(() => { if (typeof switchPanel !== 'function' || "
            "document.querySelector('#preflight-overlay.visible')) return; "
            f"{script} }})()",
            None,
        )

    @objc.python_method
    def _run_studio_toolbar_action(self, action_id):
        if action_id not in STUDIO_ACTIONS or not self._is_workstation_page(self.web_view):
            return
        # Return focus to the document when the command opens an editor or dialog.
        if action_id in {"new-project", "add-marker", "audio-devices", "record-start", "reset-timeline", "panels"}:
            self.window.makeFirstResponder_(self.web_view)
        self.web_view.evaluateJavaScript_completionHandler_(
            f"window.aemStudioToolbar?.run({json.dumps(action_id)})", None
        )

    def runStudioToolbarAction_(self, sender):
        if not sender.isEnabled():
            return
        action_id = next((name for name, control in self._workstation_controls.items() if control == sender), None)
        self._run_studio_toolbar_action(action_id)

    def selectStudioToolbarPhase_(self, sender):
        if (
            self._studio_toolbar_state is None or sender != self._workstation_controls.get("phase")
            or not self._is_workstation_page(self.web_view)
        ):
            return
        phase = next((phase for phase, title in STUDIO_PHASES.items() if title == sender.titleOfSelectedItem()), None)
        if phase is not None:
            self.web_view.evaluateJavaScript_completionHandler_(
                f"window.aemStudioToolbar?.setPhase({json.dumps(phase)})", None
            )

    def newStudioProject_(self, _sender):
        self._run_studio_toolbar_action("new-project")

    def resetStudioView_(self, _sender):
        if self._studio_toolbar_state is not None:
            self._run_studio_toolbar_action("reset-view")

    def chooseStudioAudioDevices_(self, _sender):
        if self._studio_toolbar_state is not None:
            self._run_studio_toolbar_action("audio-devices")

    def resetStudioTimeline_(self, _sender):
        if self._studio_toolbar_state is not None and self._studio_toolbar_state[2]:
            self._run_studio_toolbar_action("reset-timeline")

    def validateMenuItem_(self, item):
        action = item.action()
        if action == "resetStudioTimeline:":
            return bool(self._studio_toolbar_state and self._studio_toolbar_state[2]
                        and self._is_workstation_page(self.web_view))
        if action in ("resetStudioView:", "chooseStudioAudioDevices:"):
            return self._studio_toolbar_state is not None and self._is_workstation_page(self.web_view)
        if action in ("newStudioProject:", "openWorkstation:"):
            return self._is_workstation_page(self.web_view)
        return True

    def webView_didStartProvisionalNavigation_(self, view, _navigation):
        if view == self.web_view:
            self._set_studio_toolbar_state(None)
            for control in self._workstation_controls.values():
                control.setEnabled_(False)

    def webView_didFinishNavigation_(self, view, _navigation):
        if view == self.web_view:
            enabled = self._is_workstation_page(view)
            if self._studio_toolbar_state is None:
                for control in self._workstation_controls.values():
                    control.setEnabled_(enabled)
            if enabled:
                self._update_workstation_bridge()

    def _build_menu(self, application):
        main_menu = NSMenu.alloc().init()

        app_menu_item = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(
            self.app_name, None, ""
        )
        main_menu.addItem_(app_menu_item)
        app_menu = NSMenu.alloc().initWithTitle_(self.app_name)
        about_item = app_menu.addItemWithTitle_action_keyEquivalent_(
            f"About {self.app_name}", "showAbout:", ""
        )
        about_item.setTarget_(self)
        app_menu.addItem_(NSMenuItem.separatorItem())
        app_menu.addItemWithTitle_action_keyEquivalent_(
            f"Hide {self.app_name}", "hide:", "h"
        )
        app_menu.addItemWithTitle_action_keyEquivalent_("Hide Others", "hideOtherApplications:", "")
        app_menu.addItemWithTitle_action_keyEquivalent_("Show All", "unhideAllApplications:", "")
        app_menu.addItem_(NSMenuItem.separatorItem())
        app_menu.addItemWithTitle_action_keyEquivalent_(
            f"Quit {self.app_name}", "terminate:", "q"
        )
        app_menu_item.setSubmenu_(app_menu)

        file_menu_item = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_("File", None, "")
        main_menu.addItem_(file_menu_item)
        file_menu = NSMenu.alloc().initWithTitle_("File")
        file_menu.addItemWithTitle_action_keyEquivalent_("New Project…", "newStudioProject:", "n").setTarget_(self)
        file_menu_item.setSubmenu_(file_menu)

        edit_menu_item = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(
            "Edit", None, ""
        )
        main_menu.addItem_(edit_menu_item)
        edit_menu = NSMenu.alloc().initWithTitle_("Edit")
        edit_menu.addItemWithTitle_action_keyEquivalent_("Undo", "undo:", "z")
        edit_menu.addItemWithTitle_action_keyEquivalent_("Redo", "redo:", "Z")
        edit_menu.addItem_(NSMenuItem.separatorItem())
        edit_menu.addItemWithTitle_action_keyEquivalent_("Cut", "cut:", "x")
        edit_menu.addItemWithTitle_action_keyEquivalent_("Copy", "copy:", "c")
        edit_menu.addItemWithTitle_action_keyEquivalent_("Paste", "paste:", "v")
        edit_menu.addItemWithTitle_action_keyEquivalent_("Select All", "selectAll:", "a")
        edit_menu.addItem_(NSMenuItem.separatorItem())
        edit_menu.addItemWithTitle_action_keyEquivalent_("Reset Timeline…", "resetStudioTimeline:", "").setTarget_(self)
        edit_menu_item.setSubmenu_(edit_menu)

        view_menu_item = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(
            "View", None, ""
        )
        main_menu.addItem_(view_menu_item)
        view_menu = NSMenu.alloc().initWithTitle_("View")
        reload_item = view_menu.addItemWithTitle_action_keyEquivalent_("Reload", "reload:", "r")
        reload_item.setTarget_(self)
        view_menu.addItem_(NSMenuItem.separatorItem())
        for index, (title, _help_text, _script) in enumerate(WORKSTATION_ACTIONS):
            item = view_menu.addItemWithTitle_action_keyEquivalent_(
                title, "openWorkstation:", str(index + 1)
            )
            item.setTarget_(self)
            item.setTag_(index)
        view_menu.addItem_(NSMenuItem.separatorItem())
        view_menu.addItemWithTitle_action_keyEquivalent_("Reset View", "resetStudioView:", "").setTarget_(self)
        view_menu.addItemWithTitle_action_keyEquivalent_("Audio Devices…", "chooseStudioAudioDevices:", "").setTarget_(self)
        view_menu.addItemWithTitle_action_keyEquivalent_(
            "Enter Full Screen", "toggleFullScreen:", "f"
        )
        view_menu_item.setSubmenu_(view_menu)

        window_menu_item = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(
            "Window", None, ""
        )
        main_menu.addItem_(window_menu_item)
        window_menu = NSMenu.alloc().initWithTitle_("Window")
        window_menu.addItemWithTitle_action_keyEquivalent_("Minimize", "performMiniaturize:", "m")
        window_menu.addItemWithTitle_action_keyEquivalent_("Zoom", "performZoom:", "")
        window_menu_item.setSubmenu_(window_menu)
        application.setWindowsMenu_(window_menu)

        application.setMainMenu_(main_menu)
        app_menu_item.setTitle_(self.app_name)

    def showAbout_(self, _sender):
        if self.about_window is None:
            frame = NSMakeRect(0.0, 0.0, 820.0, 720.0)
            self.about_window = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
                frame,
                WINDOW_STYLE,
                NSBackingStoreBuffered,
                False,
            )
            self.about_window.setTitle_(f"About {self.app_name}")
            self.about_window.setMinSize_((680.0, 560.0))
            self.about_window.setRestorable_(False)
            self.about_window.setReleasedWhenClosed_(False)
            self.about_window.setDelegate_(self)

            configuration = WKWebViewConfiguration.alloc().init()
            self.about_web_view = WKWebView.alloc().initWithFrame_configuration_(frame, configuration)
            self.about_web_view.setNavigationDelegate_(self)
            self.about_web_view.setUIDelegate_(self)
            self.about_window.setContentView_(self.about_web_view)

            base_url = NSURL.fileURLWithPath_isDirectory_(
                str(_frontend_resource_dir()), True
            )
            self.about_web_view.loadHTMLString_baseURL_(
                _about_html(
                    version=self.app_version,
                    build_number=self.build_number,
                    distribution=self.distribution,
                ),
                base_url,
            )
            self.about_window.center()

        self.about_window.makeKeyAndOrderFront_(None)
        NSApplication.sharedApplication().activateIgnoringOtherApps_(True)

    def _show_loading_screen(self):
        html = """
        <!doctype html>
        <html lang="en">
          <head>
            <meta charset="utf-8">
            <meta name="color-scheme" content="dark">
            <style>
              html, body { height: 100%; margin: 0; }
              body { display: grid; place-items: center; background: #080b0f;
                     color: #f4f7fa; font: 15px -apple-system, BlinkMacSystemFont, sans-serif; }
              main { text-align: center; }
              .mark { width: 58px; height: 58px; margin: 0 auto 20px; border-radius: 14px;
                      border: 1px solid #3fe4ea; box-shadow: 0 0 28px #18cbd144;
                      display: grid; place-items: center; color: #50e6ed; font-size: 28px; }
              h1 { font-size: 22px; margin: 0 0 8px; }
              p { color: #8e9aa7; margin: 0; }
            </style>
          </head>
          <body><main><div class="mark">∿</div><h1>AudioEnhancerMAX</h1>
          <p>Starting the private audio engine…</p></main></body>
        </html>
        """
        self.web_view.loadHTMLString_baseURL_(html, None)

    def _wait_for_server(self):
        for _ in range(160):
            if self._terminating:
                return
            if self.health_check():
                url = NSURL.URLWithString_(self.frontend_url)
                self.performSelectorOnMainThread_withObject_waitUntilDone_(
                    "loadApplicationURL:", url, False
                )
                return
            if self.server_thread is not None and not self.server_thread.is_alive():
                break
            time.sleep(0.25)
        self.performSelectorOnMainThread_withObject_waitUntilDone_(
            "showStartupError:", "The private audio engine could not be started.", False
        )

    def loadApplicationURL_(self, url):
        request = NSURLRequest.requestWithURL_(url)
        self.web_view.loadRequest_(request)

    def showStartupError_(self, message):
        alert = NSAlert.alloc().init()
        alert.setMessageText_("AudioEnhancerMAX could not start")
        alert.setInformativeText_(message)
        alert.addButtonWithTitle_("Quit")
        alert.runModal()
        NSApplication.sharedApplication().terminate_(None)

    def reload_(self, _sender):
        if self.web_view is not None:
            self.web_view.reload()

    def applicationShouldTerminateAfterLastWindowClosed_(self, _application):
        return True

    def windowWillClose_(self, notification):
        closing_window = notification.object()
        if closing_window is self.window and not self._terminating:
            NSApplication.sharedApplication().terminate_(None)

    def application_shouldSaveApplicationState_(self, _application, _coder):
        return False

    def application_shouldRestoreApplicationState_(self, _application, _coder):
        return False

    def applicationWillTerminate_(self, _notification):
        self._terminating = True
        self._configure_dictation_shortcut(False)
        if self._studio_toolbar_controller is not None:
            self._studio_toolbar_controller.removeScriptMessageHandlerForName_(STUDIO_TOOLBAR_HANDLER)
            self._studio_toolbar_controller.removeScriptMessageHandlerForName_("aemWatchFolder")
            self._studio_toolbar_controller.removeScriptMessageHandlerForName_("aemDictationShortcut")
            self._studio_toolbar_controller = None
        if self._workspace_notification_center is not None:
            self._workspace_notification_center.removeObserver_(self)
            self._workspace_notification_center = None
        if self._studio_gesture_monitor is not None:
            NSEvent.removeMonitor_(self._studio_gesture_monitor)
            self._studio_gesture_monitor = None
        if self.server is not None:
            self.server.should_exit = True
        if self.server_thread is not None and self.server_thread.is_alive():
            self.server_thread.join(timeout=10.0)
        if self.shutdown_callback is not None:
            try:
                self.shutdown_callback()
            except Exception:
                LOGGER.exception("Native shutdown cleanup failed")

    def webView_decidePolicyForNavigationAction_decisionHandler_(
        self, _web_view, navigation_action, decision_handler
    ):
        request_url = navigation_action.request().URL()
        value = request_url.absoluteString() if request_url is not None else ""
        if navigation_action.shouldPerformDownload():
            decision_handler(WKNavigationActionPolicyDownload)
        elif value.startswith("blob:") or _is_local_url(value):
            decision_handler(WKNavigationActionPolicyAllow)
        elif request_url is not None and request_url.scheme() in {"http", "https"}:
            NSWorkspace.sharedWorkspace().openURL_(request_url)
            decision_handler(WKNavigationActionPolicyCancel)
        else:
            decision_handler(WKNavigationActionPolicyAllow)

    def webView_decidePolicyForNavigationResponse_decisionHandler_(
        self, _web_view, navigation_response, decision_handler
    ):
        response = navigation_response.response()
        headers = response.allHeaderFields() if hasattr(response, "allHeaderFields") else {}
        disposition = str(headers.get("Content-Disposition", "")).lower()
        if "attachment" in disposition or not navigation_response.canShowMIMEType():
            decision_handler(WKNavigationResponsePolicyDownload)
        else:
            decision_handler(WKNavigationResponsePolicyAllow)

    def webView_navigationAction_didBecomeDownload_(self, _web_view, _action, download):
        download.setDelegate_(self)

    def webView_navigationResponse_didBecomeDownload_(self, _web_view, _response, download):
        download.setDelegate_(self)

    def download_decideDestinationUsingResponse_suggestedFilename_completionHandler_(
        self, _download, _response, suggested_filename, completion_handler
    ):
        panel = NSSavePanel.alloc().init()
        if panel is None:
            LOGGER.error("Could not create the native save panel")
            completion_handler(None)
            return
        panel.setNameFieldStringValue_(suggested_filename or "AudioEnhancerMAX export")
        if panel.runModal() == NSModalResponseOK:
            completion_handler(panel.URL())
        else:
            completion_handler(None)

    def download_didFailWithError_resumeData_(self, _download, error, _resume_data):
        LOGGER.error("WebKit download failed: %s", error)

    def webView_runOpenPanelWithParameters_initiatedByFrame_completionHandler_(
        self, web_view, parameters, frame, completion_handler
    ):
        directories = parameters.allowsDirectories()
        multiple = parameters.allowsMultipleSelection()
        url = frame.request().URL() if frame.isMainFrame() else None
        if web_view != self.web_view or not url or not self.frontend_url:
            self._open_file_panel(directories, multiple, False, completion_handler)
            return

        current = urlparse(str(url.absoluteString()))
        expected = urlparse(self.frontend_url)
        if not _is_local_url(str(url.absoluteString())) or (
            current.scheme, current.netloc, current.path
        ) != (expected.scheme, expected.netloc, expected.path):
            self._open_file_panel(directories, multiple, False, completion_handler)
            return

        # WKOpenPanelParameters exposes selection flags, but no public
        # property for the DOM input's accept list or identifier.
        def present(intent, error):
            self._open_file_panel(
                directories, multiple, str(intent) if error is None and intent else False, completion_handler
            )

        try:
            web_view.evaluateJavaScript_inFrame_inContentWorld_completionHandler_(
                "window.takeWorkspaceFilePickerIntent?.() ?? false",
                frame, WKContentWorld.worldWithName_(WORKSPACE_PICKER_WORLD), present,
            )
        except Exception:
            LOGGER.exception("Could not identify the WebKit file input")
            completion_handler(None)

    def _open_file_panel(self, directories, multiple, workspace, completion_handler):
        if self._terminating or self._open_panel is not None:
            completion_handler(None)
            return
        replied = False
        extensions = {"studio": STUDIO_MEDIA_EXTENSIONS, "bundle": {".zip"}}.get(workspace, ALLOWED_EXTENSIONS)

        def finish(result):
            nonlocal replied
            if replied:
                return
            replied = True
            selected = None
            try:
                if result == NSModalResponseOK:
                    urls = panel.URLs()
                    if urls and (not workspace or all(_workspace_file_url(url, extensions) for url in urls)):
                        selected = urls
            except Exception:
                LOGGER.exception("Could not read the native open-panel selection")
            finally:
                self._open_panel = None
            completion_handler(selected)

        try:
            panel = NSOpenPanel.alloc().init()
            if panel is None:
                raise RuntimeError("AppKit did not create the open panel")
            panel.setCanChooseFiles_(True)
            panel.setCanChooseDirectories_(directories and not workspace)
            panel.setAllowsMultipleSelection_(multiple)
            file_filter = None
            if workspace:
                panel.setAllowedFileTypes_(sorted(extension[1:] for extension in extensions))
                panel.setAllowsOtherFileTypes_(False)
                file_filter = WorkspaceFilePanelDelegate.alloc().init()
                file_filter.extensions = extensions
                panel.setDelegate_(file_filter)
            self._open_panel = (panel, file_filter)
            if self.window is None:
                finish(panel.runModal())
            else:
                # WebKit is already handling a UI callback. Keep its owner,
                # delegate and completion alive without nesting a modal loop.
                panel.beginSheetModalForWindow_completionHandler_(self.window, finish)
        except Exception:
            LOGGER.exception("Could not present the native open panel")
            finish(None)

    def webView_runJavaScriptAlertPanelWithMessage_initiatedByFrame_completionHandler_(
        self, _web_view, message, _frame, completion_handler
    ):
        alert = NSAlert.alloc().init()
        alert.setMessageText_(self.app_name)
        alert.setInformativeText_(message)
        alert.addButtonWithTitle_("OK")
        alert.runModal()
        completion_handler()

    def webView_runJavaScriptConfirmPanelWithMessage_initiatedByFrame_completionHandler_(
        self, _web_view, message, _frame, completion_handler
    ):
        alert = NSAlert.alloc().init()
        alert.setMessageText_(self.app_name)
        alert.setInformativeText_(message)
        alert.addButtonWithTitle_("OK")
        alert.addButtonWithTitle_("Cancel")
        completion_handler(alert.runModal() == NSAlertFirstButtonReturn)

    def webView_runJavaScriptTextInputPanelWithPrompt_defaultText_initiatedByFrame_completionHandler_(
        self, _web_view, prompt, default_text, _frame, completion_handler
    ):
        alert = NSAlert.alloc().init()
        alert.setMessageText_(self.app_name)
        alert.setInformativeText_(prompt)
        field = NSTextField.alloc().initWithFrame_(NSMakeRect(0.0, 0.0, 320.0, 24.0))
        field.setStringValue_(default_text or "")
        alert.setAccessoryView_(field)
        alert.addButtonWithTitle_("OK")
        alert.addButtonWithTitle_("Cancel")
        result = alert.runModal()
        completion_handler(field.stringValue() if result == NSAlertFirstButtonReturn else None)

    def webView_createWebViewWithConfiguration_forNavigationAction_windowFeatures_(
        self, _web_view, _configuration, navigation_action, _window_features
    ):
        request_url = navigation_action.request().URL()
        value = request_url.absoluteString() if request_url is not None else ""
        if request_url is not None and _is_local_url(value):
            self.web_view.loadRequest_(navigation_action.request())
        elif request_url is not None:
            NSWorkspace.sharedWorkspace().openURL_(request_url)
        return None


def run_native_application(
    *,
    app_name: str,
    app_version: str,
    build_number: str,
    distribution: str,
    frontend_url: str,
    health_check,
    server,
    server_thread: threading.Thread,
    shutdown_callback,
) -> None:
    """Run the native AppKit event loop until the user quits the application."""
    application = NSApplication.sharedApplication()
    delegate = NativeAppDelegate.alloc().init()
    delegate.app_name = app_name
    delegate.app_version = app_version
    delegate.build_number = build_number
    delegate.distribution = distribution
    delegate.frontend_url = frontend_url
    delegate.health_check = health_check
    delegate.server = server
    delegate.server_thread = server_thread
    delegate.shutdown_callback = shutdown_callback
    application.setDelegate_(delegate)
    application.run()


def activate_existing_application(bundle_identifier: str) -> bool:
    """Bring the existing application instance to the foreground."""
    running_application = objc.lookUpClass("NSRunningApplication")
    instances = running_application.runningApplicationsWithBundleIdentifier_(bundle_identifier)
    for instance in instances:
        if instance.processIdentifier() != os.getpid():
            return bool(instance.activateWithOptions_(1 << 1))
    return False
