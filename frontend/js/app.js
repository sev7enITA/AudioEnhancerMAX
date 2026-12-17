/**
 * AudioEnhancerMAX by Fd - Main Application JavaScript
 * Handles all UI interactions, API calls, and state management.
 */
// ==========================================================
// State
// ==========================================================

const state = {
    fileId: null,
    fileName: null,
    duration: 0,
    sampleRate: 0,
    isImporting: false,
    sourceRequestId: 0,
    isProcessing: false,
    hasProcessed: false,
    processedUrl: null,
    cloneVoiceFileId: null,
    voiceProfiles: [],
    voiceCloneAdapter: null,
    ttsEngines: undefined,
    batchFiles: [],
    smartSuggestions: null,
    smartProfile: 'balanced',
    processingReportUrl: null,
    speechEdl: null,
    transcriptSelection: [],
    outputProfiles: [],
    outputProfileBase: null,
    runtimePrivacy: null,
    currentReport: null,
    processedVersion: 'processed',
    processedRevision: null,
    resultRequestId: 0,
    deliveryFormat: 'wav',
    wsConnection: null,
    wavesurferOriginal: null,
    wavesurferProcessed: null,
    currentWaveform: 'original',
    abMode: false,
    complianceTargets: [],
    deliveryCompliance: null,
    complianceTargetId: 'podcast',
    complianceRequestId: 0,
    blindAB: null,
    workspacePresets: [],
    workspacePreset: null,
    workspaceRun: { phase: 'ready' },
    renderedRecipe: null,
};

const options = {
    remove_noise: false,
    noise_reduction_strength: 0.7,
    remove_long_silences: false,
    silence_threshold_db: -40,
    min_silence_duration_ms: 1000,
    mute_segments: false,
    remove_mouth_sounds: false,
    mouth_sound_sensitivity: 0.5,
    eliminate_hesitations: false,
    remove_stuttering: false,
    remove_filler_words: false,
    custom_filler_words: null,
    remove_breaths: false,
    breath_reduction_strength: 0.8,
    studio_sound: false,
    auto_eq: false,
    normalize: false,
    target_loudness_lufs: -16.0,
    keep_music: false,
    wind_noise_remover: false,
    buzzing_noise_remover: false,
    buzz_frequency_hz: 50,
    static_noise_remover: false,
    reverb_echo_remover: false,
    frequency_restoration: false,
    target_sample_rate: 48000,
    smart_mode: false,
    output_format: 'wav',
    output_profile: null,
    output_profile_overrides: {},
};
const defaultProcessingOptions = Object.freeze({...options});

const ICON_BASE = '/static/img/icons';
let reportReturnFocus = null;
function svgIcon(name, cls = 'icon-img inline-icon', alt = '') {
    const safeName = String(name || 'info').replace(/[^a-z0-9-]/gi, '');
    const safeCls = String(cls || 'icon-img inline-icon').replace(/[^a-z0-9_ -]/gi, '');
    const safeAlt = String(alt || '').replace(/&/g, '&amp;').replace(/"/g, '&quot;').replace(/</g, '&lt;');
    return `<img class="${safeCls}" src="${ICON_BASE}/${safeName}.svg" alt="${safeAlt}" aria-hidden="${safeAlt ? 'false' : 'true'}">`;
}
function buttonIcon(name) { return svgIcon(name, 'icon-img btn-icon-svg'); }


// ==========================================================
// Initialization
// ==========================================================

document.addEventListener('DOMContentLoaded', () => {
    initUploadZone();
    initBatchUpload();
    void initCapabilities();
    void initPreflight();
    initVoicePackSetup();
    void checkSystemHealth();
    void loadPresets();
    initSettingsPanel();
    void loadOutputProfiles();
    Promise.allSettled([loadRuntimePrivacySettings(), loadVoiceProfiles()]).then(loadTTSEngines)
        .catch(error => console.error("Could not initialize voice engines", error));
    void initAboutPanel();
    initReviewDeck();
    if (typeof initMusicAssistant === 'function') initMusicAssistant();
});

let systemCapabilities = null;

async function initCapabilities() {
    try {
        const response = await fetch('/api/system/capabilities', { cache: 'no-store' });
        if (!response.ok) return;
        systemCapabilities = await response.json();

        if (!systemCapabilities.demucs_music_separation) {
            const musicFeature = document.getElementById('feat-music');
            if (musicFeature) musicFeature.remove();
            options.keep_music = false;
        }
        if (!systemCapabilities.neural_denoise) {
            const noiseDescription = document.querySelector('#feat-remove-noise .feature-desc');
            if (noiseDescription) noiseDescription.textContent = 'Spectral background noise reduction';
        }
        if (systemCapabilities.non_destructive_speech_editor) {
            ['feat-filler-words', 'feat-breaths', 'feat-mouth-sounds', 'feat-hesitations', 'feat-stuttering'].forEach(id => {
                const legacyFeature = document.getElementById(id);
                if (legacyFeature) legacyFeature.remove();
            });
            options.remove_filler_words = false;
            options.remove_breaths = false;
            options.remove_mouth_sounds = false;
            options.eliminate_hesitations = false;
            options.remove_stuttering = false;
        }
        if (!systemCapabilities.neural_diarization) {
            const diarizationDescription = document.querySelector('#diarize-panel > .card > p.text-muted');
            if (diarizationDescription) {
                diarizationDescription.textContent = 'Approximate local speaker-change detection. Neural diarization is not packaged in this build.';
            }
        }
        const whisperSelect = document.getElementById('setting-whisper-model');
        if (whisperSelect && systemCapabilities.transcription_bundled) {
            whisperSelect.value = 'medium';
            whisperSelect.disabled = true;
        }
    } catch (_) {
        // The backend remains authoritative if this optional UI profile cannot load.
    }
}

let preflightReport = null;

async function initPreflight(forceOpen = false) {
    const settingsStatus = document.getElementById('settings-readiness-status');
    try {
        const response = await fetch('/api/system/preflight', { cache: 'no-store' });
        if (!response.ok) throw new Error('Readiness check failed');
        preflightReport = await response.json();
        renderPreflight(preflightReport);
        if (forceOpen || preflightReport.show_on_launch) {
            document.getElementById('preflight-overlay').classList.add('visible');
        }
    } catch (error) {
        if (settingsStatus) settingsStatus.textContent = 'Check unavailable';
        if (forceOpen) showToast('error', error.message);
    }
}

function renderPreflight(report) {
    const overlay = document.getElementById('preflight-overlay');
    const list = document.getElementById('preflight-checks');
    const status = document.getElementById('preflight-status');
    const summary = document.getElementById('preflight-summary');
    const continueButton = document.getElementById('preflight-continue');
    const settingsStatus = document.getElementById('settings-readiness-status');
    if (!overlay || !list || !status || !summary || !continueButton) return;

    const statusLabels = {
        ready: 'Ready',
        degraded: 'Ready with optional limits',
        blocked: 'Action required',
    };
    status.className = `preflight-status ${report.status}`;
    status.textContent = statusLabels[report.status] || 'Unknown';
    summary.textContent = `${report.summary.passed} passed, ${report.summary.warnings} optional notices, ${report.summary.blocked} blocking issues`;
    if (settingsStatus) settingsStatus.textContent = statusLabels[report.status] || 'Unknown';

    list.innerHTML = report.checks.map((item) => {
        const icon = item.status === 'pass' ? 'check' : item.status === 'blocked' ? 'cross' : 'warning';
        const resolution = item.resolution
            ? `<div class="preflight-resolution">${escapeHtml(String(item.resolution))}</div>`
            : '';
        return `
            <div class="preflight-check ${item.status}">
                ${svgIcon(icon, 'preflight-check-icon')}
                <div class="preflight-check-copy">
                    <div class="preflight-check-heading">
                        <strong>${escapeHtml(String(item.label))}</strong>
                        <span>${item.required ? 'Required' : 'Optional'}</span>
                    </div>
                    <div class="preflight-detail">${escapeHtml(String(item.detail))}</div>
                    ${resolution}
                </div>
            </div>`;
    }).join('');

    continueButton.disabled = !report.can_continue;
    continueButton.textContent = report.can_continue ? 'Configure and continue' : 'Cannot continue';
}

function openSystemReadiness() {
    void initPreflight(true);
}

function initVoicePackSetup() {
    const template = document.getElementById('voice-pack-template');
    const panels = [...document.querySelectorAll('[data-voice-pack]')];
    let installing = false;

    function render(pack) {
        const active = pack.state === 'installing';
        const ready = pack.state === 'ready';
        const unsupported = pack.state === 'unsupported';
        for (const panel of panels) {
            const status = panel.querySelector('[data-voice-pack-status]');
            const progress = panel.querySelector('[data-voice-pack-progress]');
            panel.hidden = ready;
            panel.querySelector('[data-voice-pack-actions]').hidden = active || unsupported;
            progress.hidden = !active;
            if (active && pack.completed < pack.total) {
                progress.max = pack.total;
                progress.value = pack.completed;
            } else {
                progress.removeAttribute('value');
            }
            const gb = (pack.download_bytes / 1e9).toFixed(1);
            status.textContent = active ? 'Verifying and installing the local voice components. Keep AudioEnhancerMAX open.'
                : (pack.detail || `The optional ${gb} GB download requests public components only.`);
        }
        if (ready && installing) {
            document.getElementById('tts-voice').value = '';
            void loadTTSEngines();
            void initPreflight();
            showToast('success', 'English and Italian expressive voices are ready.');
        }
        installing = active;
    }

    async function refresh() {
        try {
            const response = await fetch('/api/tts/voice-pack', {cache: 'no-store'});
            if (!response.ok) throw new Error();
            const pack = await response.json();
            render(pack);
            if (pack.state === 'installing') window.setTimeout(refresh, 1400);
        } catch (_) {
            if (installing) window.setTimeout(refresh, 2800);
        }
    }

    async function start(mode, folder) {
        try {
            const response = await fetch('/api/tts/voice-pack', {
                method: 'POST',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({mode, folder}),
            });
            const pack = await response.json();
            if (!response.ok) throw new Error(pack.detail || 'Could not start voice setup.');
            render(pack);
            if (pack.state === 'installing') window.setTimeout(refresh, 1400);
        } catch (error) {
            showToast('error', error.message);
        }
    }

    for (const panel of panels) {
        panel.append(template.content.cloneNode(true));
        panel.querySelector('[data-voice-pack-download]').onclick = () => start('download');
        const form = panel.querySelector('form');
        form.onsubmit = event => {
            event.preventDefault();
            void start('offline', form.querySelector('input').value.trim());
        };
    }
    void refresh();
}

async function configurePreflight() {
    const continueButton = document.getElementById('preflight-continue');
    continueButton.disabled = true;
    continueButton.textContent = 'Configuring...';
    try {
        const response = await fetch('/api/system/preflight/configure', { method: 'POST' });
        const report = await response.json();
        preflightReport = report;
        renderPreflight(report);
        if (!response.ok || !report.can_continue) {
            throw new Error('A required system check is blocking startup');
        }
        document.getElementById('preflight-overlay').classList.remove('visible');
        showToast('success', 'Local application storage is configured');
    } catch (error) {
        showToast('error', error.message);
    }
}

function mpsAvailability(available) {
    if (typeof available !== 'boolean') return 'Unknown';
    return available ? 'Available' : 'Unavailable';
}

async function checkSystemHealth() {
    const localModel = document.getElementById('local-model-status');
    try {
        const res = await fetch('/api/health');
        if (!res.ok) throw new Error('Health check unavailable');
        const data = await res.json();

        if (data.version && data.build) {
            const version = `v${data.version}`;
            const label = data.release_label || data.release_channel;
            const headerRelease = document.querySelector('[data-app-version]');
            if (headerRelease) {
                headerRelease.textContent = [version, `build ${data.build}`, label].filter(Boolean).join(' · ');
            }
            const aboutRelease = document.getElementById('about-release-identity');
            if (aboutRelease) {
                aboutRelease.textContent = [version, `build ${data.build}`, label].filter(Boolean).join(' · ');
                aboutRelease.hidden = false;
            }
        }

        const compute = document.getElementById('compute-label');
        compute.textContent = data.mps_available === true ? 'MPS available' : 'Local runtime';
        compute.title = 'PyTorch Metal (MPS) availability. Processing engines select their own backend.';

        const chip = document.getElementById('connection-mac-chip');
        const runtime = document.getElementById('connection-mac-runtime');
        if (chip) chip.textContent = data.system?.chip || 'Chip not identified';
        if (runtime) runtime.textContent = mpsAvailability(data.mps_available);

        const ollamaStatus = data.ollama_status;
        const ollamaModel = data.ollama_model || data.gemma_model;
        if (localModel) {
            const status = {
                available: `Model installed: ${ollamaModel}. Enable local Ollama assistance in Privacy & Offline to use it.`,
                not_running: 'Ollama is not running on this Mac.',
                model_missing: 'Ollama is running. Download a compatible local Gemma model to use writing suggestions.',
            };
            const message = status[ollamaStatus] || 'Could not check the local model.';
            if (localModel.textContent !== message) localModel.textContent = message;
        }
    } catch (e) {
        if (localModel) localModel.textContent = 'Could not check the local model.';
    }
}

// ==========================================================
// Navigation
// ==========================================================

function switchPanel(panelId, navItem) {
    const nextPanel = panelId === 'speech-editor-panel' ? 'upload-panel' : panelId;
    const target = document.getElementById(nextPanel);
    if (!target) return;
    const changed = !target.classList.contains('active');
    document.querySelectorAll('.panel').forEach(p => p.classList.remove('active'));
    document.querySelectorAll('.sidebar-nav-item').forEach(n => {
        n.classList.remove('active');
        n.removeAttribute('aria-current');
    });
    target.classList.add('active');
    if (nextPanel !== 'review-desk-panel') {
        document.getElementById('review-desk-frame')?.contentDocument?.getElementById('listener')?.pause();
    }
    navItem = navItem || document.querySelector(`[data-panel="${nextPanel}"]`);
    if (navItem) {
        navItem.classList.add('active');
        navItem.setAttribute('aria-current', 'page');
    }
    if (panelId === 'speech-editor-panel') window.aemWorkspace?.selectStage('review');
    document.dispatchEvent(new CustomEvent('aem:panel', {detail:{panel:nextPanel, navItem, changed}}));
}

function switchTab(tabId, tabBtn) {
    // Find parent card
    const parent = tabBtn.closest('.card');
    parent.querySelectorAll('.tab-content').forEach(tc => tc.classList.remove('active'));
    parent.querySelectorAll('.tab-btn').forEach(tb => tb.classList.remove('active'));

    document.getElementById(tabId).classList.add('active');
    tabBtn.classList.add('active');
}

// ==========================================================
// File Upload
// ==========================================================

function initUploadZone() {
    const zone = document.getElementById('upload-zone');
    const input = document.getElementById('file-input');

    zone.addEventListener('click', () => input.click());
    document.getElementById('open-another-source').addEventListener('click', () => input.click());
    document.getElementById('stt-open-audio').addEventListener('click', () => input.click());

    zone.addEventListener('dragover', (e) => {
        if (!e.dataTransfer.types.includes('Files')) return;
        e.preventDefault();
        e.dataTransfer.dropEffect = zone.disabled ? 'none' : 'copy';
        zone.classList.toggle('drag-over', !zone.disabled);
    });

    zone.addEventListener('dragleave', () => {
        zone.classList.remove('drag-over');
    });

    zone.addEventListener('drop', (e) => {
        e.preventDefault();
        zone.classList.remove('drag-over');
        const files = e.dataTransfer.files;
        if (files.length === 1) void uploadFile(files[0]);
        if (files.length > 1) showToast('warning', 'Drop one file at a time');
    });

    input.addEventListener('change', (e) => {
        const [file] = e.target.files;
        e.target.value = '';
        if (file) void uploadFile(file);
    });
}

async function uploadFile(file) {
    if (state.isProcessing || state.isImporting) {
        showToast('warning', 'Wait for the current operation before replacing the source');
        return;
    }
    const uploadRequestId = ++state.sourceRequestId;
    state.isImporting = true;
    clearWorkspaceProgress();
    showLoading(`Importing original: ${file.name}`);
    updateProcessButton();
    window.aemWorkspace?.refreshSession();

    const formData = new FormData();
    formData.append('file', file);

    try {
        const res = await fetch('/api/upload', { method: 'POST', body: formData });
        if (!res.ok) {
            const err = await res.json();
            throw new Error(err.detail || 'Upload failed');
        }

        const data = await res.json();
        if (uploadRequestId !== state.sourceRequestId) return;
        showImportedAudio(data);
    } catch (error) {
        if (uploadRequestId === state.sourceRequestId) showToast('error', error.message);
    } finally {
        if (uploadRequestId === state.sourceRequestId) {
            state.isImporting = false;
            hideLoading();
            updateProcessButton();
            window.aemWorkspace?.refreshSession();
        }
    }
}

function showImportedAudio(data) {
    clearWorkspaceProgress();
    clearWorkspaceNotice();
    invalidateProcessedResult();
    if (state.wavesurferOriginal) {
        state.wavesurferOriginal.destroy();
        state.wavesurferOriginal = null;
    }
    state.fileId = data.file_id;
    state.fileName = data.filename;
    state.duration = data.duration_seconds;
    state.sampleRate = data.sample_rate;
    state.speechEdl = null;
    state.smartSuggestions = null;
    state.workspaceRun = { phase: 'ready' };
    document.getElementById('file-info-bar').classList.add('visible');
    document.getElementById('file-name').textContent = data.filename;
    document.getElementById('file-duration').textContent = formatDuration(data.duration_seconds);
    document.getElementById('file-samplerate').textContent = data.sample_rate + ' Hz';
    document.getElementById('file-format').textContent = data.format.toUpperCase();
    document.getElementById('file-size').textContent = formatFileSize(data.size_bytes);
    initWaveform(data.audio_url).catch(error => {
        if (state.fileId === data.file_id) showToast("error", error.message);
    });

    for (const id of [
        'btn-transcribe', 'btn-speech-editor-analyze',
        'btn-diarize', 'btn-smart-analyze', 'btn-watermark', 'btn-detect-watermark',
    ]) {
        document.getElementById(id).disabled = false;
    }
    updateProcessButton();
    document.querySelectorAll('.requires-file-notice').forEach(element => element.style.display = 'none');
    document.getElementById('upload-zone').style.display = 'none';
    setReviewWorkflowStage('process');
    window.aemWorkspace?.sourceOpened(data);
}

function openCompanionImport(data) {
    if (state.isProcessing || state.isImporting) {
        showToast('warning', 'Wait for the current operation before opening another source');
        return false;
    }
    state.sourceRequestId++;
    showImportedAudio(data);
    switchPanel('upload-panel', document.querySelector('[data-panel="upload-panel"]'));
    return true;
}

function removeFile() {
    if (state.isProcessing || state.isImporting) return;
    state.sourceRequestId++;
    clearWorkspaceProgress();
    clearWorkspaceNotice();
    invalidateProcessedResult();
    state.fileId = null;
    state.fileName = null;
    state.duration = 0;
    state.sampleRate = 0;
    state.workspaceRun = { phase: 'ready' };
    state.hasProcessed = false;
    state.processedUrl = null;
    state.smartSuggestions = null;
    state.processingReportUrl = null;
    state.speechEdl = null;
    state.processedVersion = 'processed';
    resetReviewDeck();

    // Destroy waveforms
    if (state.wavesurferOriginal) {
        state.wavesurferOriginal.destroy();
        state.wavesurferOriginal = null;
    }
    if (state.wavesurferProcessed) {
        state.wavesurferProcessed.destroy();
        state.wavesurferProcessed = null;
    }

    document.getElementById('file-info-bar').classList.remove('visible');
    document.getElementById('waveform-container').classList.remove('visible');
    document.getElementById('upload-zone').style.display = '';
    document.getElementById('download-bar').classList.remove('visible');
    document.getElementById('smart-mode-banner').classList.remove('visible');
    const speechResults = document.getElementById('speech-editor-results');
    if (speechResults) speechResults.style.display = 'none';
    const reportButton = document.getElementById('btn-quality-report');
    if (reportButton) reportButton.style.display = 'none';

    // Disable buttons
    document.getElementById('btn-process').disabled = true;
    document.getElementById('btn-transcribe').disabled = true;
    document.getElementById('btn-speech-editor-analyze').disabled = true;
    document.getElementById('btn-diarize').disabled = true;
    document.getElementById('btn-smart-analyze').disabled = true;
    document.getElementById('btn-watermark').disabled = true;
    document.getElementById('btn-detect-watermark').disabled = true;

    // Show "upload first" notices again
    document.querySelectorAll('.requires-file-notice').forEach(el => el.style.display = '');
    window.aemWorkspace?.sourceClosed();
}

// ==========================================================
// Waveform (WaveSurfer.js)
// ==========================================================

async function initWaveform(audioUrl) {
    const container = document.getElementById('waveform-container');
    container.classList.add('visible');

    const fileId = state.fileId;
    const WaveSurfer = (await import('/static/vendor/wavesurfer/wavesurfer.esm.js')).default;
    if (fileId !== state.fileId) return;

    // Destroy existing
    if (state.wavesurferOriginal) state.wavesurferOriginal.destroy();

    state.wavesurferOriginal = WaveSurfer.create({
        container: '#waveform-original',
        waveColor: '#81969f',
        progressColor: '#ccdee3',
        cursorColor: '#efc98a',
        barWidth: 1,
        barGap: 1,
        barRadius: 2,
        height: 180,
        normalize: true,
        url: audioUrl,
        backend: 'WebAudio',
    });

    showWaveform('original');
    window.aemWorkspace?.attachWaveform('original', state.wavesurferOriginal);
}

async function initProcessedWaveform(audioUrl) {
    const revision = state.processedRevision;
    const WaveSurfer = (await import('/static/vendor/wavesurfer/wavesurfer.esm.js')).default;
    if (revision !== state.processedRevision) return;

    if (state.wavesurferProcessed) state.wavesurferProcessed.destroy();

    state.wavesurferProcessed = WaveSurfer.create({
        container: '#waveform-processed',
        waveColor: '#4aa6b3',
        progressColor: '#78e6eb',
        cursorColor: '#efc98a',
        barWidth: 1,
        barGap: 1,
        barRadius: 2,
        height: 180,
        normalize: true,
        url: audioUrl,
        backend: 'WebAudio',
    });
    window.aemWorkspace?.attachWaveform('processed', state.wavesurferProcessed);
}

function showWaveform(which) {
    const origEl = document.getElementById('waveform-original');
    const procEl = document.getElementById('waveform-processed');
    const btnOrig = document.getElementById('btn-show-original');
    const btnProc = document.getElementById('btn-show-processed');

    if (which === 'original') {
        origEl.style.display = '';
        procEl.style.display = 'none';
        btnOrig.classList.add('active');
        btnProc.classList.remove('active');
        state.currentWaveform = 'original';
    } else {
        origEl.style.display = 'none';
        procEl.style.display = '';
        btnOrig.classList.remove('active');
        btnProc.classList.add('active');
        state.currentWaveform = 'processed';
    }
    btnOrig.setAttribute('aria-pressed', String(which === 'original'));
    btnProc.setAttribute('aria-pressed', String(which === 'processed'));
    window.aemWorkspace?.refreshTransport();
}

function togglePlayback() {
    const ws = state.currentWaveform === 'processed' && state.wavesurferProcessed
        ? state.wavesurferProcessed : state.wavesurferOriginal;
    if (ws) ws.playPause()?.catch(() => showToast('warning', 'Unable to play this audio'));
}

function stopPlayback() {
    if (state.wavesurferOriginal) state.wavesurferOriginal.stop();
    if (state.wavesurferProcessed) state.wavesurferProcessed.stop();
}

function zoomIn() {
    const ws = state.currentWaveform === 'processed' ? state.wavesurferProcessed : state.wavesurferOriginal;
    if (ws) {
        const cur = ws.options.minPxPerSec || 50;
        ws.zoom(cur * 1.5);
    }
}

function zoomOut() {
    const ws = state.currentWaveform === 'processed' ? state.wavesurferProcessed : state.wavesurferOriginal;
    if (ws) {
        const cur = ws.options.minPxPerSec || 50;
        ws.zoom(Math.max(1, cur / 1.5));
    }
}

// ==========================================================
// Feature Toggles & Options
// ==========================================================

function toggleFeature(checkbox) {
    const option = checkbox.dataset.option;
    options[option] = checkbox.checked;

    const item = checkbox.closest('.feature-item');
    if (checkbox.checked) {
        item.classList.add('enabled');
    } else {
        item.classList.remove('enabled');
    }

    syncOutputProfileOverrides();
    updateProcessButton();
}

function updateSliderValue(slider, unit = '%') {
    const val = slider.value;
    const display = slider.nextElementSibling;
    const option = slider.dataset.option;

    if (unit === 'dB') {
        display.textContent = '-' + val + 'dB';
        options[option] = -Number.parseFloat(val);
    } else if (unit === 'Hz') {
        display.textContent = val + ' Hz';
        options[option] = Number.parseFloat(val);
    } else if (unit === 'LUFS') {
        display.textContent = val + ' LUFS';
        options[option] = Number.parseFloat(val);
    } else {
        display.textContent = val + '%';
        options[option] = Number.parseFloat(val) / 100;
    }
    syncOutputProfileOverrides();
    window.aemWorkspace?.refreshRecipe();
}

function updateOptions() {
    document.querySelectorAll('select[data-option]').forEach(sel => {
        const option = sel.dataset.option;
        const val = sel.value;
        options[option] = Number.isNaN(Number(val)) ? val : Number.parseInt(val, 10);
    });
    syncOutputProfileOverrides();
    updateProcessButton();
}

function workspaceProcessingOptions() {
    return {...options, watermark_identifier: document.getElementById('opt-watermark-identifier')?.value?.trim() || null};
}

function hasProcessingChoices(selected) {
    return Boolean(selected.output_profile || selected.watermark_identifier ||
        Object.keys(FILTER_BENCHMARKS).some(key => selected[key] === true));
}

function workspaceSelectedRecipe(selected = workspaceProcessingOptions()) {
    const signature = JSON.stringify(selected);
    const preset = state.workspacePreset;
    const label = preset
        ? (preset.signature === signature ? preset.name : `${preset.name} · adjusted`)
        : hasProcessingChoices(selected) ? 'Custom settings' : 'No processing preset';
    return { label, signature };
}

function updateProcessButton() {
    const hasFile = !!state.fileId;
    const hasOptions = hasProcessingChoices(workspaceProcessingOptions());
    const btn = document.getElementById('btn-process');
    btn.disabled = !hasFile || !hasOptions || state.isImporting || state.isProcessing;
    window.aemWorkspace?.refreshRecipe();
    if (state.isProcessing) {
        btn.textContent = 'Processing audio…';
        return;
    }

    // Show estimated time on the button when filters are selected
    if (hasFile && hasOptions) {
        const audioDur = getAudioDuration();
        const estimate = estimateFilterSetETA(options, audioDur);
        if (estimate.totalSeconds > 0) {
            btn.innerHTML = `${buttonIcon('workspace-clean')}Process audio <span class="btn-eta-badge" title="Reference estimate">${formatETA(estimate.totalSeconds)}</span>`;
        } else {
            btn.innerHTML = `${buttonIcon('workspace-clean')}Process audio`;
        }
    } else {
        btn.innerHTML = `${buttonIcon('workspace-clean')}Process audio`;
    }
}

async function loadOutputProfiles() {
    try {
        const response = await fetch('/api/output-profiles', { cache: 'no-store' });
        if (!response.ok) return;
        const data = await response.json();
        state.outputProfiles = data.profiles || [];
        const select = document.getElementById('output-profile-select');
        if (!select) return;
        select.innerHTML = '<option value="">Custom settings</option>' + state.outputProfiles.map(profile =>
            `<option value="${escapeHtml(profile.id)}">${escapeHtml(profile.label)}</option>`
        ).join('');
    } catch (error) {
        console.warn('Output profiles unavailable:', error);
    }
}

function applyOutputProfile(profileId) {
    const profile = state.outputProfiles.find(item => item.id === profileId);
    const description = document.getElementById('output-profile-description');
    if (!profile) {
        options.output_profile = null;
        options.output_profile_overrides = {};
        state.outputProfileBase = null;
        if (description) description.textContent = 'Custom controls are active; values will be recorded in the report.';
        updateProcessButton();
        return;
    }
    options.output_profile = null;
    state.outputProfileBase = null;
    setOptionsFromPreset(profile.values);
    options.output_profile = profile.id;
    state.outputProfileBase = Object.fromEntries(
        ['output_format', 'normalize', 'target_loudness_lufs'].map(key => [key, options[key]])
    );
    options.output_profile_overrides = {};
    if (description) description.textContent = profile.description;
    updateProcessButton();
}

function syncOutputProfileOverrides() {
    if (!options.output_profile || !state.outputProfileBase) return;
    const overrides = {};
    ['output_format', 'normalize', 'target_loudness_lufs'].forEach(key => {
        if (options[key] !== state.outputProfileBase[key]) {
            overrides[key] = options[key];
        }
    });
    options.output_profile_overrides = overrides;
    const description = document.getElementById('output-profile-description');
    const profile = state.outputProfiles.find(item => item.id === options.output_profile);
    if (description && profile) {
        const count = Object.keys(overrides).length;
        description.textContent = count ? `${profile.description} ${count} manual override(s) will be recorded.` : profile.description;
    }
}

function setOptionsFromPreset(presetOptions, { notify = true } = {}) {
    Object.keys(presetOptions).forEach(key => {
        if (key in options) {
            options[key] = presetOptions[key];
        }
    });

    // Update UI toggles
    document.querySelectorAll('input[type="checkbox"][data-option]').forEach(cb => {
        const opt = cb.dataset.option;
        if (opt in presetOptions) {
            cb.checked = presetOptions[opt];
            const item = cb.closest('.feature-item');
            if (item) {
                if (cb.checked) item.classList.add('enabled');
                else item.classList.remove('enabled');
            }
        }
    });

    // Update sliders
    document.querySelectorAll('input[type="range"][data-option]').forEach(slider => {
        const opt = slider.dataset.option;
        if (opt in presetOptions) {
            let val = presetOptions[opt];
            if (opt === 'silence_threshold_db') val = Math.abs(val);
            else if (opt.includes('strength') || opt === 'mouth_sound_sensitivity') val = val * 100;
            slider.value = val;
            slider.dispatchEvent(new Event('input'));
        }
    });

    // Update selects
    document.querySelectorAll('select[data-option]').forEach(sel => {
        const opt = sel.dataset.option;
        if (opt in presetOptions) {
            sel.value = presetOptions[opt];
        }
    });

    updateProcessButton();
    if (notify) showToast('info', 'Settings selected for the next run.');
}

function selectWorkspacePreset(preset) {
    if (!preset || state.isProcessing || state.isImporting) return;
    state.outputProfileBase = null;
    setOptionsFromPreset({...defaultProcessingOptions, ...preset.options}, { notify: false });
    const delivery = document.getElementById('output-profile-select');
    if (delivery) delivery.value = options.output_profile || '';
    const description = document.getElementById('output-profile-description');
    const profile = state.outputProfiles.find(item => item.id === options.output_profile);
    if (description) description.textContent = profile?.description || 'Custom controls are active; values will be recorded in the report.';
    if (profile) {
        state.outputProfileBase = Object.fromEntries(
            ['output_format', 'normalize', 'target_loudness_lufs'].map(key => [
                key, options.output_profile_overrides?.[key] === undefined ? options[key] : profile.values[key],
            ])
        );
    }
    state.workspacePreset = {
        id: preset.id, name: preset.name, description: preset.description || '',
        signature: JSON.stringify(workspaceProcessingOptions()),
    };
    updateProcessButton();
}

// ==========================================================
// Activity Tracker + ETA Engine
// ==========================================================

/**
 * Per-filter benchmarks: estimated seconds to process 60 seconds of audio.
 * Reference estimates for the initial display, before observed processing timings.
 * Each filter has: secondsPer60s, firstLoadCost (one-time model init), group.
 * Filters sharing a 'group' (e.g. 'whisper') share the firstLoadCost.
 */
const FILTER_BENCHMARKS = {
    // -- Noise Filters --
    remove_noise:           { secondsPer60s: 8.0,  firstLoadCost: 5,  group: 'deepfilter', label: 'Noise Removal (DeepFilterNet / noisereduce)' },
    wind_noise_remover:     { secondsPer60s: 2.5,  firstLoadCost: 0,  group: 'dsp',        label: 'Wind Noise Removal (Pedalboard HPF)' },
    buzzing_noise_remover:  { secondsPer60s: 0.5,  firstLoadCost: 0,  group: 'dsp',        label: 'Buzzing Removal (notch filters)' },
    static_noise_remover:   { secondsPer60s: 2.5,  firstLoadCost: 0,  group: 'dsp',        label: 'Static Noise Removal (spectral gating)' },
    reverb_echo_remover:    { secondsPer60s: 4.0,  firstLoadCost: 0,  group: 'dsp',        label: 'Reverb/Echo Removal (STFT + median filter)' },
    // -- Speech Cleanup (Whisper-based) --
    remove_filler_words:    { secondsPer60s: 35.0, firstLoadCost: 12, group: 'whisper',    label: 'Filler Words (bundled Whisper Medium)' },
    eliminate_hesitations:  { secondsPer60s: 35.0, firstLoadCost: 12, group: 'whisper',    label: 'Hesitations (bundled Whisper Medium)' },
    remove_stuttering:      { secondsPer60s: 35.0, firstLoadCost: 12, group: 'whisper',    label: 'Stuttering (bundled Whisper Medium)' },
    // -- Speech Cleanup (DSP-based) --
    remove_mouth_sounds:    { secondsPer60s: 2.0,  firstLoadCost: 0,  group: 'dsp',        label: 'Mouth Sounds (spectral flux analysis)' },
    remove_breaths:         { secondsPer60s: 3.0,  firstLoadCost: 0,  group: 'dsp',        label: 'Breath Removal (spectral features)' },
    // -- Silence --
    remove_long_silences:   { secondsPer60s: 1.0,  firstLoadCost: 0,  group: 'dsp',        label: 'Silence Removal (RMS energy analysis)' },
    // -- Enhancement --
    auto_eq:                { secondsPer60s: 0.3,  firstLoadCost: 0,  group: 'dsp',        label: 'AutoEQ (Pedalboard filter chain)' },
    studio_sound:           { secondsPer60s: 0.5,  firstLoadCost: 0,  group: 'dsp',        label: 'Studio Sound (compressor + limiter)' },
    normalize:              { secondsPer60s: 0.3,  firstLoadCost: 0,  group: 'dsp',        label: 'Volume Normalization (EBU R128)' },
    // -- Advanced --
    keep_music:             { secondsPer60s: 25.0, firstLoadCost: 8,  group: 'demucs',     label: 'Keep Music (Demucs neural separation)' },
    frequency_restoration:  { secondsPer60s: 5.0,  firstLoadCost: 0,  group: 'dsp',        label: 'Frequency Restoration (STFT harmonic synthesis)' },
};

/**
 * Non-filter operation benchmarks (transcription, diarization, etc.)
 */
const OPERATION_BENCHMARKS = {
    'Speech-to-Text Transcription':        { rate: 2.5,  base: 12, reason: 'Bundled Whisper Medium model inference' },
    'Smart Mode - Ollama/Gemma Analysis':  { rate: 0.0,  base: 12, reason: 'Local Ollama/Gemma analysis + spectral features' },
    'Speaker Diarization':           { rate: 1.5,  base: 5,  reason: 'Speaker segmentation' },
    'Speech Synthesis (TTS)':              { rate: 0.0,  base: 15, reason: 'XTTS-v2 neural synthesis' },
};

// Historical timing data (auto-updated after each operation)
const etaHistory = {};

// Track which model groups have already been loaded this session
const _loadedGroups = new Set();

const activity = {
    active: false,
    startTime: null,
    timerInterval: null,
    dismissTimer: null,
    currentOperation: '',
    completedSteps: 0,
    totalSteps: 0,
    // ETA state
    lastProgress: 0,
    lastProgressTime: null,
    progressRates: [],      // rolling window of progress/second
    etaSeconds: null,
    etaReason: '',
    etaSource: 'benchmark', // 'benchmark' | 'live' | 'history'
    etaConfidence: 'low',   // 'high' | 'medium' | 'low'
    serverEstimate: null,   // total seconds from backend timing engine
    perStepEstimates: {},   // per-step estimates from backend
    audioDuration: 0,       // duration of uploaded audio in seconds
};

// -- localStorage persistence for timing history --
function _loadTimingHistory() {
    try {
        const raw = localStorage.getItem('audioenhancer_timing_history');
        if (raw) {
            const data = JSON.parse(raw);
            Object.assign(etaHistory, data);
        }
    } catch (e) { /* ignore */ }
}
function _saveTimingHistory() {
    try {
        localStorage.setItem('audioenhancer_timing_history', JSON.stringify(etaHistory));
    } catch (e) { /* ignore */ }
}
_loadTimingHistory();

function getAudioDuration() {
    // Use the duration stored from the upload response
    if (state.duration && state.duration > 0) {
        return state.duration;
    }
    return 60; // default assumption: 1 minute
}

/**
 * Estimate total processing time for a set of filter options.
 * @param {object} filterOptions - The options object with boolean flags per filter
 * @param {number} audioDurationSec - Duration of audio in seconds
 * @returns {{ totalSeconds: number, breakdown: Array, reason: string }}
 */
function estimateFilterSetETA(filterOptions, audioDurationSec) {
    const durationScale = audioDurationSec / 60.0;
    let totalSeconds = 3; // base overhead: file I/O, save
    const breakdown = [];
    const groupsNeeded = new Set();
    const groupCostAdded = new Set();

    // Collect all active filters and their groups
    const activeFilters = [];
    for (const [key, bench] of Object.entries(FILTER_BENCHMARKS)) {
        if (filterOptions[key]) {
            activeFilters.push({ key, bench });
            groupsNeeded.add(bench.group);
        }
    }

    if (activeFilters.length === 0) {
        return { totalSeconds: 0, breakdown: [], reason: 'Nessun filtro selezionato' };
    }

    // Calculate per-filter cost
    for (const { key, bench } of activeFilters) {
        let filterTime = bench.secondsPer60s * durationScale;

        // Add one-time model load cost per group (not per filter)
        if (bench.firstLoadCost > 0 && !groupCostAdded.has(bench.group) && !_loadedGroups.has(bench.group)) {
            filterTime += bench.firstLoadCost;
            groupCostAdded.add(bench.group);
        }

        totalSeconds += filterTime;
        breakdown.push({
            filter: key,
            label: bench.label,
            estimatedSeconds: Math.round(filterTime),
        });
    }

    totalSeconds = Math.max(3, Math.round(totalSeconds));

    // Build reason string
    const heavyFilters = breakdown.filter(b => b.estimatedSeconds >= 10);
    let reason;
    if (heavyFilters.length > 0) {
        const heavyNames = heavyFilters.map(h => h.label.split('(')[0].trim()).join(', ');
        reason = `${activeFilters.length} filtri attivi - più costosi: ${heavyNames} - stima indicativa per ${formatElapsed(Math.round(audioDurationSec))} di audio`;
    } else {
        reason = `${activeFilters.length} filtri DSP leggeri - stima indicativa per ${formatElapsed(Math.round(audioDurationSec))} di audio`;
    }

    return { totalSeconds, breakdown, reason };
}

/**
 * Format seconds as a human-readable ETA string.
 * e.g. 95  to  "~1:35", 8  to  "~8s"
 */
function formatETA(seconds) {
    if (seconds <= 0) return '';
    if (seconds < 60) return `~${seconds}s`;
    return `~${formatElapsed(seconds)}`;
}

function estimateInitialETA(operationName) {
    const audioDur = getAudioDuration();
    activity.audioDuration = audioDur;

    // 1. Check history first (most accurate)
    const hist = etaHistory[operationName];
    if (hist && hist.length >= 2) {
        const avgTime = hist.reduce((a, b) => a + b, 0) / hist.length;
        const adjusted = avgTime * (audioDur / (hist._avgAudioDur || 60));
        activity.etaSource = 'history';
        activity.etaReason = `Media di ${hist.length} esecuzioni precedenti (~${formatElapsed(Math.round(avgTime))} per ${formatElapsed(Math.round(hist._avgAudioDur || 60))} di audio)`;
        return Math.max(3, Math.round(adjusted));
    }

    // 2. For 'Audio Processing', use per-filter estimation
    if (operationName === 'Audio Processing') {
        const estimate = estimateFilterSetETA(options, audioDur);
        activity.etaSource = 'benchmark';
        activity.etaReason = estimate.reason;
        return estimate.totalSeconds;
    }

    // 3. Non-filter operations benchmark
    const bench = OPERATION_BENCHMARKS[operationName];
    if (bench) {
        const estimated = bench.base + (audioDur * bench.rate);
        activity.etaSource = 'benchmark';
        activity.etaReason = `${bench.reason} - stima indicativa per ${formatElapsed(Math.round(audioDur))} di audio`;
        return Math.max(3, Math.round(estimated));
    }

    // 4. Generic fallback
    activity.etaSource = 'benchmark';
    activity.etaReason = 'Stima generica - nessun benchmark disponibile per questa operazione';
    return Math.max(5, Math.round(audioDur * 0.5 + 5));
}

function refineLiveETA(progress) {
    if (progress <= 0.01 || !activity.startTime) return;

    const now = Date.now();
    const elapsedMs = now - activity.startTime;
    const elapsedSec = elapsedMs / 1000;

    // Method: elapsed / progress = total estimated time
    const totalEstSec = elapsedSec / progress;
    const remainingSec = totalEstSec - elapsedSec;

    // Also track rate of progress change for confidence
    if (activity.lastProgressTime && progress > activity.lastProgress) {
        const dt = (now - activity.lastProgressTime) / 1000;
        const dp = progress - activity.lastProgress;
        const rate = dp / dt; // progress per second
        activity.progressRates.push(rate);
        // Keep rolling window of 5
        if (activity.progressRates.length > 5) activity.progressRates.shift();
    }

    activity.lastProgress = progress;
    activity.lastProgressTime = now;

    // Use average rate for smoothed ETA
    if (activity.progressRates.length >= 2) {
        const avgRate = activity.progressRates.reduce((a, b) => a + b, 0) / activity.progressRates.length;
        const remainingProgress = 1.0 - progress;
        const rateETA = remainingProgress / avgRate;

        // Blend rate-based and simple ETA (70/30) for stability
        const blended = rateETA * 0.7 + remainingSec * 0.3;

        activity.etaSeconds = Math.max(1, Math.round(blended));
        activity.etaSource = 'live';
        activity.etaReason = `Stima in tempo reale - progresso ${(progress * 100).toFixed(0)}% in ${formatElapsed(Math.round(elapsedSec))}`;
    } else {
        // Not enough data points yet, use simple ratio
        activity.etaSeconds = Math.max(1, Math.round(remainingSec));
        activity.etaSource = 'live';
        activity.etaReason = `Estrapolazione lineare - ${(progress * 100).toFixed(0)}% completato in ${formatElapsed(Math.round(elapsedSec))}`;
    }
}

function updateETADisplay() {
    const eta = activity.etaSeconds;
    if (activity.etaSource === 'indeterminate') {
        hideETAElements();
        const loadingReason = document.getElementById('loading-eta-reason');
        if (loadingReason && activity.etaReason) {
            loadingReason.innerHTML = `${svgIcon('info', 'icon-img inline-icon')}${activity.etaReason}`;
            loadingReason.style.display = '';
        }
        return;
    }
    if (eta === null || eta <= 0) {
        hideETAElements();
        return;
    }

    const etaStr = formatElapsed(eta);
    const conf = activity.etaConfidence || 'low';
    const sourceIcon = conf === 'high' ? svgIcon('activity-history', 'icon-img inline-icon') :
                       conf === 'medium' ? svgIcon('activity-live', 'icon-img inline-icon') :
                       svgIcon('calculator', 'icon-img inline-icon');
    const confLabel = conf === 'high' ? 'alta precisione' :
                      conf === 'medium' ? 'precisione media' : 'stima iniziale';

    // Steps counter text
    let stepsText = '';
    if (activity.totalSteps > 0) {
        stepsText = ` - step ${activity.completedSteps}/${activity.totalSteps}`;
    }

    // Activity bar ETA badge
    const barEta = document.getElementById('activity-bar-eta');
    if (barEta) {
        barEta.textContent = `~${etaStr}`;
        barEta.style.display = '';
    }

    // Progress panel ETA
    const panelEta = document.getElementById('progress-eta');
    const panelEtaValue = document.getElementById('progress-eta-value');
    if (panelEta && panelEtaValue) {
        panelEtaValue.textContent = `~${etaStr}`;
        panelEta.style.display = '';
    }

    // Reason text with confidence badge
    const reasonEl = document.getElementById('progress-eta-reason');
    if (reasonEl) {
        const reasonText = activity.etaReason || `${confLabel}${stepsText}`;
        reasonEl.innerHTML = `${sourceIcon}${reasonText}`;
        reasonEl.style.display = '';
    }

    // Loading overlay ETA
    const loadingEta = document.getElementById('loading-eta');
    const loadingReason = document.getElementById('loading-eta-reason');
    if (loadingEta) {
        loadingEta.innerHTML = `${svgIcon('timer', 'icon-img inline-icon')}~${etaStr} remaining`;
        loadingEta.style.display = '';
    }
    if (loadingReason) {
        const reasonText = activity.etaReason || `${confLabel}${stepsText}`;
        loadingReason.innerHTML = `${sourceIcon}${reasonText}`;
        loadingReason.style.display = '';
    }
}

function hideETAElements() {
    ['activity-bar-eta', 'progress-eta', 'progress-eta-reason', 'loading-eta', 'loading-eta-reason']
        .forEach(id => {
            const el = document.getElementById(id);
            if (el) el.style.display = 'none';
        });
}

function saveOperationTiming(operationName, elapsedSeconds) {
    if (!etaHistory[operationName]) {
        etaHistory[operationName] = [];
        etaHistory[operationName]._avgAudioDur = activity.audioDuration;
    }
    etaHistory[operationName].push(elapsedSeconds);
    // Keep last 5 entries
    if (etaHistory[operationName].length > 5) etaHistory[operationName].shift();
    // Update average audio duration
    etaHistory[operationName]._avgAudioDur =
        (etaHistory[operationName]._avgAudioDur + activity.audioDuration) / 2;
    // Persist to localStorage
    _saveTimingHistory();
}

function startActivity(operationName, totalSteps = 0, etaMode = 'auto', etaReason = '') {
    clearTimeout(activity.dismissTimer);
    activity.dismissTimer = null;
    activity.active = true;
    activity.startTime = Date.now();
    activity.currentOperation = operationName;
    activity.completedSteps = 0;
    activity.totalSteps = totalSteps;
    activity.lastProgress = 0;
    activity.lastProgressTime = null;
    activity.progressRates = [];
    activity.serverEstimate = null;  // Reset - will be set by caller if available

    // Calculate an ETA only when the operation exposes meaningful progress.
    // Network TTS and monolithic model calls are intentionally indeterminate.
    if (etaMode === 'indeterminate') {
        activity.etaSeconds = null;
        activity.etaSource = 'indeterminate';
        activity.etaReason = etaReason || 'Waiting for the active engine to complete';
    } else {
        activity.etaSeconds = estimateInitialETA(operationName);
    }

    // Show global activity bar
    const bar = document.getElementById('activity-bar');
    bar.classList.add('visible');
    document.getElementById('activity-bar-text').innerHTML = `<strong>${operationName}</strong> starting...`;
    document.getElementById('activity-bar-fill').style.width = '0%';
    document.getElementById('activity-elapsed').textContent = '0:00';

    // Show loading overlay
    document.getElementById('loading-text').textContent = operationName;
    document.getElementById('loading-overlay').classList.add('visible');

    // Always start HW polling for any activity
    try { startProcDashHWPolling(); } catch(e) { console.error('startProcDashHWPolling error:', e); }

    // Initialize processing pipeline dashboard only for Audio Processing
    if (operationName === 'Audio Processing') {
        // Build pipeline SYNCHRONOUSLY first so WS messages can update it immediately
        try { buildProcessingPipeline(); } catch(e) { console.error('buildProcessingPipeline error:', e); }

        // Then async update worker nodes when cluster data arrives
        fetch('/api/cluster/status')
            .then(r => r.json())
            .then(data => {
                _lastClusterData = data;
                if (data.online_workers > 0) {
                    _procHasEdgeWorkers = true;
                    document.querySelectorAll('.proc-step').forEach(el => {
                        const key = el.id.replace('proc-step-', '');
                        if (DSP_FILTERS && DSP_FILTERS.has && DSP_FILTERS.has(key)) {
                            const badge = el.querySelector('.proc-device-badge');
                            if (badge) {
                                badge.className = 'proc-device-badge edge';
                                badge.innerHTML = `${svgIcon('edge-device', 'icon-img inline-icon')}Edge Cluster`;
                            }
                        }
                    });
                }
                try { renderWorkerNodes(); } catch(e) {}
            })
            .catch(() => {});
    }

    // Show initial ETA
    updateETADisplay();

    // Start elapsed timer (and countdown ETA)
    clearInterval(activity.timerInterval);
    activity.timerInterval = setInterval(() => {
        const elapsed = Math.floor((Date.now() - activity.startTime) / 1000);
        const timeStr = formatElapsed(elapsed);
        document.getElementById('activity-elapsed').textContent = timeStr;

        // Update progress panel elapsed time
        const progressElapsed = document.getElementById('progress-elapsed');
        if (progressElapsed) progressElapsed.textContent = timeStr;

        // Countdown ETA based on server estimate (smooth decrement)
        if (activity.serverEstimate && activity.serverEstimate > 0) {
            // Simple countdown: remaining = total estimate - elapsed
            activity.etaSeconds = Math.max(0, Math.round(activity.serverEstimate - elapsed));
        } else if (activity.etaSource === 'benchmark' || activity.etaSource === 'history') {
            const initialEta = estimateInitialETA(activity.currentOperation);
            activity.etaSeconds = Math.max(0, initialEta - elapsed);
        }

        // Update loading overlay with elapsed
        document.getElementById('loading-text').textContent =
            `${activity.currentOperation} (${timeStr})`;

        // Update ETA display
        updateETADisplay();
    }, 1000);
}

function updateActivity(message, progress = -1) {
    if (!activity.active) return;

    // Update activity bar text
    document.getElementById('activity-bar-text').innerHTML =
        `<strong>${activity.currentOperation}</strong> - ${message}`;

    // Update progress if provided
    if (progress >= 0) {
        const pct = Math.round(progress * 100);
        document.getElementById('activity-bar-fill').style.width = pct + '%';

        // In-panel progress
        const progressBar = document.getElementById('progress-bar');
        const progressPercent = document.getElementById('progress-percent');
        if (progressBar) progressBar.style.width = pct + '%';
        if (progressPercent) progressPercent.textContent = pct + '%';

        // Refine ETA with live progress data
        refineLiveETA(progress);
        updateETADisplay();
    }

    // Update current step label
    const currentStep = document.getElementById('progress-current-step');
    if (currentStep) currentStep.textContent = message;
}

function addActivityStep(message, status = 'completed') {
    activity.completedSteps++;

    const elapsed = Math.floor((Date.now() - activity.startTime) / 1000);
    const progressSteps = document.getElementById('progress-steps');
    if (!progressSteps) return;

    // Mark previous active step as completed
    const activeStep = progressSteps.querySelector('.progress-step.active');
    if (activeStep) {
        activeStep.classList.remove('active');
        activeStep.classList.add('completed');
        activeStep.querySelector('.step-icon').innerHTML = svgIcon('check', 'icon-img control-icon-svg');
    }

    const stepEl = document.createElement('div');
    stepEl.className = `progress-step ${status}`;

    const icon = status === 'completed' ? svgIcon('check', 'icon-img control-icon-svg') : status === 'error' ? svgIcon('cross', 'icon-img control-icon-svg') : svgIcon('refresh', 'icon-img control-icon-svg');
    stepEl.innerHTML = `<span class="step-icon">${icon}</span> ${message} <span class="step-time">${formatElapsed(elapsed)}</span>`;

    progressSteps.appendChild(stepEl);
    progressSteps.scrollTop = progressSteps.scrollHeight;
}

function stopActivity(success = true) {
    const elapsed = Math.floor((Date.now() - activity.startTime) / 1000);

    // Save timing for future ETA accuracy
    if (success && activity.currentOperation) {
        saveOperationTiming(activity.currentOperation, elapsed);

        // Mark model groups as loaded so next run has lower ETA
        if (activity.currentOperation === 'Audio Processing') {
            for (const [key, bench] of Object.entries(FILTER_BENCHMARKS)) {
                if (options[key] && bench.firstLoadCost > 0) {
                    _loadedGroups.add(bench.group);
                }
            }
            // Update process button to reflect reduced ETA
            updateProcessButton();
        }
    }

    activity.active = false;
    clearInterval(activity.timerInterval);

    // Update activity bar
    const bar = document.getElementById('activity-bar');
    if (success) {
        document.getElementById('activity-bar-fill').style.width = '100%';
        document.getElementById('activity-bar-text').innerHTML =
            `<strong>${activity.currentOperation}</strong> - Completed in ${formatElapsed(elapsed)}`;
    }

    // Hide ETA elements
    hideETAElements();

    // Hide after delay
    clearTimeout(activity.dismissTimer);
    activity.dismissTimer = setTimeout(() => {
        bar.classList.remove('visible');
        activity.dismissTimer = null;
    }, success ? 3000 : 5000);

    // Hide loading overlay
    document.getElementById('loading-overlay').classList.remove('visible');

    // Stop spinner in progress panel
    const spinner = document.getElementById('progress-spinner');
    if (spinner) spinner.style.display = 'none';

    // Stop HW utilization polling
    if (typeof stopProcDashHWPolling === 'function') stopProcDashHWPolling();
}

function formatElapsed(seconds) {
    if (seconds < 60) return `0:${seconds.toString().padStart(2, '0')}`;
    const m = Math.floor(seconds / 60);
    const s = seconds % 60;
    return `${m}:${s.toString().padStart(2, '0')}`;
}

// ==========================================================
// Processing
// ==========================================================

function clearWorkspaceProgress() {
    if (state.wsConnection) {
        state.wsConnection.onmessage = null;
        state.wsConnection.close();
        state.wsConnection = null;
    }
    document.getElementById('progress-container')?.classList.remove('visible');
    document.getElementById('progress-bar').style.width = '0%';
    document.getElementById('progress-steps').innerHTML = '';
    document.getElementById('progress-percent').textContent = '0%';
    document.getElementById('progress-elapsed').textContent = '0:00';
    document.getElementById('progress-current-step').textContent = '';
    document.getElementById('progress-spinner').style.display = 'none';

    if (!activity.active && ['Audio Processing', 'Rendering approved speech edits'].includes(activity.currentOperation)) {
        clearTimeout(activity.dismissTimer);
        activity.dismissTimer = null;
        document.getElementById('activity-bar').classList.remove('visible');
        document.getElementById('activity-bar-fill').style.width = '0%';
        document.getElementById('activity-bar-text').textContent = '';
        hideETAElements();
    }
}

async function startProcessing() {
    if (!state.fileId || state.isProcessing || state.isImporting) return;
    const selected = workspaceProcessingOptions();
    if (!hasProcessingChoices(selected)) return;
    const watermarkIdentifier = selected.watermark_identifier;
    if (watermarkIdentifier && !/^[A-Za-z0-9_-]{1,32}$/.test(watermarkIdentifier)) {
        showToast('error', 'Use 1 to 32 letters, digits, hyphens or underscores for the watermark.');
        return;
    }
    const recipe = workspaceSelectedRecipe(selected);
    clearWorkspaceProgress();
    clearWorkspaceNotice();
    state.isProcessing = true;
    state.workspaceRun = { phase: 'running', label: recipe.label };
    const fileId = state.fileId;
    const requestId = invalidateProcessedResult();
    setReviewWorkflowStage('process');

    // Count processing steps
    const stepCount = Object.keys(FILTER_BENCHMARKS).filter(key => selected[key] === true).length +
        Number(Boolean(watermarkIdentifier));

    startActivity('Audio Processing', stepCount);

    const progressContainer = document.getElementById('progress-container');
    progressContainer.classList.add('visible');
    document.getElementById('progress-current-step').textContent = 'Starting processing…';
    const spinner = document.getElementById('progress-spinner');
    if (spinner) spinner.style.display = '';

    updateProcessButton();

    connectProgressWS(fileId, requestId);

    try {
        const res = await fetch('/api/process', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                file_id: fileId,
                options: selected,
            }),
        });

        if (!res.ok) {
            const err = await res.json();
            throw new Error(err.detail || 'Processing failed');
        }

        const result = await res.json();
        if (fileId !== state.fileId || requestId !== state.resultRequestId) return;
        state.processedRevision = result.revision;
        state.deliveryFormat = result.format;
        state.hasProcessed = true;
        state.processedUrl = result.output_url;
        state.processedVersion = 'processed';
        state.processingReportUrl = result.report_url || null;
        state.renderedRecipe = {...recipe, revision: result.revision};
        state.workspaceRun = { phase: 'completed' };
        window.aemWorkspace?.resultOpened(result);

        // Show processed waveform
        try {
            await initProcessedWaveform(result.output_url);
            if (fileId !== state.fileId || requestId !== state.resultRequestId) return;
            showWaveform('processed');
        } catch (error) {
            console.warn('Revision waveform could not be initialized:', error);
        }

        // Show download bar
        const dlBar = document.getElementById('download-bar');
        dlBar.classList.add('visible');
        let downloadSummary = `Revision ${result.revision.slice(0, 8)} · ${formatDuration(result.duration_seconds)} · Master ${result.format.toUpperCase()} at ${result.sample_rate} Hz`;
        if (result.report_summary) {
            downloadSummary += ` - Quality ${result.report_summary.input_quality_score} → ${result.report_summary.output_quality_score}`;
        }
        document.getElementById('download-info-text').textContent = downloadSummary;
        const reportButton = document.getElementById('btn-quality-report');
        if (reportButton) reportButton.style.display = state.processingReportUrl ? '' : 'none';
        activateReviewDeck(result).catch(() => setComplianceError('Could not load delivery evidence'));

        stopActivity(true);
        showToast('success', `Revision ${result.revision.slice(0, 8)} is ready to listen to or export.`);

    } catch (error) {
        if (fileId !== state.fileId || requestId !== state.resultRequestId) return;
        const interrupted = ['AbortError', 'TypeError'].includes(error.name);
        state.workspaceRun = { phase: interrupted ? 'interrupted' : 'failed', message: error.message };
        stopActivity(false);
        window.aemWorkspace?.refreshHistory();
    } finally {
        state.isProcessing = false;
        clearWorkspaceProgress();
        updateProcessButton();
        window.aemWorkspace?.refreshSession();
    }
}

function connectProgressWS(fileId, requestId) {
    try {
        const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
        const ws = new WebSocket(`${protocol}//${window.location.host}/ws/progress/${fileId}`);

        ws.onmessage = (event) => {
            if (state.wsConnection !== ws || !state.isProcessing || state.fileId !== fileId ||
                state.resultRequestId !== requestId || state.workspaceRun.phase !== 'running') return;
            const data = JSON.parse(event.data);
            if (data.status === 'completed' || data.status === 'error') return;

            // -- Handle initial estimate from backend --
            if (data.status === 'estimate') {
                const totalEst = data.estimated_total_seconds || 0;
                if (totalEst > 0) {
                    activity.etaSeconds = Math.round(totalEst);
                    activity.etaSource = data.eta_source || 'benchmark';
                    activity.etaReason = data.eta_breakdown_text || '';
                    activity.etaConfidence = data.eta_confidence || 'low';
                    activity.serverEstimate = totalEst;
                    // Store per-step estimates for breakdown display
                    activity.perStepEstimates = data.per_step_estimates || {};
                    updateETADisplay();
                    console.log(`[ETA] Server estimate: ~${totalEst}s (${data.eta_confidence} confidence, ${data.eta_source})`);
                }
                return;
            }

            // -- Use server-side remaining seconds when available --
            if (data.estimated_remaining_seconds !== undefined && data.estimated_remaining_seconds !== null) {
                activity.etaSeconds = Math.max(0, Math.round(data.estimated_remaining_seconds));
                activity.etaSource = data.eta_confidence === 'high' ? 'history' : 'live';
                activity.etaConfidence = data.eta_confidence || activity.etaConfidence;
                // Don't overwrite reason if server didn't send one
            }

            // -- Update steps counter --
            if (data.steps_completed !== undefined && data.steps_total !== undefined) {
                activity.completedSteps = data.steps_completed;
                activity.totalSteps = data.steps_total;
            }

            // Update progress visuals
            updateActivity(data.message || 'Processing...', data.progress || 0);

            if (data.message) {
                addActivityStep(data.message);
            }

            // Pipeline dashboard update
            if (data.step) {
                console.log('[WS] step:', data.step, 'message:', data.message);
                updatePipelineStep(data.step, data.message);
            } else if (data.message) {
                // Infer step from message
                for (const [stepKey, filterKey] of Object.entries(STEP_TO_FILTER)) {
                    if (filterKey.startsWith('_')) continue;
                    const label = FILTER_LABELS[filterKey] || '';
                    if (data.message.toLowerCase().includes(label.toLowerCase()) ||
                        data.message.toLowerCase().includes(stepKey)) {
                        updatePipelineStep(stepKey, data.message);
                        break;
                    }
                }
            }
        };

        ws.onerror = () => {};
        ws.onclose = () => {};
        state.wsConnection = ws;
    } catch (e) {
        // WebSocket not critical
    }
}

// ==========================================================
// Smart Enhance 2.0 (deterministic local analysis)
// ==========================================================

async function runSmartMode(profile = null, {quiet = false} = {}) {
    if (!state.fileId) return;

    const {fileId, sourceRequestId} = state;
    const profileSelect = document.getElementById('smart-profile');
    state.smartProfile = profile || (profileSelect ? profileSelect.value : state.smartProfile) || 'balanced';
    if (profileSelect) profileSelect.value = state.smartProfile;

    if (!quiet) {
        startActivity('Smart Enhance 2.0 - Local Analysis');
        updateActivity('Measuring level, noise, clipping, silence and spectrum...', 0.1);
    }

    try {
        const res = await fetch(`/api/smart-mode/${fileId}?profile=${encodeURIComponent(state.smartProfile)}`, { method: 'POST' });
        if (!res.ok) throw new Error('Smart mode analysis failed');

        const data = await res.json();
        if (fileId !== state.fileId || sourceRequestId !== state.sourceRequestId) {
            if (!quiet) stopActivity(false);
            return;
        }
        state.smartSuggestions = data;
        window.aemWorkspace?.showSourceAnalysis(data);

        // Show banner
        const banner = document.getElementById('smart-mode-banner');
        banner.classList.add('visible');
        document.getElementById('smart-mode-type').textContent =
            `Detected: ${data.detected_type.replace('_', ' ').toUpperCase()}`;
        document.getElementById('smart-mode-description').textContent = data.description;
        document.getElementById('smart-engine-badge').textContent = 'Local deterministic';

        // Show in smart panel
        const resultsDiv = document.getElementById('smart-results');
        resultsDiv.style.display = 'block';

        const quality = data.quality || {};
        const metrics = quality.metrics || {};
        const issues = quality.issues || [];
        const selected = data.profiles ? data.profiles[data.selected_profile] : null;
        let html = `
            <div class="smart-score-row">
                <div class="smart-quality-score"><strong>${Number(quality.quality_score || 0)}</strong><span>/100 quality</span></div>
                <div><strong>${escapeHtml(String(data.detected_type || 'unknown').replace('_', ' '))}</strong><p>${escapeHtml(String(data.description || ''))}</p></div>
            </div>
            <div class="smart-metrics-grid">
                <div><span>Level</span><strong>${Number(metrics.rms_dbfs || 0).toFixed(1)} dBFS</strong></div>
                <div><span>Est. SNR</span><strong>${Number(metrics.estimated_snr_db || 0).toFixed(1)} dB</strong></div>
                <div><span>Peak</span><strong>${Number(metrics.peak_dbfs || 0).toFixed(1)} dBFS</strong></div>
                <div><span>Silence</span><strong>${(Number(metrics.silence_ratio || 0) * 100).toFixed(1)}%</strong></div>
            </div>`;

        if (issues.length) {
            html += '<div class="smart-issue-list">';
            issues.forEach(issue => {
                html += `<article class="smart-issue ${escapeHtml(String(issue.severity || 'low'))}">
                    <div><strong>${escapeHtml(String(issue.label || 'Signal issue'))}</strong><span>${escapeHtml(String(issue.severity || 'low'))}</span></div>
                    <p>${escapeHtml(String(issue.evidence || ''))}</p>
                    <small>${escapeHtml(String(issue.recommendation || ''))}</small>
                </article>`;
            });
            html += '</div>';
        } else {
            html += '<p class="smart-clean-result">No material signal defect detected.</p>';
        }

        if (selected) {
            html += `<div class="smart-selected-profile">
                <strong>${escapeHtml(String(selected.name))} profile</strong>
                <p>${escapeHtml(String(selected.description))}</p>
                <div>${selected.active_steps.length
                    ? selected.active_steps.map(step => `<span>${escapeHtml(String(step).replaceAll('_', ' '))}</span>`).join('')
                    : '<span>No corrective step required</span>'}</div>
                ${selected.review_required ? '<small>Manual A/B review required for destructive or synthetic processing.</small>' : ''}
            </div>`;
        }

        document.getElementById('smart-analysis-content').innerHTML = html;

        if (!quiet) {
            stopActivity(true);
            showToast('success', `Smart Enhance: ${quality.quality_score}/100, ${data.selected_profile} profile ready`);
        }
        return data;

    } catch (e) {
        if (!quiet) {
            stopActivity(false);
            showToast('error', e.message);
        }
    }
}

function applySmartPreset() {
    if (state.smartSuggestions && state.smartSuggestions.suggested_options) {
        const data = state.smartSuggestions;
        selectWorkspacePreset({
            id: 'source-analysis',
            name: data.profiles?.[data.selected_profile]?.name || 'Suggested settings',
            description: data.description,
            options: data.suggested_options,
        });
        switchPanel('upload-panel', document.querySelector('[data-panel="upload-panel"]'));
        window.aemWorkspace?.selectStage('clean');
    }
}

// ==========================================================
// Precision Speech Editor (non-destructive EDL)
// ==========================================================

let speechAnalysisRequest = null;

function clearSpeechAnalysis() {
    speechAnalysisRequest?.controller.abort();
    speechAnalysisRequest = null;
    document.getElementById('speech-analysis-status').hidden = true;
}

async function runSpeechEditor() {
    if (!state.fileId || speechAnalysisRequest || state.isProcessing) return;
    const request = { fileId: state.fileId, controller: new AbortController() };
    speechAnalysisRequest = request;
    const button = document.getElementById('btn-speech-editor-analyze');
    const status = document.getElementById('speech-analysis-status');
    const language = document.getElementById('speech-editor-language').value || null;
    const fillers = document.getElementById('speech-editor-fillers').value
        .split(',').map(item => item.trim()).filter(Boolean);
    button.disabled = true;
    status.textContent = 'Transcribing locally and looking for review candidates…';
    status.hidden = false;

    try {
        const response = await fetch('/api/speech-editor/analyze', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            signal: request.controller.signal,
            body: JSON.stringify({
                file_id: request.fileId,
                language,
                custom_filler_words: fillers.length ? fillers : null,
            }),
        });
        if (!response.ok) {
            const error = await response.json();
            throw new Error(error.detail || 'Speech analysis failed');
        }
        const edl = await response.json();
        if (speechAnalysisRequest !== request || state.fileId !== request.fileId) return;
        state.speechEdl = edl;
        state.transcriptSelection = [];
        renderSpeechEdl();
        showToast('success', `${state.speechEdl.summary.total_candidates} review candidates found; no edit has been applied`);
    } catch (error) {
        if (speechAnalysisRequest !== request || state.fileId !== request.fileId) return;
        showToast('error', error.message);
    } finally {
        if (speechAnalysisRequest === request) {
            clearSpeechAnalysis();
            button.disabled = !state.fileId;
        }
    }
}

function renderSpeechEdl() {
    const edl = state.speechEdl;
    if (!edl) return;
    const results = document.getElementById('speech-editor-results');
    const summary = document.getElementById('speech-editor-summary');
    const list = document.getElementById('speech-edit-list');
    const revision = document.getElementById('speech-editor-revision');
    const renderButton = document.getElementById('btn-speech-editor-render');
    const renderNote = document.getElementById('speech-editor-render-note');
    results.style.display = 'block';
    revision.textContent = `Revision ${edl.revision}`;
    const history = edl.history || {};
    const undoButton = document.getElementById('btn-speech-undo');
    const redoButton = document.getElementById('btn-speech-redo');
    if (undoButton) undoButton.disabled = !history.can_undo;
    if (redoButton) redoButton.disabled = !history.can_redo;
    summary.innerHTML = `
        <div><strong>${edl.summary.total_candidates}</strong><span>Candidates</span></div>
        <div><strong>${edl.summary.selected_candidates}</strong><span>Approved</span></div>
        <div><strong>${Number(edl.summary.selected_duration_seconds || 0).toFixed(1)}s</strong><span>Selected duration</span></div>
        <div><strong>${escapeHtml(String(edl.source.language || 'auto').toUpperCase())}</strong><span>Language</span></div>`;

    const visibleCandidates = edl.candidates.slice(0, 250);
    list.innerHTML = visibleCandidates.length ? visibleCandidates.map(candidate => {
        const safeId = escapeHtml(String(candidate.id));
        const typeClass = String(candidate.type || '').replace(/[^a-z_-]/g, '');
        const applied = candidate.decision === 'apply';
        return `<article class="speech-edit-item ${typeClass} ${applied ? 'approved' : ''}">
            <label class="speech-edit-decision">
                <input type="checkbox" ${applied ? 'checked' : ''} onchange="setSpeechEditDecision('${safeId}', this.checked ? 'apply' : 'keep')">
                <span>${applied ? 'Apply' : 'Keep'}</span>
            </label>
            <div class="speech-edit-main">
                <div class="speech-edit-heading">
                    <strong>${escapeHtml(String(candidate.label))}</strong>
                    <span>${formatDuration(candidate.start)} - ${formatDuration(candidate.end)}</span>
                    <span class="speech-confidence">${Math.round(candidate.confidence * 100)}%</span>
                </div>
                ${candidate.text ? `<div class="speech-edit-text">${escapeHtml(String(candidate.text))}</div>` : ''}
                <p>${escapeHtml(String(candidate.evidence))}</p>
                <small>${escapeHtml(String(candidate.detector).replaceAll('-', ' '))} / ${escapeHtml(String(candidate.action))}</small>
            </div>
            <div class="speech-edit-preview-actions">
                <button class="btn btn-sm btn-ghost" type="button" onclick="previewSpeechEdit('${safeId}', 'original')">Original</button>
                <button class="btn btn-sm btn-secondary" type="button" onclick="previewSpeechEdit('${safeId}', 'applied')">Proposed</button>
            </div>
        </article>`;
    }).join('') : '<p class="smart-clean-result">No speech edit candidate was detected.</p>';

    if (edl.candidates.length > visibleCandidates.length) {
        list.insertAdjacentHTML('beforeend', `<p class="text-sm text-muted">Showing the first ${visibleCandidates.length} of ${edl.candidates.length} candidates.</p>`);
    }
    renderTranscriptWords();
    renderButton.disabled = edl.summary.selected_candidates === 0;
    renderNote.textContent = edl.summary.selected_candidates
        ? `${edl.summary.selected_candidates} approved edit(s) will be rendered to a new file.`
        : 'Approve one or more candidates to render a new file.';
}

function renderTranscriptWords() {
    const container = document.getElementById('speech-transcript-words');
    if (!container || !state.speechEdl) return;
    const words = state.speechEdl.source_words || [];
    if (!words.length) {
        container.innerHTML = '<span class="text-sm text-muted">Word timestamps are unavailable for this transcript.</span>';
        updateTranscriptSelectionUi();
        return;
    }
    const selected = state.transcriptSelection.length === 2
        ? [Math.min(...state.transcriptSelection), Math.max(...state.transcriptSelection)]
        : state.transcriptSelection;
    const focusedIndex = document.activeElement?.closest('#speech-transcript-words .speech-word')?.dataset.wordIndex;
    const tabIndexWord = Number(focusedIndex ?? state.transcriptSelection.at(-1) ?? 0);
    container.innerHTML = words.slice(0, 1200).map((word, index) => {
        const isSelected = selected.length === 2
            ? index >= selected[0] && index <= selected[1]
            : selected[0] === index;
        return `<button type="button" class="speech-word ${isSelected ? 'selected' : ''}" role="option" aria-selected="${isSelected}" data-word-index="${index}" tabindex="${index === tabIndexWord ? '0' : '-1'}" onclick="selectTranscriptWord(${index})" title="${formatDuration(word.start)}">${escapeHtml(word.display_word || word.word)}</button>`;
    }).join('');
    if (focusedIndex !== undefined) container.querySelector(`[data-word-index="${tabIndexWord}"]`)?.focus({preventScroll: true});
    updateTranscriptSelectionUi();
}

function selectTranscriptWord(index) {
    if (state.transcriptSelection.length === 0 || state.transcriptSelection.length === 2) {
        state.transcriptSelection = [index];
    } else {
        state.transcriptSelection.push(index);
    }
    renderTranscriptWords();
    window.aemWorkspace?.seekTranscriptWord(index);
}

function clearTranscriptSelection() {
    state.transcriptSelection = [];
    renderTranscriptWords();
}

function updateTranscriptSelectionUi() {
    const note = document.getElementById('speech-transcript-selection-note');
    const cutButton = document.getElementById('btn-manual-cut');
    const muteButton = document.getElementById('btn-manual-mute');
    const complete = state.transcriptSelection.length === 2;
    if (cutButton) cutButton.disabled = !complete;
    if (muteButton) muteButton.disabled = !complete;
    const audition = document.getElementById('btn-audition-range');
    if (audition) audition.disabled = !complete;
    if (!note) return;
    if (!state.transcriptSelection.length) {
        note.textContent = 'No transcript range selected.';
    } else if (!complete) {
        note.textContent = 'First word selected. Choose the last word.';
    } else {
        const [startIndex, endIndex] = [Math.min(...state.transcriptSelection), Math.max(...state.transcriptSelection)];
        const words = state.speechEdl.source_words || [];
        const text = words.slice(startIndex, endIndex + 1).map(word => word.display_word || word.word).join(' ');
        note.textContent = `${formatDuration(words[startIndex].start)} - ${formatDuration(words[endIndex].end)}: ${text}`;
    }
}

async function createTranscriptEdit(action) {
    if (!state.speechEdl || state.transcriptSelection.length !== 2) return;
    const { fileId, speechEdl } = state;
    const [wordStart, wordEnd] = [Math.min(...state.transcriptSelection), Math.max(...state.transcriptSelection)];
    const words = state.speechEdl.source_words || [];
    if (!words[wordStart] || !words[wordEnd]) return;
    const text = words.slice(wordStart, wordEnd + 1).map(word => word.display_word || word.word).join(' ');
    try {
        const response = await fetch(`/api/speech-editor/${fileId}/manual-edit`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                revision: speechEdl.revision,
                start: words[wordStart].start,
                end: words[wordEnd].end,
                action,
                decision: 'keep',
                text,
                word_start: wordStart,
                word_end: wordEnd,
            }),
        });
        if (!response.ok) {
            const error = await response.json();
            throw new Error(error.detail || 'Could not create transcript edit');
        }
        const edited = await response.json();
        if (fileId !== state.fileId || speechEdl !== state.speechEdl) return;
        state.speechEdl = edited;
        state.transcriptSelection = [];
        renderSpeechEdl();
        showToast('success', `${action === 'cut' ? 'Cut' : 'Mute'} proposal added for review`);
    } catch (error) {
        if (fileId !== state.fileId || speechEdl !== state.speechEdl) return;
        showToast('error', error.message);
        await reloadSpeechEdl();
    }
}

async function navigateSpeechHistory(direction) {
    if (!state.speechEdl) return;
    const { fileId, speechEdl } = state;
    try {
        const response = await fetch(`/api/speech-editor/${fileId}/${direction}`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ revision: speechEdl.revision }),
        });
        if (!response.ok) {
            const error = await response.json();
            throw new Error(error.detail || `Could not ${direction}`);
        }
        const edited = await response.json();
        if (fileId !== state.fileId || speechEdl !== state.speechEdl) return;
        state.speechEdl = edited;
        state.transcriptSelection = [];
        renderSpeechEdl();
        showToast('info', direction === 'undo' ? 'Last EDL change undone' : 'EDL change restored');
    } catch (error) {
        if (fileId !== state.fileId || speechEdl !== state.speechEdl) return;
        showToast('error', error.message);
        await reloadSpeechEdl();
    }
}

function exportSpeechEdl(format) {
    if (!state.fileId || !state.speechEdl) return;
    window.open(`/api/speech-editor/${state.fileId}/export?format=${encodeURIComponent(format)}`, '_blank');
}

async function setSpeechEditDecision(candidateId, decision) {
    if (!state.speechEdl) return;
    const { fileId, speechEdl } = state;
    try {
        const response = await fetch(`/api/speech-editor/${fileId}`, {
            method: 'PATCH',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                revision: speechEdl.revision,
                decisions: [{ candidate_id: candidateId, decision }],
            }),
        });
        if (!response.ok) {
            const error = await response.json();
            throw new Error(error.detail || 'Could not save edit decision');
        }
        const edited = await response.json();
        if (fileId !== state.fileId || speechEdl !== state.speechEdl) return;
        state.speechEdl = edited;
        renderSpeechEdl();
    } catch (error) {
        if (fileId !== state.fileId || speechEdl !== state.speechEdl) return;
        showToast('error', error.message);
        await reloadSpeechEdl();
    }
}

async function applySpeechEditBulk(mode) {
    if (!state.speechEdl) return;
    const { fileId, speechEdl } = state;
    const decisions = state.speechEdl.candidates.map(candidate => ({
        candidate_id: candidate.id,
        decision: mode === 'high-confidence' && candidate.confidence >= 0.8 ? 'apply' : 'keep',
    }));
    try {
        const response = await fetch(`/api/speech-editor/${fileId}`, {
            method: 'PATCH',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ revision: speechEdl.revision, decisions }),
        });
        if (!response.ok) {
            const error = await response.json();
            throw new Error(error.detail || 'Could not update edit decisions');
        }
        const edited = await response.json();
        if (fileId !== state.fileId || speechEdl !== state.speechEdl) return;
        state.speechEdl = edited;
        renderSpeechEdl();
    } catch (error) {
        if (fileId !== state.fileId || speechEdl !== state.speechEdl) return;
        showToast('error', error.message);
        await reloadSpeechEdl();
    }
}

async function reloadSpeechEdl() {
    if (!state.fileId) return;
    const { fileId, speechEdl } = state;
    const response = await fetch(`/api/speech-editor/${fileId}`, { cache: 'no-store' });
    if (response.ok) {
        const updated = await response.json();
        if (fileId !== state.fileId || speechEdl !== state.speechEdl) return;
        state.speechEdl = updated;
        renderSpeechEdl();
    }
}

function previewSpeechEdit(candidateId, mode) {
    if (!state.fileId) return;
    const player = document.getElementById('speech-editor-preview');
    player.src = `/api/speech-editor/${state.fileId}/preview/${encodeURIComponent(candidateId)}?mode=${encodeURIComponent(mode)}`;
    player.play().catch(() => {});
}

async function renderSpeechEditor() {
    if (!state.fileId || !state.speechEdl || !state.speechEdl.summary.selected_candidates || state.isProcessing || state.isImporting) return;
    clearWorkspaceProgress();
    clearWorkspaceNotice();
    state.isProcessing = true;
    state.workspaceRun = { phase: 'running', label: 'approved speech edits' };
    const fileId = state.fileId;
    const requestId = invalidateProcessedResult();
    const button = document.getElementById('btn-speech-editor-render');
    button.disabled = true;
    startActivity('Rendering approved speech edits', state.speechEdl.summary.selected_candidates);
    try {
        const response = await fetch(`/api/speech-editor/${state.fileId}/render`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ revision: state.speechEdl.revision, output_format: 'wav' }),
        });
        if (!response.ok) {
            const error = await response.json();
            throw new Error(error.detail || 'Speech edit rendering failed');
        }
        const result = await response.json();
        if (fileId !== state.fileId || requestId !== state.resultRequestId) return;
        state.processedRevision = result.revision;
        state.deliveryFormat = result.format;
        state.hasProcessed = true;
        state.processedUrl = result.output_url;
        state.processedVersion = 'speech_edit';
        state.processingReportUrl = result.report_url || null;
        state.renderedRecipe = {label: 'Approved speech edits', revision: result.revision};
        state.workspaceRun = { phase: 'completed' };
        window.aemWorkspace?.resultOpened(result);
        await initProcessedWaveform(result.output_url);
        showWaveform('processed');
        document.getElementById('download-bar').classList.add('visible');
        let speechRenderSummary = `${result.applied_edits} reviewed edits - ${formatDuration(result.duration_seconds)} - source preserved`;
        if (result.report_summary) {
            speechRenderSummary += ` - Quality ${result.report_summary.input_quality_score} → ${result.report_summary.output_quality_score}`;
        }
        document.getElementById('download-info-text').textContent = speechRenderSummary;
        const reportButton = document.getElementById('btn-quality-report');
        if (reportButton) reportButton.style.display = state.processingReportUrl ? '' : 'none';
        activateReviewDeck(result).catch(() => setComplianceError('Could not load delivery evidence'));
        stopActivity(true);
        showToast('success', 'Approved speech edits rendered to a new file');
    } catch (error) {
        if (fileId !== state.fileId || requestId !== state.resultRequestId) return;
        state.workspaceRun = { phase: ['AbortError', 'TypeError'].includes(error.name) ? 'interrupted' : 'failed', message: error.message };
        stopActivity(false);
        showToast('error', error.message);
    } finally {
        state.isProcessing = false;
        clearWorkspaceProgress();
        button.disabled = false;
        updateProcessButton();
        window.aemWorkspace?.refreshSession();
    }
}

// ==========================================================
// Speech-to-Text
// ==========================================================

async function startTranscription() {
    if (!state.fileId) return;

    const btn = document.getElementById('btn-transcribe');
    btn.disabled = true;

    // --- PHASE 1: Calculate estimate BEFORE starting the task ---
    btn.innerHTML = `${buttonIcon('activity-history')}Calculating estimate...`;

    let estimateData = null;
    try {
        const audioDur = getAudioDuration();
        const estRes = await fetch('/api/estimate/operation', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ operation: 'transcribe', audio_duration: audioDur }),
        });
        if (estRes.ok) {
            estimateData = await estRes.json();
        }
    } catch (e) { /* estimate failed, continue anyway */ }

    // --- PHASE 2: Show estimate to user with visual pause ---
    if (estimateData && estimateData.total_seconds > 0) {
        const rangeStr = _formatTimeRange(estimateData.total_seconds);
        const confIcon = estimateData.confidence === 'high' ? svgIcon('activity-history', 'icon-img inline-icon') :
                         estimateData.confidence === 'medium' ? svgIcon('activity-live', 'icon-img inline-icon') : svgIcon('calculator', 'icon-img inline-icon');
        const confLabel = estimateData.confidence === 'high' ? 'alta precisione' :
                          estimateData.confidence === 'medium' ? 'precisione media' : 'stima iniziale';

        btn.innerHTML = `${buttonIcon('timer')}Estimated time: ~${rangeStr} (${confIcon} ${confLabel})`;

        // Let user see the estimate for 2 seconds before starting
        await new Promise(resolve => setTimeout(resolve, 2000));
    }

    // --- PHASE 3: Start the actual activity ---
    btn.innerHTML = `${buttonIcon('timer')}Transcribing...`;

    startActivity('Speech-to-Text Transcription');

    // Set server estimate into activity state
    if (estimateData) {
        activity.etaSeconds = Math.round(estimateData.total_seconds);
        activity.etaSource = estimateData.source;
        activity.etaConfidence = estimateData.confidence;
        activity.etaReason = estimateData.reason;
        activity.serverEstimate = estimateData.total_seconds;
        updateETADisplay();
    }

    updateActivity('Transcribing audio...', 0.10);

    // Show output area immediately for streaming text
    const output = document.getElementById('transcript-output');
    output.style.display = 'block';
    output.textContent = '';

    try {
        const language = document.getElementById('stt-language').value || null;
        const format = document.getElementById('stt-format').value;

        // --- Check for partial transcript from previous session ---
        try {
            const resumeRes = await fetch(`/api/transcribe/resume/${state.fileId}`);
            const resumeData = await resumeRes.json();
            if (resumeData.has_partial && resumeData.complete) {
                // Previous transcription completed - offer to use it
                output.textContent = resumeData.text;
                state.transcriptData = resumeData;
                const bc = document.getElementById('btn-copy-transcript');
                const bd = document.getElementById('btn-download-transcript');
                if (bc) bc.disabled = false;
                if (bd) bd.disabled = false;
                updateActivity('Transcription loaded from cache', 1.0);
                stopActivity(true);
                showToast('success', `Transcript loaded from cache (${resumeData.segments_count} segments)`);
                return;
            } else if (resumeData.has_partial && resumeData.segments_count > 0) {
                output.textContent = resumeData.text + '\n\nResuming...';
                showToast('info', `Found ${resumeData.segments_count} cached segments, continuing...`);
            }
        } catch (e) { /* resume check failed, continue fresh */ }

        // --- Use SSE streaming for real-time segment delivery ---
        const startTime = Date.now();

        const response = await fetch('/api/transcribe/stream', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                file_id: state.fileId,
                language: language,
                output_format: format,
            }),
        });

        if (!response.ok) throw new Error('Transcription failed to start');

        const reader = response.body.getReader();
        const decoder = new TextDecoder();
        let buffer = '';
        let receivedDone = false;

        // Accumulate segments locally - fallback if 'done' event is lost
        let accSegments = [];
        let accText = '';
        let accLang = '';

        while (true) {
            const { done, value } = await reader.read();
            if (done) break;

            buffer += decoder.decode(value, { stream: true });

            // Parse SSE events from buffer
            const lines = buffer.split('\n');
            buffer = lines.pop(); // Keep incomplete line

            for (const line of lines) {
                if (!line.startsWith('data: ')) continue;
                const payload = line.slice(6).trim();

                if (payload === '[DONE]') continue;

                let event;
                try {
                    event = JSON.parse(payload);
                } catch (e) {
                    // JSON too large or malformed - skip this event
                    continue;
                }

                if (event.type === 'segment') {
                    // Append text incrementally - user sees results in real-time
                    output.textContent = event.text_so_far;
                    output.scrollTop = output.scrollHeight;

                    // Accumulate for fallback
                    accText = event.text_so_far;
                    if (event.segment) accSegments.push(event.segment);

                    updateActivity(
                        `Transcribing... ${event.segments_count} segments (${Math.round(event.progress * 100)}%)`,
                        event.progress * 0.95
                    );

                } else if (event.type === 'done') {
                    receivedDone = true;
                    accText = event.text || accText;
                    accLang = event.language || '';
                    if (event.segments) accSegments = event.segments;

                } else if (event.type === 'error') {
                    throw new Error(event.message);
                }
            }
        }

        // Stream ended - finalize whether or not 'done' was received
        const elapsed = ((Date.now() - startTime) / 1000).toFixed(1);

        if (accText) {
            const formatted = _formatTranscriptClient(accSegments, accText, accLang, format);
            output.textContent = formatted;

            state.transcriptData = {
                text: accText,
                formatted: formatted,
                language: accLang,
                segments: accSegments,
                duration: 0,
            };

            // Enable action buttons
            const btnCopy = document.getElementById('btn-copy-transcript');
            const btnDl = document.getElementById('btn-download-transcript');
            if (btnCopy) btnCopy.disabled = false;
            if (btnDl) btnDl.disabled = false;

            saveOperationTiming('transcribe', Number.parseFloat(elapsed));

            // Auto-download
            _autoDownloadTranscript(formatted, format);

            updateActivity('Transcription complete', 1.0);
            addActivityStep(`Transcribed (${accLang || 'auto'}) - ${accSegments.length} segments`);
            stopActivity(true);
            showToast('success', `Transcript saved! (${accLang || 'auto'}) - ${elapsed}s`);
        } else {
            stopActivity(false);
            showToast('error', 'Transcription produced no output');
        }

    } catch (e) {
        stopActivity(false);
        showToast('error', e.message || 'Transcription error');
    } finally {
        btn.disabled = false;
        btn.innerHTML = `${buttonIcon('file-report')}Transcribe Audio`;
    }
}

/**
 * Format seconds as a human-friendly time range.
 * UX best practice: ranges are more trustworthy than exact numbers.
 * Examples: "20-30s", "1-2 min", "5-8 min"
 */
function _formatTimeRange(seconds) {
    if (seconds < 30) {
        const lo = Math.max(5, Math.floor(seconds * 0.7 / 5) * 5);
        const hi = Math.ceil(seconds * 1.3 / 5) * 5;
        return `${lo}-${hi}s`;
    } else if (seconds < 120) {
        const lo = Math.max(1, Math.floor(seconds * 0.8 / 30) * 0.5);
        const hi = Math.ceil(seconds * 1.2 / 30) * 0.5;
        return `${lo}-${hi} min`;
    } else {
        const lo = Math.max(1, Math.floor(seconds * 0.85 / 60));
        const hi = Math.ceil(seconds * 1.15 / 60);
        return `${lo}-${hi} min`;
    }
}

/**
 * Format transcript segments into the selected output format (client-side).
 * Used after streaming transcription which only returns raw segments.
 */
function _formatTranscriptClient(segments, fullText, language, format) {
    if (!segments || segments.length === 0) return fullText || '';

    switch (format) {
        case 'srt':
            return segments.map((seg, i) => {
                const start = _formatSrtTime(seg.start);
                const end = _formatSrtTime(seg.end);
                return `${i + 1}\n${start} --> ${end}\n${seg.text}\n`;
            }).join('\n');

        case 'vtt':
            let vtt = 'WEBVTT\n\n';
            vtt += segments.map((seg, i) => {
                const start = _formatVttTime(seg.start);
                const end = _formatVttTime(seg.end);
                return `${start} --> ${end}\n${seg.text}\n`;
            }).join('\n');
            return vtt;

        case 'json':
            return JSON.stringify({
                text: fullText,
                language: language,
                segments: segments,
            }, null, 2);

        case 'txt':
        default:
            return fullText || segments.map(s => s.text).join(' ');
    }
}

/** Format seconds to SRT timestamp: 00:01:23,456 */
function _formatSrtTime(seconds) {
    const h = Math.floor(seconds / 3600);
    const m = Math.floor((seconds % 3600) / 60);
    const s = Math.floor(seconds % 60);
    const ms = Math.round((seconds % 1) * 1000);
    return `${String(h).padStart(2,'0')}:${String(m).padStart(2,'0')}:${String(s).padStart(2,'0')},${String(ms).padStart(3,'0')}`;
}

/** Format seconds to VTT timestamp: 00:01:23.456 */
function _formatVttTime(seconds) {
    const h = Math.floor(seconds / 3600);
    const m = Math.floor((seconds % 3600) / 60);
    const s = Math.floor(seconds % 60);
    const ms = Math.round((seconds % 1) * 1000);
    return `${String(h).padStart(2,'0')}:${String(m).padStart(2,'0')}:${String(s).padStart(2,'0')}.${String(ms).padStart(3,'0')}`;
}

/**
 * Auto-download the transcript file after completion.
 * Uses the custom filename from the stt-filename input.
 */
function _autoDownloadTranscript(formattedText, format) {
    const customName = (document.getElementById('stt-filename')?.value || '').trim();
    const baseName = customName || `transcript_${state.fileId}`;
    const mimeTypes = {
        'srt': 'application/x-subrip',
        'vtt': 'text/vtt',
        'json': 'application/json',
        'txt': 'text/plain',
    };
    const blob = new Blob([formattedText], { type: mimeTypes[format] || 'text/plain' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `${baseName}.${format}`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
}

async function copyTranscript() {
    const text = document.getElementById('transcript-output').textContent;
    try {
        await navigator.clipboard.writeText(text);
        showToast('info', 'Transcript copied to clipboard');
    } catch (error) {
        showToast('error', 'Could not copy the transcript. Select and copy the text manually.');
    }
}

function downloadTranscript() {
    if (!state.transcriptData) return;
    const format = document.getElementById('stt-format').value;
    const customName = (document.getElementById('stt-filename')?.value || '').trim();
    const baseName = customName || `transcript_${state.fileId}`;
    const text = state.transcriptData.formatted || state.transcriptData.text;
    const blob = new Blob([text], { type: 'text/plain' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `${baseName}.${format}`;
    a.click();
    URL.revokeObjectURL(url);
}

// ==========================================================
// Text-to-Speech
// ==========================================================

async function loadTTSEngines() {
    const system = document.getElementById('tts-system-voices');
    const expressive = document.getElementById('tts-expressive-voices');
    const voiceSelect = document.getElementById('tts-voice');
    const refresh = document.getElementById('tts-refresh-voices');
    if (refresh.disabled) return;
    refresh.disabled = true;
    try {
        const response = await fetch('/api/tts/voices', {cache: 'no-store'});
        if (!response.ok) throw new Error('Voice availability unavailable');
        const {voices, ipa_voices} = await response.json();
        if (!Array.isArray(voices)) throw new Error('Voice availability not reported');
        state.dialogueIpaVoices = Array.isArray(ipa_voices) ? ipa_voices : [];
        const selected = voiceSelect.value;
        for (const [group, engine] of [[expressive, 'qwen3-voice-design'], [system, 'macos']]) {
            const options = voices.filter(voice => voice.engine === engine).map(voice => {
                const option = new Option(voice.name, voice.id);
                option.dataset.language = voice.language;
                option.dataset.engine = engine;
                if (voice.continuity) option.dataset.continuity = 'true';
                return option;
            });
            group.replaceChildren(...options);
            group.hidden = !options.length;
        }
        voiceSelect.value = selected;
        state.ttsEngines = true;
    } catch (_) {
        state.dialogueIpaVoices = [];
        system.replaceChildren();
        expressive.replaceChildren();
        expressive.hidden = true;
        state.ttsEngines = null;
    } finally {
        refresh.disabled = false;
        refreshTTSVoiceAvailability();
    }
}

function refreshTTSVoiceAvailability() {
    if (state.ttsEngines === undefined) return;
    const voiceSelect = document.getElementById('tts-voice');
    const previousSelection = voiceSelect.value;
    const available = [...voiceSelect.options].filter(option => option.value && !option.disabled);
    voiceSelect.disabled = !available.length;
    if (!available.some(option => option.value === previousSelection)) {
        const local = available.filter(option => option.dataset.language);
        const locale = navigator.language || 'en-US';
        const preferredLanguage = locale.split('-')[0];
        const languageVoices = local.filter(option => option.dataset.language.split('-')[0] === preferredLanguage);
        const preferredVoice = {it: 'Alice', en: 'Samantha'}[preferredLanguage];
        const preferred = languageVoices.find(option => option.text === preferredVoice || option.text.startsWith(preferredVoice + ' ('));
        const neural = languageVoices.filter(option => option.dataset.engine === 'qwen3-voice-design' && option.value !== 'qwen3_it_paola');
        const natural = neural.find(option => option.dataset.language === locale) || neural[0];
        voiceSelect.value = (natural || preferred || languageVoices[0] || local[0] || available[0])?.value || '';
    }
    if (voiceSelect.value !== previousSelection) handleTTSVoiceChange();
    else renderTTSVoiceStatus();
}

function renderTTSVoiceStatus() {
    const voice = document.getElementById('tts-voice').value;
    const status = document.getElementById('tts-voice-status');
    document.getElementById('btn-generate-speech').disabled = !voice;
    if (voice.startsWith('personal_')) {
        status.textContent = 'This personal voice is processed locally on your Mac.';
    } else if (voice === 'qwen3_it_paola') {
        status.textContent = 'Eve speaks Italian on your Mac. Questions are paced gently while keeping their intonation.';
    } else if (voice.startsWith('qwen3_')) {
        status.textContent = 'Qwen3 VoiceDesign generates this expressive voice on your Mac.';
    } else if (voice) {
        status.textContent = 'Speech is generated on your Mac with this installed voice.';
    } else if (state.ttsEngines === undefined) {
        status.textContent = 'Checking voice availability…';
    } else if (state.ttsEngines === null) {
        status.textContent = 'Could not load macOS voices. Use Refresh voices to retry.';
    } else {
        status.textContent = 'No installed voices were found. Check voice downloads in macOS Accessibility settings, then refresh.';
    }
}

function selectedVoiceProfile() {
    const option = document.getElementById('tts-voice')?.selectedOptions?.[0];
    const profileId = option?.dataset?.profileId;
    return profileId ? state.voiceProfiles.find(profile => profile.id === profileId) || null : null;
}

function currentVoiceSettings() {
    const voice = document.getElementById('tts-voice')?.selectedOptions?.[0];
    return {
        language: selectedVoiceProfile()?.settings?.language || voice?.dataset.language || 'it',
        style: document.getElementById('tts-style').value,
        speed: Number.parseFloat(document.getElementById('tts-speed').value) / 100,
        pitch: Number.parseFloat(document.getElementById('tts-pitch').value) / 100,
        warmth: Number.parseFloat(document.getElementById('tts-warmth').value) / 100,
    };
}

function applyVoiceSettings(settings) {
    if (!settings) return;
    const style = document.getElementById('tts-style');
    if (settings.style && [...style.options].some(option => option.value === settings.style)) {
        style.value = settings.style;
    }
    for (const [id, value] of [
        ['tts-speed', settings.speed],
        ['tts-pitch', settings.pitch],
        ['tts-warmth', settings.warmth],
    ]) {
        const slider = document.getElementById(id);
        if (!slider || value === undefined) continue;
        slider.value = Math.round(Number.parseFloat(value) * 100);
        slider.nextElementSibling.textContent = slider.value + '%';
    }
}

async function loadVoiceProfiles(selectProfileId = null) {
    const group = document.getElementById('tts-personal-voices');
    const engineStatus = document.getElementById('clone-engine-status');
    if (!group) return;
    try {
        const response = await fetch('/api/voice-profiles', { cache: 'no-store' });
        if (!response.ok) throw new Error('Personal voice registry unavailable');
        const data = await response.json();
        state.voiceProfiles = data.profiles || [];
        state.voiceCloneAdapter = data.adapter || null;
        group.innerHTML = '';
        if (!state.voiceProfiles.length) {
            const empty = document.createElement('option');
            empty.disabled = true;
            empty.textContent = 'No personal voices yet';
            group.appendChild(empty);
        } else {
            for (const profile of state.voiceProfiles) {
                const option = document.createElement('option');
                option.value = `personal_${profile.id}`;
                option.dataset.profileId = profile.id;
                option.disabled = !profile.available;
                const progress = Math.round((profile.finetune_progress || 0) * 100);
                const profileState = profile.finetune_workflow === 'makemyvoice-managed'
                    ? `fine-tune data ${progress}%`
                    : 'zero-shot reference';
                option.textContent = `${profile.name} - Personal (${profile.seconds.toFixed(0)}s, ${profileState})${profile.available ? '' : ' - unavailable'}`;
                group.appendChild(option);
            }
        }
        if (engineStatus) {
            const adapter = state.voiceCloneAdapter || {};
            engineStatus.textContent = adapter.available
                ? `Runtime: ${adapter.backend} · MakeMyVoice ${adapter.version || ''} · ${adapter.execution}`
                : adapter.detail || 'MakeMyVoice runtime unavailable';
        }
        if (selectProfileId) {
            const option = [...group.querySelectorAll('option')].find(item => item.dataset.profileId === selectProfileId);
            if (option && !option.disabled) {
                document.getElementById('tts-voice').value = option.value;
                handleTTSVoiceChange();
            }
        }
        refreshTTSVoiceAvailability();
    } catch (error) {
        group.innerHTML = '<option value="" disabled>Personal voices unavailable</option>';
        if (engineStatus) engineStatus.textContent = error.message;
        refreshTTSVoiceAvailability();
    }
}

function handleTTSVoiceChange() {
    const profile = selectedVoiceProfile();
    const saveButton = document.getElementById('btn-save-voice-settings');
    const nameInput = document.getElementById('clone-profile-name');
    const status = document.getElementById('clone-status');
    if (profile) {
        applyVoiceSettings(profile.settings);
        if (saveButton) saveButton.style.display = '';
        if (nameInput) nameInput.value = profile.name;
        if (status) {
            const progress = Math.round((profile.finetune_progress || 0) * 100);
            const trainingState = profile.finetune_workflow !== 'makemyvoice-managed'
                ? 'reference improves with every sample · fine-tune hand-off not linked'
                : (profile.finetune_ready
                    ? 'fine-tune dataset ready for the MakeMyVoice training/QA workflow'
                    : `fine-tune dataset ${progress}%`);
            status.textContent = `${profile.samples} samples · ${profile.seconds.toFixed(1)}s · zero-shot ready · ${trainingState}`;
        }
    } else {
        if (saveButton) saveButton.style.display = 'none';
        if (status) status.textContent = 'Create a named reusable voice, or select one above to improve it.';
    }
    renderTTSVoiceStatus();
}

async function saveVoiceProfileSettings() {
    const profile = selectedVoiceProfile();
    if (!profile) return;
    const name = document.getElementById('clone-profile-name').value.trim() || profile.name;
    try {
        const response = await fetch(`/api/voice-profiles/${encodeURIComponent(profile.id)}`, {
            method: 'PATCH',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ name, settings: currentVoiceSettings() }),
        });
        const data = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(data.detail || 'Could not save voice settings');
        await loadVoiceProfiles(profile.id);
        showToast('success', `Settings saved for ${data.name}`);
    } catch (error) {
        showToast('error', error.message);
    }
}

async function handleCloneUpload(event) {
    const file = event.target.files[0];
    if (!file) return;

    if (!document.getElementById('clone-consent').checked) {
        showToast('warning', 'Confirm that you own or have permission to clone this voice');
        event.target.value = '';
        return;
    }

    const selected = selectedVoiceProfile();
    const enteredName = document.getElementById('clone-profile-name').value.trim();
    const name = enteredName || selected?.name || file.name.replace(/\.[^.]+$/, '');

    const formData = new FormData();
    formData.append('file', file);

    startActivity(
        selected ? `Improving Personal Voice (${selected.name})` : `Creating Personal Voice (${name})`,
        0,
        'indeterminate',
        'Local transcription, sample quality analysis and profile enrollment'
    );
    updateActivity('Uploading and analyzing the voice sample...');

    try {
        const res = await fetch('/api/upload', { method: 'POST', body: formData });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || 'Failed to upload voice sample');
        state.cloneVoiceFileId = data.file_id;
        updateActivity('Transcribing and selecting the cleanest speech segments...');
        const enrollResponse = await fetch('/api/voice-profiles/enroll', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                file_id: data.file_id,
                name,
                profile_id: selected?.id || null,
                transcript: document.getElementById('clone-transcript').value.trim(),
                consent_confirmed: true,
                settings: currentVoiceSettings(),
            }),
        });
        const enrolled = await enrollResponse.json().catch(() => ({}));
        if (!enrollResponse.ok) throw new Error(enrolled.detail || 'Voice enrollment failed');
        await loadVoiceProfiles(enrolled.id);
        document.getElementById('clone-status').textContent =
            `${enrolled.name}: ${enrolled.samples} samples, ${enrolled.seconds.toFixed(1)}s available`;
        stopActivity(true);
        showToast('success', `Personal voice “${enrolled.name}” is ready`);
    } catch (error) {
        stopActivity(false);
        showToast('error', error.message || 'Failed to enroll voice sample');
    } finally {
        event.target.value = '';
    }
}

// -- Expressive Mode helpers --

function toggleExpressiveMode(enabled) {
    const previewBtn = document.getElementById('btn-preview-rewrite');
    const previewArea = document.getElementById('tts-rewrite-preview');
    const genBtn = document.getElementById('btn-generate-speech');

    if (enabled) {
        previewBtn.style.display = 'inline-flex';
        genBtn.textContent = ' Generate Expressive Speech';
    } else {
        previewBtn.style.display = 'none';
        previewArea.style.display = 'none';
        genBtn.textContent = ' Generate Speech';
    }
}

async function previewRewrite() {
    const text = document.getElementById('tts-text').value.trim();
    if (!text) {
        showToast('warning', 'Enter text first');
        return;
    }

    const language = currentVoiceSettings().language;
    const style = document.getElementById('tts-style').value;

    const previewBtn = document.getElementById('btn-preview-rewrite');
    previewBtn.textContent = ' Rewriting...';
    previewBtn.disabled = true;

    try {
        const res = await fetch('/api/tts/rewrite', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ text, language, style }),
        });

        if (!res.ok) throw new Error('Rewrite failed');

        const data = await res.json();
        const previewArea = document.getElementById('tts-rewrite-preview');
        const previewText = document.getElementById('tts-rewrite-text');

        previewText.textContent = data.rewritten;
        previewArea.style.display = 'block';

        if (data.changed) {
            showToast('success', 'Text rewritten for expressive delivery');
        } else {
            showToast('info', 'Gemma unavailable - original text will be used');
        }
    } catch (e) {
        showToast('error', e.message);
    } finally {
        previewBtn.innerHTML = `${buttonIcon('search')}Preview`;
        previewBtn.disabled = false;
    }
}

async function synthesizeSpeech() {
    const voiceId = document.getElementById('tts-voice').value;
    if (!voiceId) return;
    const isExpressive = document.getElementById('tts-expressive')?.checked || false;

    // If expressive mode is on and there's rewritten text in the preview, use it
    const previewText = document.getElementById('tts-rewrite-text');
    const rewrittenVisible = document.getElementById('tts-rewrite-preview')?.style.display !== 'none';
    let text;

    if (isExpressive && rewrittenVisible && previewText?.textContent?.trim()) {
        // Use the (possibly user-edited) rewritten text directly
        text = previewText.textContent.trim();
    } else {
        text = document.getElementById('tts-text').value.trim();
    }

    if (!text) {
        showToast('warning', 'Please enter text to synthesize');
        return;
    }

    const voiceProfile = selectedVoiceProfile();
    const language = currentVoiceSettings().language;
    const engine = voiceProfile ? 'voice-clone' : (voiceId.startsWith('qwen3_') ? 'qwen3-voice-design' : 'macos');
    const engineLabel = voiceProfile
        ? `${voiceProfile.name} · ${voiceProfile.engine} (${voiceProfile.execution})`
        : (voiceId === 'qwen3_it_paola' ? 'Eve · Qwen3 Base · local'
            : engine === 'qwen3-voice-design' ? 'Qwen3 VoiceDesign · local' : 'macOS system voice');

    const label = isExpressive ? `Expressive Speech (${engineLabel})` : `Speech Synthesis (${engineLabel})`;
    startActivity(
        label,
        0,
        'indeterminate',
        voiceProfile
            ? 'Local MakeMyVoice inference; elapsed time is shown because the backend does not expose fractional progress'
            : 'Speech synthesis runs on this Mac'
    );

    if (isExpressive && !rewrittenVisible) {
        updateActivity('Gemma is rewriting your text...');
    } else {
        updateActivity(`Generating speech with ${engineLabel}...`);
    }

    try {
        const payload = {
            text: text,
            language: language,
            voice_id: voiceId,
            style: document.getElementById('tts-style').value,
            speed: Number.parseFloat(document.getElementById('tts-speed').value) / 100,
            pitch: Number.parseFloat(document.getElementById('tts-pitch').value) / 100,
            warmth: Number.parseFloat(document.getElementById('tts-warmth').value) / 100,
            clone_voice_file_id: null,
            voice_profile_id: voiceProfile?.id || null,
            // Only send expressive=true if we haven't already rewritten in the preview
            expressive: isExpressive && !rewrittenVisible,
            engine,
        };

        const res = await fetch('/api/tts/synthesize', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload),
        });

        if (!res.ok) {
            const err = await res.json().catch(() => ({}));
            throw new Error(err.detail || 'Speech synthesis failed');
        }

        const data = await res.json();
        const audio = document.getElementById('tts-audio');
        audio.src = data.audio_url;
        document.getElementById('tts-result').style.display = 'block';

        // Show engine badge
        const badge = document.getElementById('tts-engine-badge');
        if (badge) {
            const parts = [];
            const name = data.voice_profile_name || data.voice_name;
            if (name) parts.push(`Voice: ${name}`);
            parts.push(`Engine: ${data.engine === 'macos' ? 'macOS' : voiceId === 'qwen3_it_paola' ? 'Qwen3 Base'
                : data.engine === 'qwen3-voice-design' ? 'Qwen3 VoiceDesign' : data.engine}`);
            if (data.engine_version) parts.push(`v${data.engine_version}`);
            if (data.execution) parts.push(data.execution);
            if (data.voice_profile_name) parts.push(data.personal_model ? 'fine-tuned model' : 'zero-shot reference');
            if (data.expressive) parts.push('Expressive');
            parts.push(`${data.duration.toFixed(1)}s`);
            if (data.scene_count) {
                const scenes = data.scene_count === 1 ? 'scene' : 'scenes';
                parts.push(`${data.scene_count} timed ${scenes} · ${data.accelerated_scenes} sped up`);
            }
            badge.textContent = parts.join(' - ');
            badge.style.display = 'block';
        }

        // Show rewritten text if Gemma was used server-side
        if (data.rewritten_text && !rewrittenVisible) {
            const previewArea = document.getElementById('tts-rewrite-preview');
            const previewEl = document.getElementById('tts-rewrite-text');
            previewEl.textContent = data.rewritten_text;
            previewArea.style.display = 'block';
        }

        stopActivity(true);
        showToast('success', `Speech generated (${data.duration.toFixed(1)}s)`);

    } catch (e) {
        stopActivity(false);
        showToast('error', e.message);
    }
}

// ==========================================================
// Speaker Diarization
// ==========================================================

async function startDiarization() {
    if (!state.fileId) return;

    startActivity('Speaker Diarization');
    updateActivity('Analyzing speakers...', 0.1);

    try {
        const numSpeakers = Number.parseInt(document.getElementById('diarize-speakers').value) || null;

        const res = await fetch('/api/diarize', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                file_id: state.fileId,
                num_speakers: numSpeakers > 0 ? numSpeakers : null,
            }),
        });

        if (!res.ok) throw new Error('Diarization failed');

        const data = await res.json();
        renderDiarization(data);

        stopActivity(true);
        showToast('success', `Found ${data.total_speakers} speaker(s)`);

    } catch (e) {
        stopActivity(false);
        showToast('error', e.message);
    }
}

function renderDiarization(data) {
    document.getElementById('diarize-results').style.display = 'block';

    const colors = ['#7c3aed', '#06b6d4', '#f59e0b', '#10b981', '#ef4444', '#ec4899'];
    const totalDuration = state.duration || 1;
    const bar = document.getElementById('diarization-bar');

    let html = '';
    data.segments.forEach(seg => {
        const left = (seg.start / totalDuration) * 100;
        const width = ((seg.end - seg.start) / totalDuration) * 100;
        const speakerIdx = Number.parseInt(seg.speaker.replace('SPEAKER_', '')) || 0;
        const color = colors[speakerIdx % colors.length];

        html += `<div class="diarization-segment" style="left:${left}%;width:${width}%;background:${color}">${seg.speaker_label}</div>`;
    });
    bar.innerHTML = html;

    // Speaker stats
    const statsDiv = document.getElementById('speaker-stats');
    let statsHtml = '<div class="feature-grid">';
    Object.entries(data.speaker_stats).forEach(([speaker, stats], idx) => {
        const color = colors[idx % colors.length];
        statsHtml += `
            <div class="feature-item">
                <div class="feature-icon" style="background:${color}33;color:${color}">${svgIcon('user')}</div>
                <div class="feature-info">
                    <div class="feature-name">${speaker}</div>
                    <div class="feature-desc">${stats.total_duration}s - ${stats.segment_count} segments - ${stats.percentage}%</div>
                </div>
            </div>`;
    });
    statsHtml += '</div>';
    statsDiv.innerHTML = statsHtml;
}

// ==========================================================
// Watermarking
// ==========================================================

async function embedWatermark() {
    if (!state.fileId) return;

    const identifier = document.getElementById('watermark-id').value || '';

    try {
        const res = await fetch(`/api/watermark/${state.fileId}?identifier=${encodeURIComponent(identifier)}`, {
            method: 'POST',
        });
        if (!res.ok) throw new Error('Watermarking failed');

        const data = await res.json();
        document.getElementById('watermark-result').style.display = 'block';
        document.getElementById('watermark-result').innerHTML =
            `<div class="card" style="border-color:var(--success)"><div class="card-title">${svgIcon('check', 'icon-img inline-icon')}Watermark Embedded</div>
            <p class="text-sm text-muted mt-12">Invisible watermark has been embedded. <a href="${data.watermarked_url}" download style="color:var(--accent-primary-light)">Download watermarked file</a></p></div>`;

        showToast('success', 'Watermark embedded');
    } catch (e) {
        showToast('error', e.message);
    }
}

async function detectWatermark() {
    if (!state.fileId) return;

    try {
        const res = await fetch(`/api/watermark/detect/${state.fileId}`, { method: 'POST' });
        if (!res.ok) throw new Error('Detection failed');

        const data = await res.json();
        document.getElementById('watermark-result').style.display = 'block';

        if (data.watermark && data.watermark.detected) {
            document.getElementById('watermark-result').innerHTML =
                `<div class="card" style="border-color:var(--success)"><div class="card-title">${svgIcon('search', 'icon-img inline-icon')}Watermark Detected</div>
                <p class="text-sm mt-12">Method: ${escapeHtml(String(data.watermark.method))}</p>
                <p class="text-xs text-muted">Payload: ${escapeHtml(String(data.watermark.payload))}</p></div>`;
        } else {
            document.getElementById('watermark-result').innerHTML =
                `<div class="card" style="border-color:var(--warning)"><div class="card-title">No Watermark Found</div></div>`;
        }
    } catch (e) {
        showToast('error', e.message);
    }
}

// ==========================================================
// Presets
// ==========================================================

async function loadPresets() {
    try {
        const res = await fetch('/api/presets');
        if (!res.ok) return;

        const data = await res.json();
        state.workspacePresets = data.builtin || [];
        window.aemWorkspace?.refreshPresets();

        // Render built-in presets
        const builtinGrid = document.getElementById('builtin-presets');
        builtinGrid.innerHTML = (data.builtin || []).map(p => {
            // Calculate ETA for this preset (use 60s as reference)
            const presetETA = estimateFilterSetETA(p.options, 60);
            const etaBadge = presetETA.totalSeconds > 0
                ? `<div class="preset-card-eta" title="Tempo stimato per 1 min di audio"> ${formatETA(presetETA.totalSeconds)} per 1 min</div>`
                : '';
            const filterCount = Object.keys(p.options).filter(k => p.options[k] === true).length;
            return `
            <div class="preset-card" onclick="applyPreset(${JSON.stringify(p.options).replace(/"/g, '&quot;')}, '${p.id}')">
                <div class="preset-card-name">${p.name}</div>
                <div class="preset-card-desc">${p.description}</div>
                <div class="preset-card-meta">
                    <span class="preset-filter-count">${filterCount} filtri</span>
                    ${etaBadge}
                </div>
            </div>
        `;
        }).join('');

        // Render custom presets
        const customGrid = document.getElementById('custom-presets');
        if (data.custom && data.custom.length > 0) {
            customGrid.innerHTML = data.custom.map(p => `
                <div class="preset-card" onclick="loadAndApplyPreset('${p.id}')">
                    <div class="preset-card-name">${p.name}</div>
                    <div class="preset-card-desc">${p.description}</div>
                </div>
            `).join('');
        } else {
            customGrid.innerHTML = '<p class="text-sm text-muted">No custom presets saved yet.</p>';
        }
    } catch (e) {
        // Presets will load when backend is ready
    }
}

function applyPreset(presetOptions, presetId) {
    const preset = state.workspacePresets.find(item => item.id === presetId);
    if (preset) selectWorkspacePreset(preset);
    else setOptionsFromPreset(presetOptions);
    switchPanel('upload-panel', document.querySelector('[data-panel="upload-panel"]'));
    window.aemWorkspace?.selectStage('clean');
}

async function loadAndApplyPreset(presetId) {
    try {
        const res = await fetch(`/api/presets/${presetId}`);
        if (!res.ok) throw new Error('Preset not found');
        const data = await res.json();
        selectWorkspacePreset(data);
        switchPanel('upload-panel', document.querySelector('[data-panel="upload-panel"]'));
        window.aemWorkspace?.selectStage('clean');
    } catch (e) {
        showToast('error', e.message);
    }
}

async function saveCurrentAsPreset() {
    const name = prompt('Preset name:');
    if (!name) return;

    const description = prompt('Description (optional):') || '';

    try {
        const res = await fetch('/api/presets', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ name, description, options }),
        });
        if (!res.ok) throw new Error('Save failed');
        showToast('success', `Preset "${name}" saved`);
        void loadPresets();
    } catch (e) {
        showToast('error', e.message);
    }
}

// ==========================================================
// Batch Processing
// ==========================================================

function initBatchUpload() {
    const zone = document.getElementById('batch-upload-zone');
    const input = document.getElementById('batch-file-input');

    zone.addEventListener('click', (event) => {
        if (event.target !== input) input.click();
    });
    zone.addEventListener('keydown', (event) => {
        if (event.target !== zone || (event.key !== 'Enter' && event.key !== ' ')) return;
        event.preventDefault();
        input.click();
    });

    zone.addEventListener('dragover', (e) => { e.preventDefault(); zone.classList.add('drag-over'); });
    zone.addEventListener('dragleave', () => { zone.classList.remove('drag-over'); });

    zone.addEventListener('drop', (e) => {
        e.preventDefault();
        zone.classList.remove('drag-over');
        handleBatchFiles(e.dataTransfer.files).catch(() => showToast('error', 'Could not update the batch file list'));
    });

    input.addEventListener('change', (e) => {
        handleBatchFiles(e.target.files).catch(() => showToast('error', 'Could not update the batch file list'));
    });
}

async function handleBatchFiles(files) {
    const list = document.getElementById('batch-file-list');

    for (const file of files) {
        const formData = new FormData();
        formData.append('file', file);

        try {
            const res = await fetch('/api/upload', { method: 'POST', body: formData });
            const data = await res.json();
            state.batchFiles.push({ fileId: data.file_id, name: data.filename, status: 'pending' });
        } catch (e) {
            state.batchFiles.push({ fileId: null, name: file.name, status: 'error' });
        }
    }

    renderBatchList();
    document.getElementById('btn-batch-process').disabled = state.batchFiles.length === 0;
}

function renderBatchList() {
    const list = document.getElementById('batch-file-list');
    list.innerHTML = state.batchFiles.map((f, i) => `
        <div class="batch-file-item">
            <span>${i + 1}.</span>
            <span style="flex:1">${f.name}</span>
            <span class="batch-file-status ${f.status}">${f.status}</span>
        </div>
    `).join('');
}

async function startBatchProcessing() {
    const fileIds = state.batchFiles.filter(f => f.fileId).map(f => f.fileId);
    if (fileIds.length === 0) return;

    showToast('info', `Starting batch processing of ${fileIds.length} files...`);

    try {
        const res = await fetch('/api/batch', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ file_ids: fileIds, options }),
        });

        if (!res.ok) throw new Error('Batch start failed');

        const data = await res.json();
        // Poll for progress
        await pollBatchStatus(data.job_id);

    } catch (e) {
        showToast('error', e.message);
    }
}

async function pollBatchStatus(jobId) {
    const poll = async () => {
        try {
            const res = await fetch(`/api/batch/${jobId}`);
            const data = await res.json();

            // Update file statuses
            state.batchFiles.forEach(f => {
                if (f.fileId && data.results[f.fileId]) {
                    f.status = data.results[f.fileId].status;
                }
            });
            renderBatchList();

            if (data.status !== 'completed') {
                setTimeout(poll, 2000);
            } else {
                showToast('success', `Batch processing complete! ${data.processed_files}/${data.total_files} files done.`);
            }
        } catch (e) {
            showToast('error', 'Lost connection to batch job');
        }
    };
    await poll();
}

// ==========================================================
// Download & A/B Compare
// ==========================================================

function initReviewDeck() {
    setReviewWorkflowStage('diagnose');
    updateCapsulePrivacyLabel();
    void ensureComplianceTargets(false);
    document.addEventListener('keydown', handleReportModalKeydown);
}

function setReviewWorkflowStage(stage) {
    window.aemWorkspace?.selectStage({
        diagnose: 'clean',
        process: 'clean',
        review: 'review',
        deliver: 'export',
    }[stage]);
}

async function ensureComplianceTargets(showErrors = true) {
    if (state.complianceTargets.length) return true;
    try {
        const response = await fetch('/api/compliance-targets', { cache: 'no-store' });
        if (!response.ok) throw new Error(await readApiError(response, 'Delivery targets are unavailable'));
        const payload = await response.json();
        const targets = Array.isArray(payload.targets) ? payload.targets.filter(item => item && item.id && item.label) : [];
        if (!targets.length) throw new Error('No delivery targets are available');
        state.complianceTargets = targets;
        const select = document.getElementById('compliance-target');
        if (select) {
            const fragment = document.createDocumentFragment();
            targets.forEach((target) => {
                const option = document.createElement('option');
                option.value = String(target.id);
                option.textContent = String(target.label);
                fragment.appendChild(option);
            });
            select.replaceChildren(fragment);
            const preferred = targets.some(item => item.id === state.complianceTargetId)
                ? state.complianceTargetId : targets[0].id;
            state.complianceTargetId = preferred;
            select.value = preferred;
        }
        return true;
    } catch (error) {
        if (showErrors) setComplianceError(error.message);
        return false;
    }
}

async function activateReviewDeck(result = {}) {
    if (!state.fileId || !state.processedUrl) return;
    const formatSelect = document.getElementById('compliance-format');
    if (formatSelect) formatSelect.value = state.deliveryFormat;
    const deck = document.getElementById('download-bar');
    if (!deck) return;
    deck.classList.add('visible');
    setReviewWorkflowStage('review');
    document.getElementById('review-readiness').lastChild.textContent = 'Evidence loading';

    if (result.compliance_summary?.target_id) {
        state.complianceTargetId = result.compliance_summary.target_id;
        renderDeliveryCompliance(result.compliance_summary);
    }
    const targetsReady = await ensureComplianceTargets(true);
    if (!targetsReady || !state.fileId) return;
    const select = document.getElementById('compliance-target');
    if (select && Array.from(select.options).some(option => option.value === state.complianceTargetId)) {
        select.value = state.complianceTargetId;
    }
    await loadDeliveryCompliance();
}

function invalidateProcessedResult() {
    state.resultRequestId += 1;
    state.hasProcessed = false;
    state.processedRevision = null;
    state.processedUrl = null;
    state.processingReportUrl = null;
    state.currentReport = null;
    state.renderedRecipe = null;
    closeProcessingReport(false);
    stopPlayback();
    if (state.wavesurferProcessed) {
        state.wavesurferProcessed.destroy();
        state.wavesurferProcessed = null;
    }
    if (state.wavesurferOriginal) showWaveform('original');
    resetReviewDeck();
    return state.resultRequestId;
}

function resetReviewDeck() {
    state.complianceRequestId += 1;
    state.deliveryCompliance = null;
    state.complianceTargetId = 'podcast';
    state.blindAB = null;
    state.abMode = false;
    document.getElementById('download-bar')?.classList.remove('visible');
    document.getElementById('waveform-container')?.classList.remove('blind-review-active');
    const waveformLabel = document.querySelector('.waveform-label');
    if (waveformLabel) waveformLabel.textContent = 'Signal';
    const target = document.getElementById('compliance-target');
    if (target && Array.from(target.options).some(option => option.value === 'podcast')) target.value = 'podcast';
    const includeSource = document.getElementById('capsule-include-source');
    if (includeSource) includeSource.checked = false;
    setComplianceLoading('Awaiting a processed file…');
    resetBlindABControls();
    updateCapsulePrivacyLabel();
    const capsuleStatus = document.getElementById('capsule-status');
    if (capsuleStatus) capsuleStatus.className = 'capsule-status';
    setReviewWorkflowStage('diagnose');
}

function handleComplianceTargetChange(targetId) {
    if (!state.hasProcessed || !state.fileId) return;
    state.complianceTargetId = String(targetId || 'podcast');
    void loadDeliveryCompliance();
}

async function loadDeliveryCompliance() {
    if (!state.fileId || !state.hasProcessed) return;
    const requestId = ++state.complianceRequestId;
    const fileId = state.fileId;
    const targetId = state.complianceTargetId;
    const revision = state.processedRevision;
    const version = state.processedVersion;
    const format = state.deliveryFormat;
    setComplianceLoading(`Measuring the current ${format.toUpperCase()} export…`);
    try {
        const response = await fetch(`/api/compliance/${encodeURIComponent(fileId)}?target_id=${encodeURIComponent(targetId)}&format=${format}&version=${version}&revision=${revision}`, { cache: 'no-store' });
        if (!response.ok) throw new Error(await readApiError(response, 'Compliance guidance is unavailable'));
        const compliance = await response.json();
        if (requestId !== state.complianceRequestId || fileId !== state.fileId || targetId !== state.complianceTargetId || revision !== state.processedRevision || format !== state.deliveryFormat) return;
        renderDeliveryCompliance(compliance);
        document.getElementById('review-readiness').lastChild.textContent = `${format.toUpperCase()} review ready`;
        return compliance;
    } catch (error) {
        if (requestId !== state.complianceRequestId) return;
        setComplianceError(error.message);
    }
}

function setComplianceLoading(message) {
    const status = document.getElementById('compliance-status');
    if (!status) return;
    status.className = 'evidence-status is-loading';
    status.querySelector('strong').textContent = 'Measuring';
    document.getElementById('compliance-summary').textContent = message;
    ['metric-loudness', 'metric-true-peak', 'metric-clipping', 'metric-sample-rate'].forEach((id) => {
        const element = document.getElementById(id);
        if (element) element.textContent = '-';
    });
    const rules = document.getElementById('compliance-rules');
    if (rules) rules.innerHTML = '<li class="is-loading">Awaiting measured rules.</li>';
}

function setComplianceError(message) {
    state.deliveryCompliance = null;
    const status = document.getElementById('compliance-status');
    if (!status) return;
    status.className = 'evidence-status is-error';
    status.querySelector('strong').textContent = 'Unavailable';
    document.getElementById('compliance-summary').textContent = message || 'Compliance guidance could not be loaded.';
    const rules = document.getElementById('compliance-rules');
    if (rules) rules.innerHTML = '<li class="is-fail"><strong>Check unavailable</strong><span>Try another target</span></li>';
    document.getElementById('review-readiness').lastChild.textContent = 'Review needs attention';
}

function formatEvidenceNumber(value, digits = 2) {
    if (value === null || value === undefined || !Number.isFinite(Number(value))) return '-';
    return Number(value).toLocaleString(undefined, { maximumFractionDigits: digits, minimumFractionDigits: digits });
}

function formatComplianceRule(rule) {
    const measured = rule.measured === null || rule.measured === undefined
        ? 'Not measured' : `${formatEvidenceNumber(rule.measured, Number.isInteger(Number(rule.measured)) ? 0 : 2)} ${rule.unit || ''}`.trim();
    let target = '';
    if (rule.target !== undefined) target = `Target ${rule.target} ±${rule.tolerance} ${rule.unit || ''}`;
    else if (rule.ceiling !== undefined) target = `Ceiling ${rule.ceiling} ${rule.unit || ''}`;
    else if (rule.floor !== undefined) target = `Minimum ${rule.floor} ${rule.unit || ''}`;
    return `${measured}${target ? ` · ${target}` : ''}`;
}

function renderDeliveryCompliance(compliance) {
    if (!compliance || typeof compliance !== 'object') return;
    state.deliveryCompliance = compliance;
    if (compliance.target_id) state.complianceTargetId = String(compliance.target_id);
    const statusName = ['pass', 'warn', 'fail'].includes(compliance.status) ? compliance.status : 'warn';
    const status = document.getElementById('compliance-status');
    status.className = `evidence-status is-${statusName}`;
    status.querySelector('strong').textContent = statusName;
    const counts = compliance.summary || {};
    document.getElementById('compliance-summary').textContent = `${String(compliance.format || '').toUpperCase()} · ${Number(counts.pass || 0)} pass · ${Number(counts.warn || 0)} warn · ${Number(counts.fail || 0)} fail · Revision ${(compliance.revision || '').slice(0, 8)}`;

    const measurements = compliance.measurements || {};
    document.getElementById('metric-loudness').textContent = formatEvidenceNumber(measurements.integrated_loudness_lufs);
    document.getElementById('metric-true-peak').textContent = formatEvidenceNumber(measurements.estimated_true_peak_dbtp);
    document.getElementById('metric-clipping').textContent = formatEvidenceNumber(measurements.clipped_sample_count, 0);
    document.getElementById('metric-sample-rate').textContent = formatEvidenceNumber(measurements.sample_rate_hz, 0);

    const rules = Array.isArray(compliance.rules) ? compliance.rules : [];
    const rulesElement = document.getElementById('compliance-rules');
    rulesElement.innerHTML = rules.length ? rules.map((rule) => {
        const ruleStatus = ['pass', 'warn', 'fail'].includes(rule.status) ? rule.status : 'warn';
        return `<li class="is-${ruleStatus}"><strong>${escapeHtml(String(rule.label || rule.id || 'Rule'))}</strong><span>${escapeHtml(formatComplianceRule(rule))}</span></li>`;
    }).join('') : '<li class="is-warn"><strong>No rule detail returned</strong><span>Review the processing report</span></li>';
    document.getElementById('compliance-disclaimer').textContent = compliance.disclaimer || 'Local workflow guidance only. This is not regulatory or third-party certification.';
}

function randomBlindMapping() {
    let swap;
    if (window.crypto?.getRandomValues) {
        const value = new Uint32Array(1);
        window.crypto.getRandomValues(value);
        swap = Boolean(value[0] & 1);
    } else {
        swap = (globalThis.crypto.getRandomValues(new Uint8Array(1))[0] & 1) === 1;
    }
    return swap ? { A: 'processed', B: 'original' } : { A: 'original', B: 'processed' };
}

function resetBlindABControls() {
    document.getElementById('ab-reveal')?.setAttribute('hidden', '');
    document.querySelectorAll('[data-ab-choice], #btn-listen-a, #btn-listen-b').forEach(button => { button.disabled = true; });
    document.querySelectorAll('.blind-listen-button').forEach(button => button.classList.remove('is-playing'));
    const start = document.getElementById('btn-start-ab');
    if (start) {
        start.disabled = false;
        start.innerHTML = `${buttonIcon('repeat')}Start blind round`;
    }
    const indicator = document.getElementById('ab-round-indicator');
    if (indicator) indicator.textContent = 'Not started';
    const feedback = document.getElementById('ab-feedback');
    if (feedback) feedback.textContent = 'A/B preference is subjective, not a quality score.';
}

function startBlindABRound() {
    if (!state.hasProcessed || !state.wavesurferOriginal || !state.wavesurferProcessed) {
        showToast('warning', 'Process audio first to start a blind round');
        return;
    }
    stopPlayback();
    state.blindAB = { mapping: randomBlindMapping(), status: 'open', decision: null };
    state.abMode = true;
    document.getElementById('waveform-container')?.classList.add('blind-review-active');
    const waveformLabel = document.querySelector('.waveform-label');
    if (waveformLabel) waveformLabel.textContent = 'Blind listening active';
    document.getElementById('ab-reveal').hidden = true;
    document.querySelectorAll('[data-ab-choice], #btn-listen-a, #btn-listen-b').forEach(button => { button.disabled = false; });
    document.querySelectorAll('.blind-listen-button').forEach(button => button.classList.remove('is-playing'));
    document.getElementById('ab-round-indicator').textContent = 'Round open';
    document.getElementById('ab-feedback').textContent = 'Listen to both slots, then save one subjective choice.';
    document.getElementById('btn-start-ab').innerHTML = `${buttonIcon('repeat')}New randomized round`;
}

function listenBlindSlot(slot) {
    if (!state.blindAB || state.blindAB.status !== 'open' || !['A', 'B'].includes(slot)) return;
    const version = state.blindAB.mapping[slot];
    stopPlayback();
    showWaveform(version);
    const waveform = version === 'processed' ? state.wavesurferProcessed : state.wavesurferOriginal;
    const playback = waveform?.play();
    if (playback?.catch) playback.catch(() => {});
    document.querySelectorAll('.blind-listen-button').forEach(button => button.classList.remove('is-playing'));
    document.getElementById(`btn-listen-${slot.toLowerCase()}`)?.classList.add('is-playing');
    document.getElementById('ab-feedback').textContent = `Listening to slot ${slot}. Mapping remains hidden.`;
}

function setBlindDecisionBusy(busy) {
    document.querySelectorAll('[data-ab-choice], #btn-listen-a, #btn-listen-b').forEach(button => { button.disabled = busy; });
    const start = document.getElementById('btn-start-ab');
    if (start) start.disabled = busy;
}

async function submitBlindDecision(slot) {
    if (!state.fileId || !state.blindAB || state.blindAB.status !== 'open' || !['A', 'B', 'tie'].includes(slot)) return;
    const round = state.blindAB;
    const revision = state.processedRevision;
    const mapping = { ...round.mapping };
    const selectedVersion = slot === 'tie' ? 'no_difference' : mapping[slot];
    const blindSlot = slot;
    setBlindDecisionBusy(true);
    document.getElementById('ab-feedback').textContent = 'Saving the decision locally…';
    try {
        const response = await fetch(`/api/reviews/${encodeURIComponent(state.fileId)}/blind-ab`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                selected_version: selectedVersion,
                blind_slot: blindSlot,
                target_id: state.complianceTargetId,
                output_version: state.processedVersion,
                revision: state.processedRevision,
            }),
        });
        if (!response.ok) throw new Error(await readApiError(response, 'The A/B decision could not be saved'));
        const record = await response.json();
        if (state.blindAB !== round || revision !== state.processedRevision) return;
        state.blindAB.status = 'saved';
        state.blindAB.decision = record;
        state.abMode = false;
        stopPlayback();
        document.getElementById('waveform-container')?.classList.remove('blind-review-active');
        const waveformLabel = document.querySelector('.waveform-label');
        if (waveformLabel) waveformLabel.textContent = 'Signal';
        showWaveform(selectedVersion === 'no_difference' ? 'processed' : selectedVersion);

        const selectedLabel = selectedVersion === 'no_difference'
            ? 'No audible difference selected'
            : `Slot ${slot} selected · ${selectedVersion === 'processed' ? 'Processed' : 'Original'}`;
        document.getElementById('ab-reveal-choice').textContent = selectedLabel;
        document.getElementById('ab-reveal-mapping').textContent = `Mapping revealed: A was ${mapping.A}; B was ${mapping.B}.`;
        document.getElementById('ab-reveal').hidden = false;
        document.getElementById('ab-round-indicator').textContent = 'Saved + revealed';
        document.getElementById('ab-feedback').textContent = 'Preference persisted as local review evidence.';
        document.querySelectorAll('[data-ab-choice], #btn-listen-a, #btn-listen-b').forEach(button => { button.disabled = true; });
        const startButton = document.getElementById('btn-start-ab');
        startButton.disabled = false;
        startButton.innerHTML = `${buttonIcon('repeat')}Start fresh round`;
        showToast('success', 'Blind A/B decision saved and mapping revealed');
    } catch (error) {
        setBlindDecisionBusy(false);
        document.getElementById('ab-feedback').textContent = `${error.message}. Mapping remains hidden.`;
        showToast('error', error.message);
    }
}

function updateCapsulePrivacyLabel() {
    const includeSource = Boolean(document.getElementById('capsule-include-source')?.checked);
    const status = document.getElementById('capsule-status');
    if (!status) return;
    status.className = 'capsule-status';
    status.textContent = includeSource ? 'Original audio will be included in this export.' : 'Original audio excluded.';
}

function capsuleFilename(contentDisposition, fallback) {
    let filename = '';
    if (contentDisposition) {
        const encoded = contentDisposition.match(/filename\*=UTF-8''([^;]+)/i);
        const quoted = contentDisposition.match(/filename="([^"]+)"/i);
        const plain = contentDisposition.match(/filename=([^;]+)/i);
        try {
            if (encoded) filename = decodeURIComponent(encoded[1].trim());
        } catch (_) {
            filename = '';
        }
        if (!filename && quoted) filename = quoted[1];
        if (!filename && plain) filename = plain[1].trim();
    }
    const safe = String(filename || fallback)
        .split(/[\\/]/).pop()
        .replace(/[\u0000-\u001f\u007f<>:"|?*]/g, '-')
        .trim();
    return safe || fallback;
}

async function exportProjectCapsule() {
    if (!state.fileId || !state.hasProcessed) {
        showToast('warning', 'Process audio before exporting a capsule');
        return;
    }
    const button = document.getElementById('btn-export-capsule');
    const status = document.getElementById('capsule-status');
    const includeSource = Boolean(document.getElementById('capsule-include-source')?.checked);
    button.disabled = true;
    button.innerHTML = `${buttonIcon('package')}Building ZIP…`;
    status.className = 'capsule-status';
    status.textContent = 'Collecting local evidence and calculating the manifest…';
    try {
        const response = await fetch(`/api/projects/${encodeURIComponent(state.fileId)}/export`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ include_source: includeSource, target_id: state.complianceTargetId, output_version: state.processedVersion, revision: state.processedRevision, format: state.deliveryFormat }),
        });
        if (!response.ok) throw new Error(await readApiError(response, 'Project Capsule export failed'));
        const blob = await response.blob();
        const fallback = `AudioEnhancerMAX-${state.fileId}-project-capsule.zip`;
        const filename = capsuleFilename(response.headers.get('Content-Disposition'), fallback);
        const url = URL.createObjectURL(blob);
        const anchor = document.createElement('a');
        anchor.href = url;
        anchor.download = filename;
        document.body.appendChild(anchor);
        anchor.click();
        anchor.remove();
        window.setTimeout(() => URL.revokeObjectURL(url), 0);
        status.className = 'capsule-status is-success';
        status.textContent = `${filename} downloaded${includeSource ? ' with original audio.' : ' without original audio.'}`;
        setReviewWorkflowStage('deliver');
        showToast('success', 'Project Capsule downloaded');
    } catch (error) {
        status.className = 'capsule-status is-error';
        status.textContent = error.message;
        showToast('error', error.message);
    } finally {
        button.disabled = false;
        button.innerHTML = `${buttonIcon('package')}Export ZIP capsule`;
    }
}

async function readApiError(response, fallback) {
    try {
        const contentType = response.headers.get('Content-Type') || '';
        if (contentType.includes('application/json')) {
            const payload = await response.json();
            return payload.detail || payload.message || fallback;
        }
        const text = await response.text();
        return text || fallback;
    } catch (_) {
        return fallback;
    }
}

function downloadOriginal() {
    if (!state.fileId || state.isProcessing || state.isImporting) return;
    const anchor = document.createElement('a');
    anchor.href = `/api/download/${encodeURIComponent(state.fileId)}?version=original`;
    anchor.download = state.fileName;
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    window.aemWorkspace?.refreshHistory({followDownload: true});
}

async function downloadFile(format) {
    if (!state.fileId || !state.hasProcessed || state.isProcessing || state.isImporting || !state.processedRevision) return;
    const fileId = state.fileId;
    const revision = state.processedRevision;
    state.deliveryFormat = format;
    document.getElementById('compliance-format').value = format;
    const compliance = await loadDeliveryCompliance();
    if (!compliance || fileId !== state.fileId || revision !== state.processedRevision || state.isProcessing) return;
    const anchor = document.createElement('a');
    anchor.href = `/api/download/${fileId}?format=${format}&version=${state.processedVersion}&revision=${revision}`;
    anchor.download = `AudioEnhancerMAX_${fileId}.${format}`;
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    window.aemWorkspace?.refreshHistory({followDownload: true});
}

function handleComplianceFormatChange(format) {
    if (!state.hasProcessed || state.isProcessing) return;
    state.deliveryFormat = format;
    void loadDeliveryCompliance();
}

async function downloadProcessingReport() {
    if (!state.processingReportUrl || !state.fileId) return;
    const reportUrl = state.processingReportUrl;
    const fileId = state.fileId;
    const isCurrent = () => reportUrl === state.processingReportUrl && fileId === state.fileId;
    try {
        const response = await fetch(reportUrl, { cache: 'no-store' });
        if (!response.ok) throw new Error('Quality report is unavailable');
        const blob = await response.blob();
        if (!isCurrent()) return;
        const url = URL.createObjectURL(blob);
        const anchor = document.createElement('a');
        anchor.href = url;
        anchor.download = `AudioEnhancerMAX-${fileId}-quality-report.json`;
        document.body.appendChild(anchor);
        anchor.click();
        anchor.remove();
        setTimeout(() => URL.revokeObjectURL(url), 30000);
        showToast('success', 'Local quality report downloaded');
    } catch (error) {
        if (isCurrent()) showToast('error', error.message);
    }
}

async function openProcessingReport() {
    if (!state.processingReportUrl || !state.fileId) return;
    const reportUrl = state.processingReportUrl;
    const fileId = state.fileId;
    const isCurrent = () => reportUrl === state.processingReportUrl && fileId === state.fileId;
    try {
        const response = await fetch(reportUrl, { cache: 'no-store' });
        if (!response.ok) throw new Error('Quality report is unavailable');
        const report = await response.json();
        if (!isCurrent()) return;
        state.currentReport = report;
        renderProcessingReport(report);
        const modal = document.getElementById('report-modal');
        if (modal.hidden) reportReturnFocus = document.activeElement;
        modal.hidden = false;
        document.body.classList.add('report-open');
        modal.querySelector('.report-sheet-header button')?.focus();
    } catch (error) {
        if (isCurrent()) showToast('error', error.message);
    }
}

function closeProcessingReport(restoreFocus = true) {
    const modal = document.getElementById('report-modal');
    if (!modal || modal.hidden) return;
    modal.hidden = true;
    document.body.classList.remove('report-open');
    if (restoreFocus && reportReturnFocus instanceof HTMLElement && document.contains(reportReturnFocus)) reportReturnFocus.focus();
    reportReturnFocus = null;
}

function handleReportModalKeydown(event) {
    const modal = document.getElementById('report-modal');
    if (!modal || modal.hidden) return;
    if (event.key === 'Escape') {
        event.preventDefault();
        closeProcessingReport();
        return;
    }
    if (event.key !== 'Tab') return;
    const focusable = Array.from(modal.querySelectorAll('button:not([disabled]):not([tabindex="-1"]), a[href], input:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex="-1"])'))
        .filter(element => element.getClientRects().length > 0);
    if (!focusable.length) return;
    const first = focusable[0];
    const last = focusable[focusable.length - 1];
    if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
    }
}

function renderProcessingReport(report) {
    const content = document.getElementById('report-content');
    if (!content) return;
    const input = report.input || {};
    const output = report.output || {};
    const privacy = report.privacy || {};
    const pipeline = report.pipeline || [];
    const warnings = report.warnings || [];
    const edits = report.speech_edits;
    const profile = report.options?.output_profile;
    const overrides = report.options?.output_profile_overrides || {};
    const compliance = state.deliveryCompliance || report.delivery_compliance;
    const provenance = report.provenance;
    const issueList = (output.issues || []).map(issue => `<li>${escapeHtml(issue.label || issue.id || String(issue))}</li>`).join('');
    const complianceRules = Array.isArray(compliance?.rules) ? compliance.rules.map((rule) => {
        const ruleStatus = ['pass', 'warn', 'fail'].includes(rule.status) ? rule.status : 'warn';
        return `<li><span class="report-rule-status is-${ruleStatus}">${escapeHtml(ruleStatus)}</span><strong>${escapeHtml(String(rule.label || rule.id || 'Rule'))}</strong><span>${escapeHtml(formatComplianceRule(rule))}</span></li>`;
    }).join('') : '';
    const provenanceItems = provenance ? [
        ['Source', provenance.source],
        ['Processed output', provenance.processed_output],
    ].filter(([, item]) => item).map(([label, item]) => `<li><strong>${escapeHtml(label)} · ${escapeHtml(String(item.name || 'artifact'))}</strong><code>${escapeHtml(String(item.sha256 || 'Hash unavailable'))}</code></li>`).join('') : '';
    content.innerHTML = `
        <section class="report-hero">
            <div><span>AudioEnhancerMAX ${escapeHtml(report.app_version || '')}</span><strong>${escapeHtml(report.file_id || '')}</strong></div>
            <time>${escapeHtml(new Date(report.created_at).toLocaleString())}</time>
        </section>
        <section class="report-score-grid">
            <div><span>Input score</span><strong>${escapeHtml(String(input.quality_score ?? '-'))}</strong><small>${escapeHtml(input.quality_grade || '')}</small></div>
            <div><span>Output score</span><strong>${escapeHtml(String(output.quality_score ?? '-'))}</strong><small>${escapeHtml(output.quality_grade || '')}</small></div>
            <div><span>Processing</span><strong>${escapeHtml(privacy.processing_location || 'unknown')}</strong><small>${privacy.audio_transmitted ? 'Trusted-LAN transmission used' : 'No audio transmission recorded'}</small></div>
            <div><span>Elapsed</span><strong>${report.elapsed_seconds == null ? '-' : `${Number(report.elapsed_seconds).toFixed(2)}s`}</strong><small>${pipeline.length} pipeline step(s)</small></div>
        </section>
        <section class="report-section">
            <h3>Pipeline evidence</h3>
            <div class="report-pipeline">${pipeline.length ? pipeline.map(item => `
                <article><span>${escapeHtml(item.step)}</span><strong>${escapeHtml(item.label)}</strong><small>${escapeHtml(item.mode)}${item.version ? ` · v${escapeHtml(item.version)}` : ''}</small></article>`).join('') : '<p>No DSP step was applied; this was an export-only render.</p>'}</div>
        </section>
        <section class="report-two-column">
            <div class="report-section"><h3>Privacy boundaries</h3><dl>
                <dt>Optional external services allowed</dt><dd>${privacy.external_services_allowed ? 'Yes' : 'No'}</dd>
                <dt>External service used by this job</dt><dd>${privacy.external_service_used_by_this_job ? 'Yes' : 'No'}</dd>
                <dt>Local Ollama allowed</dt><dd>${privacy.ollama_editorial_allowed ? 'Yes' : 'No'}</dd>
                <dt>Trusted LAN allowed</dt><dd>${privacy.trusted_lan_processing_allowed ? 'Yes' : 'No'}</dd>
            </dl></div>
            <div class="report-section"><h3>Delivery</h3><dl>
                <dt>Profile</dt><dd>${escapeHtml(profile || 'Custom')}</dd>
                <dt>Manual overrides</dt><dd>${escapeHtml(Object.keys(overrides).length ? JSON.stringify(overrides) : 'None')}</dd>
                <dt>Warnings</dt><dd>${warnings.length}</dd>
                ${edits ? `<dt>Approved speech edits</dt><dd>${edits.approved_count} / ${edits.candidate_count}</dd>` : ''}
            </dl></div>
        </section>
        ${compliance ? `<section class="report-section report-compliance"><h3>Delivery compliance · ${escapeHtml(String(compliance.target_label || compliance.target_id || 'Current target'))}</h3><dl>
            <dt>Guidance status</dt><dd><span class="report-rule-status is-${['pass', 'warn', 'fail'].includes(compliance.status) ? compliance.status : 'warn'}">${escapeHtml(String(compliance.status || 'unknown'))}</span></dd>
            <dt>Integrated loudness</dt><dd>${escapeHtml(formatEvidenceNumber(compliance.measurements?.integrated_loudness_lufs))} LUFS</dd>
            <dt>Estimated true peak</dt><dd>${escapeHtml(formatEvidenceNumber(compliance.measurements?.estimated_true_peak_dbtp))} dBTP</dd>
            <dt>Clipped samples</dt><dd>${escapeHtml(formatEvidenceNumber(compliance.measurements?.clipped_sample_count, 0))}</dd>
            <dt>Sample rate</dt><dd>${escapeHtml(formatEvidenceNumber(compliance.measurements?.sample_rate_hz, 0))} Hz</dd>
        </dl>${complianceRules ? `<ul class="report-compliance-rules">${complianceRules}</ul>` : ''}<p>${escapeHtml(String(compliance.disclaimer || 'Local workflow guidance only; not a certification.'))}</p></section>` : ''}
        ${provenanceItems ? `<section class="report-section"><h3>Artifact provenance · ${escapeHtml(String(provenance.hash_algorithm || 'SHA-256'))}</h3><ul class="report-provenance-list">${provenanceItems}</ul></section>` : ''}
        <section class="report-section"><h3>Output findings</h3>${issueList ? `<ul>${issueList}</ul>` : '<p>No signal-derived issue remains above the configured thresholds.</p>'}</section>
        ${warnings.length ? `<section class="report-section report-warnings"><h3>Warnings &amp; limitations</h3><ul>${warnings.map(item => `<li>${escapeHtml(item)}</li>`).join('')}</ul></section>` : ''}
        <p class="report-interpretation">${escapeHtml(report.interpretation || '')}</p>`;
}

function compareAB() {
    startBlindABRound();
}

// ==========================================================
// UI Utilities
// ==========================================================

function showLoading(text = 'Processing...') {
    // If activity system is not running, show simple overlay
    if (!activity.active) {
        document.getElementById('loading-text').textContent = text;
        document.getElementById('loading-overlay').classList.add('visible');
    }
}

function hideLoading() {
    if (!activity.active) {
        document.getElementById('loading-overlay').classList.remove('visible');
    }
}

let workspaceNoticeTimeout;

function clearWorkspaceNotice() {
    clearTimeout(workspaceNoticeTimeout);
    const notice = document.getElementById('studio-session-notice');
    if (notice) {
        notice.hidden = true;
        notice.textContent = '';
    }
}

function showToast(type, message) {
    const notice = document.getElementById('studio-session-notice');
    if (notice && state.fileId && document.getElementById('upload-panel')?.classList.contains('active')) {
        clearTimeout(workspaceNoticeTimeout);
        notice.textContent = String(message || '');
        notice.dataset.notice = type;
        notice.hidden = false;
        workspaceNoticeTimeout = setTimeout(() => { notice.hidden = true; }, 7000);
        return;
    }
    const container = document.getElementById('toast-container');
    while (container.childElementCount >= 2) container.firstElementChild.remove();
    const toast = document.createElement('div');
    toast.className = `toast ${type}`;

    const icons = { success: svgIcon('check', 'icon-img toast-icon-svg'), error: svgIcon('cross', 'icon-img toast-icon-svg'), warning: svgIcon('warning', 'icon-img toast-icon-svg'), info: svgIcon('info', 'icon-img toast-icon-svg') };
    const icon = document.createElement('span');
    icon.setAttribute('aria-hidden', 'true');
    icon.innerHTML = icons[type] || '-';
    const text = document.createElement('span');
    text.textContent = String(message || '');
    toast.append(icon, text);

    container.appendChild(toast);

    setTimeout(() => {
        toast.style.opacity = '0';
        toast.style.transform = 'translateX(20px)';
        setTimeout(() => toast.remove(), 300);
    }, 4000);
}

function formatDuration(seconds) {
    if (!seconds || Number.isNaN(Number(seconds))) return '0:00';
    const m = Math.floor(seconds / 60);
    const s = Math.floor(seconds % 60);
    return `${m}:${s.toString().padStart(2, '0')}`;
}

function formatFileSize(bytes) {
    if (bytes < 1024) return bytes + ' B';
    if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + ' KB';
    return (bytes / (1024 * 1024)).toFixed(1) + ' MB';
}

// ==========================================================
// Edge Cluster Management
// ==========================================================

let clusterPollInterval = null;

function startClusterPolling() {
    void pollClusterStatus();
    clusterPollInterval = setInterval(pollClusterStatus, 5000);
}

async function pollClusterStatus() {
    try {
        const res = await fetch('/api/cluster/status');
        if (!res.ok) return;
        const data = await res.json();
        updateClusterUI(data);
    } catch (e) {
        // Silently fail - cluster polling is non-critical
    }
}

async function refreshCluster() {
    const button = document.getElementById('cluster-enable-button');
    const discoveryStatus = document.getElementById('cluster-discovery-status');
    button.disabled = true;
    try {
        const enableRes = await fetch('/api/cluster/enable', { method: 'POST' });
        if (!enableRes.ok) throw new Error(await readApiError(enableRes, 'Discovery could not be enabled'));
        const res = await fetch('/api/cluster/health-check', { method: 'POST' });
        if (!res.ok) throw new Error(await readApiError(res, 'Worker refresh failed'));
        updateClusterUI(await res.json());
        showToast('info', 'Legacy worker discovery is active');
    } catch (error) {
        if (discoveryStatus) discoveryStatus.textContent = error.message;
        showToast('error', error.message);
    } finally {
        button.disabled = false;
    }
}

let legacyWorkerSnapshot = null;

function updateClusterUI(data) {
    const { workers, online_workers } = data;
    const enableButton = document.getElementById('cluster-enable-button');
    const discoveryStatus = document.getElementById('cluster-discovery-status');
    const discoveryText = data.enabled ? 'Discovery active' : 'Discovery off';
    if (discoveryStatus && discoveryStatus.textContent !== discoveryText) {
        discoveryStatus.textContent = discoveryText;
    }
    if (enableButton && enableButton.dataset.enabled !== String(data.enabled)) {
        enableButton.dataset.enabled = String(data.enabled);
        enableButton.innerHTML = data.enabled
            ? `${buttonIcon('refresh')}Refresh workers`
            : `${buttonIcon('power')}Enable discovery`;
    }

    const badge = document.getElementById('cluster-badge');
    const label = document.getElementById('cluster-label');
    const sidebarBadge = document.getElementById('sidebar-cluster-count');
    badge.style.display = online_workers > 0 ? '' : 'none';
    label.textContent = `${online_workers} worker${online_workers === 1 ? '' : 's'}`;
    if (sidebarBadge) {
        sidebarBadge.style.display = online_workers > 0 ? '' : 'none';
        sidebarBadge.textContent = online_workers;
    }

    // Paired mobile companions are shown in the pairing section.
    const legacyWorkers = workers.filter(worker => !worker.mobile_id);
    const legacyOnline = legacyWorkers.filter(worker => worker.status === 'online' || worker.status === 'busy').length;
    document.getElementById('cluster-worker-count').textContent = `${legacyOnline} connected`;

    const snapshot = JSON.stringify(legacyWorkers.map(({last_seen, ...worker}) => worker));
    if (snapshot === legacyWorkerSnapshot) return;
    legacyWorkerSnapshot = snapshot;
    const list = document.getElementById('cluster-workers-list');
    const empty = document.getElementById('cluster-empty');
    // Keep the empty state and avoid rebuilding unchanged cards on each poll.
    empty.hidden = legacyWorkers.length > 0;
    list.querySelectorAll('.cluster-node.worker-node').forEach(card => card.remove());
    list.append(...legacyWorkers.map(createWorkerCard));
}

function createWorkerCard(worker) {
    const card = document.createElement('article');
    card.className = 'cluster-node worker-node';

    const header = document.createElement('div');
    header.className = 'cluster-node-header';
    const name = document.createElement('h4');
    name.className = 'cluster-node-name';
    name.textContent = worker.name || worker.device_model || 'Legacy worker';
    const status = document.createElement('span');
    status.className = 'cluster-node-role worker';
    status.textContent = {online: 'Online', busy: 'Processing', offline: 'Offline'}[worker.status] || 'Status unknown';
    const remove = document.createElement('button');
    remove.type = 'button';
    remove.className = 'btn btn-xs btn-ghost';
    remove.textContent = 'Remove';
    remove.setAttribute('aria-label', `Remove ${name.textContent}`);
    remove.addEventListener('click', () => removeWorker(worker.ip, worker.port));
    header.append(name, status, remove);

    const stats = document.createElement('dl');
    stats.className = 'cluster-node-stats';
    const displayed = [
        ['Address', `${worker.ip}:${worker.port}`],
        ['Completed chunks', worker.tasks_completed ?? 0],
    ];
    if (worker.avg_speed > 0) {
        displayed.push(['Mean time per chunk', `${worker.avg_speed} s`]);
    }
    if (worker.current_task) {
        displayed.push(['Current task', worker.current_task]);
    }
    for (const [label, value] of displayed) {
        const stat = document.createElement('div');
        stat.className = 'cluster-stat';
        const term = document.createElement('dt');
        term.className = 'cluster-stat-label';
        term.textContent = label;
        const description = document.createElement('dd');
        description.className = 'cluster-stat-value';
        description.textContent = value;
        stat.append(term, description);
        stats.append(stat);
    }

    card.append(header, stats);
    return card;
}

async function addWorkerManually() {
    const ip = document.getElementById('add-worker-ip').value.trim();
    const port = Number.parseInt(document.getElementById('add-worker-port').value) || 8877;

    if (!ip) {
        showToast('error', 'Please enter an IP address');
        return;
    }

    try {
        const res = await fetch('/api/cluster/add', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ ip, port })
        });
        const data = await res.json();
        if (data.status === 'ok') {
            showToast('success', `Worker ${data.worker?.name || ip} added!`);
            document.getElementById('add-worker-ip').value = '';
            void pollClusterStatus();
        } else {
            showToast('error', data.message || 'Failed to add worker');
        }
    } catch (e) {
        showToast('error', `Failed to connect to ${ip}:${port}`);
    }
}

async function removeWorker(ip, port) {
    try {
        const res = await fetch('/api/cluster/remove', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ ip, port })
        });
        const data = await res.json();
        if (data.status === 'ok') {
            showToast('info', 'Worker removed');
            void pollClusterStatus();
        }
    } catch (e) {
        showToast('error', 'Failed to remove worker');
    }
}

function escapeHtml(str) {
    const div = document.createElement('div');
    div.textContent = str;
    return div.innerHTML;
}

// Start cluster polling on page load
document.addEventListener('DOMContentLoaded', () => {
    startClusterPolling();
});

// ==========================================================
// Processing Dashboard - per-filter pipeline + HW utilization
// ==========================================================

const FILTER_LABELS = {
    remove_noise: 'Noise Removal',
    wind_noise_remover: 'Wind Noise',
    buzzing_noise_remover: 'Buzzing Noise',
    static_noise_remover: 'Static Noise',
    reverb_echo_remover: 'Reverb / Echo',
    remove_mouth_sounds: 'Mouth Sounds',
    remove_filler_words: 'Filler Words',
    eliminate_hesitations: 'Hesitations',
    remove_stuttering: 'Stuttering',
    remove_breaths: 'Breaths',
    remove_long_silences: 'Long Silences',
    keep_music: 'Music Separation',
    auto_eq: 'Auto EQ',
    studio_sound: 'Studio Sound',
    frequency_restoration: 'Frequency Restore',
    normalize: 'Loudness Normalize',
};

// Which filters are ML-based (always local) vs DSP (can be distributed)
const ML_FILTERS = new Set([
    'remove_filler_words', 'eliminate_hesitations', 'remove_stuttering', 'keep_music'
]);
const DSP_FILTERS = new Set([
    'remove_noise', 'auto_eq', 'studio_sound'
]);

let _procDashInterval = null;
let _procPipelineState = {};    // filterKey -> { status, startTime, endTime }
let _procHasEdgeWorkers = false;

function buildProcessingPipeline() {
    const pipeline = document.getElementById('proc-pipeline');
    if (!pipeline) return;
    pipeline.innerHTML = '';
    _procPipelineState = {};

    // Determine if there are online edge workers
    _procHasEdgeWorkers = false;
    try {
        if (_lastClusterData && _lastClusterData.online_workers > 0) {
            _procHasEdgeWorkers = true;
        }
    } catch (_) {}

    // Build ordered list of active filters
    const filterOrder = Object.keys(FILTER_LABELS);
    for (const key of filterOrder) {
        if (!options[key]) continue;

        const label = FILTER_LABELS[key] || key;
        const isML = ML_FILTERS.has(key);
        const isDSP = DSP_FILTERS.has(key);

        // Determine execution device
        let deviceLabel, deviceClass;
        if (isML) {
            deviceLabel = `${svgIcon('smart-ai', 'icon-img inline-icon')}ML - Mac`;
            deviceClass = 'ml';
        } else if (isDSP && _procHasEdgeWorkers) {
            deviceLabel = `${svgIcon('edge-device', 'icon-img inline-icon')}Edge Cluster`;
            deviceClass = 'edge';
        } else {
            deviceLabel = `${svgIcon('desktop-node', 'icon-img inline-icon')}Mac`;
            deviceClass = 'mac';
        }

        _procPipelineState[key] = { status: 'queued', startTime: null, endTime: null };

        const stepEl = document.createElement('div');
        stepEl.className = 'proc-step queued';
        stepEl.id = `proc-step-${key}`;
        stepEl.innerHTML = `
            <div class="proc-step-icon">○</div>
            <span class="proc-step-name">${label}</span>
            <span class="proc-device-badge ${deviceClass}">${deviceLabel}</span>
            <span class="proc-step-time" id="proc-time-${key}"></span>
        `;
        pipeline.appendChild(stepEl);
    }

    // Inject worker nodes into the node utilization section
    renderWorkerNodes();
}

function renderWorkerNodes() {
    const container = document.getElementById('proc-nodes');
    if (!container) return;

    // Remove old worker nodes (keep master)
    container.querySelectorAll('.proc-node.worker').forEach(el => el.remove());

    if (!_lastClusterData || !_lastClusterData.workers) return;

    for (const w of _lastClusterData.workers) {
        if (w.status === 'offline') continue;

        const node = document.createElement('div');
        node.className = 'proc-node worker';
        node.id = `proc-node-${w.mobile_id || w.ip.replace(/\./g, '-')}`;
        node.innerHTML = `
            <div class="proc-node-head">
                <span class="proc-node-dot ${w.status === 'busy' ? 'busy' : 'online'}"></span>
                <span class="proc-node-label">${svgIcon('edge-device', 'icon-img inline-icon')}${escapeHtml(w.device_model || w.name || 'Worker')}</span>
            </div>
            <div class="proc-node-chip">${w.cpu_cores} cores · ${w.ram_gb} GB RAM · ${(w.available_filters || []).length} DSP filters</div>
            <div class="proc-node-meters">
                <div class="proc-meter">
                    <span class="proc-meter-label">Tasks</span>
                    <div class="proc-meter-bar"><div class="proc-meter-fill" style="width:100%"></div></div>
                    <span class="proc-meter-val">${w.tasks_completed || 0}</span>
                </div>
                <div class="proc-meter">
                    <span class="proc-meter-label">Avg</span>
                    <div class="proc-meter-bar"><div class="proc-meter-fill gpu" style="width:60%"></div></div>
                    <span class="proc-meter-val">${w.avg_speed ? w.avg_speed + 's' : '-'}</span>
                </div>
            </div>
        `;
        container.appendChild(node);
    }
}

function startProcDashHWPolling() {
    if (_procDashInterval) clearInterval(_procDashInterval);
    console.log('[ProcDash] HW polling STARTED');

    // Do one immediate poll
    void _pollHWMetrics();

    // Then repeat every 2s
    _procDashInterval = setInterval(_pollHWMetrics, 2000);
}

async function _pollHWMetrics() {
    try {
        // Use AbortController to timeout after 3s - prevents stalling if server is busy
        const controller = new AbortController();
        const timeoutId = setTimeout(() => controller.abort(), 3000);
        const health = await fetch('/api/health', { signal: controller.signal }).then(r => r.json());
        clearTimeout(timeoutId);
        if (health.system) {
            for (const [meter, metric] of [['cpu', 'cpu_percent'], ['gpu', 'gpu_percent'], ['ram', 'ram_percent']]) {
                const reading = health.system[metric];
                const measured = Number.isFinite(reading);
                const fill = document.getElementById(`proc-master-${meter}`);
                const label = document.getElementById(`proc-master-${meter}-val`);
                if (fill) fill.style.width = measured ? `${Math.min(100, Math.max(0, reading))}%` : '0%';
                if (label) {
                    label.textContent = measured ? `${Math.round(reading)}%` : 'N/A';
                    label.title = measured ? '' : `System ${meter.toUpperCase()} reading unavailable`;
                    label.setAttribute('aria-label', measured ? label.textContent : label.title);
                }
            }

            const chipEl = document.getElementById('proc-master-chip');
            if (chipEl) chipEl.textContent = health.system.chip || 'Chip not detected';

            // Per-core CPU heatmap + extra metrics (power, benchmark)
            const extrasEl = document.getElementById('proc-master-extras');
            if (extrasEl) {
                const cores = health.system.cpu_per_core || [];
                const power = health.system.power_watts;
                const freq = health.system.cpu_freq_ghz;
                const bench = health.system.benchmark_score;
                const anePower = health.system.ane_power_watts;
                const socCpu = health.system.soc_cpu_percent;
                const appCpu = health.system.app_cpu_percent || 0;
                const appCoreCpu = health.system.app_cpu_core_percent || 0;
                const appRam = health.system.app_ram_mb || 0;

                // Build core heatmap
                let coreHtml = '<div class="proc-core-map">';
                for (let i = 0; i < cores.length; i++) {
                    const pct = cores[i] || 0;
                    const hue = pct > 70 ? 0 : pct > 30 ? 40 : 120; // red/yellow/green
                    const opacity = Math.max(0.15, pct / 100);
                    coreHtml += `<div class="proc-core-cell" style="background:hsla(${hue},80%,50%,${opacity})" title="Core ${i}: ${Math.round(pct)}%"></div>`;
                }
                coreHtml += '</div>';

                // Build extra metrics row
                let extrasHtml = coreHtml;
                extrasHtml += `<div class="proc-extras-row">`;
                extrasHtml += `<span class="proc-extra-chip bench" title="AudioEnhancerMAX backend and active model workers; normalized across all logical CPU cores">${svgIcon('activity-live', 'icon-img inline-icon')}App CPU ${appCpu.toFixed(1)}% (${appCoreCpu.toFixed(0)}% core)</span>`;
                if (Number.isFinite(socCpu)) extrasHtml += `<span class="proc-extra-chip" title="Apple SoC CPU cluster residency reported by macmon; this differs from process and whole-system CPU usage">SoC CPU ${socCpu.toFixed(1)}%</span>`;
                if (appRam > 0) extrasHtml += `<span class="proc-extra-chip" title="Resident memory used by AudioEnhancerMAX and active model workers">App ${appRam >= 1024 ? (appRam / 1024).toFixed(1) + ' GB' : appRam.toFixed(0) + ' MB'}</span>`;
                if (Number.isFinite(power)) extrasHtml += `<span class="proc-extra-chip" title="System power reported by macmon">${svgIcon('power', 'icon-img inline-icon')}${power.toFixed(1)} W</span>`;
                if (freq > 0) extrasHtml += `<span class="proc-extra-chip">${svgIcon('refresh', 'icon-img inline-icon')}${freq.toFixed(1)} GHz</span>`;
                if (Number.isFinite(anePower)) extrasHtml += `<span class="proc-extra-chip" title="Apple Neural Engine power reported by macmon">${svgIcon('smart-ai', 'icon-img inline-icon')}ANE ${anePower.toFixed(2)} W</span>`;
                if (bench > 0) extrasHtml += `<span class="proc-extra-chip bench">${svgIcon('benchmark', 'icon-img inline-icon')}${Math.round(bench)} ops/s</span>`;

                // Temperature display
                const cpuTemp = health.system.cpu_temp_c;
                const gpuTemp = health.system.gpu_temp_c;
                const thermal = health.system.thermal_pressure;
                if (Number.isFinite(cpuTemp)) {
                    extrasHtml += `<span class="proc-extra-chip">${svgIcon('monitor', 'icon-img inline-icon')}CPU ${Math.round(cpuTemp)} °C</span>`;
                }
                if (Number.isFinite(gpuTemp)) {
                    extrasHtml += `<span class="proc-extra-chip">${svgIcon('monitor', 'icon-img inline-icon')}GPU ${Math.round(gpuTemp)} °C</span>`;
                }
                if (['fair', 'serious', 'critical'].includes(thermal)) {
                    extrasHtml += `<span class="proc-extra-chip ${thermal}">${svgIcon('warning', 'icon-img inline-icon')}Thermal pressure ${thermal}</span>`;
                }

                if (!health.system.macmon_available) extrasHtml += '<span class="proc-extra-chip">Optional sensors unavailable</span>';
                extrasHtml += '</div>';

                extrasEl.innerHTML = extrasHtml;
            }
        }

        // Poll cluster status to update worker nodes
        const cluster = await fetch('/api/cluster/status').then(r => r.json());
        if (cluster) {
            _lastClusterData = cluster;
            renderWorkerNodes();
        }
    } catch (e) {
        console.warn('[ProcDash] HW poll error:', e);
    }
}

function stopProcDashHWPolling() {
    if (_procDashInterval) {
        clearInterval(_procDashInterval);
        _procDashInterval = null;
    }
}

// Map WebSocket step names to filter keys
const STEP_TO_FILTER = {
    'remove_noise': 'remove_noise',
    'wind': 'wind_noise_remover',
    'buzz': 'buzzing_noise_remover',
    'static': 'static_noise_remover',
    'reverb': 'reverb_echo_remover',
    'mouth': 'remove_mouth_sounds',
    'fillers': 'remove_filler_words',
    'hesitations': 'eliminate_hesitations',
    'stutter': 'remove_stuttering',
    'breaths': 'remove_breaths',
    'silence': 'remove_long_silences',
    'music': 'keep_music',
    'eq': 'auto_eq',
    'studio': 'studio_sound',
    'superres': 'frequency_restoration',
    'normalize': 'normalize',
    'tuning': '_tuning',
    'loading': '_loading',
    'cluster': '_cluster',
    'cluster_done': '_cluster_done',
};

function updatePipelineStep(stepName, message) {
    const filterKey = STEP_TO_FILTER[stepName] || stepName;

    // Handle cluster distribution messages
    if (stepName === 'cluster' || stepName === 'cluster_done') {
        // Mark DSP filters as distributed
        if (stepName === 'cluster_done' && _procHasEdgeWorkers) {
            for (const key of Object.keys(_procPipelineState)) {
                if (DSP_FILTERS.has(key) && _procPipelineState[key].status !== 'done') {
                    markStepDone(key, true);
                }
            }
        }
        return;
    }

    // If message contains done marker, mark the step as done
    if (message && message.toLowerCase().includes('complete')) {
        // If still queued, mark active first (set startTime for elapsed calc)
        if (_procPipelineState[filterKey] && _procPipelineState[filterKey].status === 'queued') {
            _procPipelineState[filterKey].status = 'active';
            _procPipelineState[filterKey].startTime = _procPipelineState[filterKey].startTime || (Date.now() - 1000);
        }
        markStepDone(filterKey, false);
    } else if (_procPipelineState[filterKey] && _procPipelineState[filterKey].status === 'queued') {
        markStepActive(filterKey);
    }
}

function markStepActive(filterKey) {
    const pstate = _procPipelineState[filterKey];
    if (!pstate) return;

    // Deactivate previous active step (mark completed if not already)
    for (const [k, v] of Object.entries(_procPipelineState)) {
        if (v.status === 'active' && k !== filterKey) {
            const el = document.getElementById(`proc-step-${k}`);
            if (el) {
                el.className = 'proc-step active'; // keep as active, don't force done
            }
        }
    }

    pstate.status = 'active';
    pstate.startTime = Date.now();

    const el = document.getElementById(`proc-step-${filterKey}`);
    if (el) {
        el.className = 'proc-step active';
        el.querySelector('.proc-step-icon').textContent = 'refresh';
    }
}

function markStepDone(filterKey, isDistributed) {
    const state = _procPipelineState[filterKey];
    if (!state) return;

    const prevActive = state.status === 'active';
    state.status = 'done';
    state.endTime = Date.now();

    const el = document.getElementById(`proc-step-${filterKey}`);
    if (el) {
        el.className = `proc-step done${isDistributed ? ' distributed' : ''}`;
        el.querySelector('.proc-step-icon').innerHTML = svgIcon('check', 'icon-img control-icon-svg');

        // Show elapsed time
        if (state.startTime) {
            const elapsed = ((state.endTime - state.startTime) / 1000).toFixed(1);
            const timeEl = document.getElementById(`proc-time-${filterKey}`);
            if (timeEl) timeEl.textContent = elapsed + 's';
        }

        // Update device badge if distributed
        if (isDistributed) {
            const badge = el.querySelector('.proc-device-badge');
            if (badge) {
                badge.className = 'proc-device-badge edge';
                badge.innerHTML = `${svgIcon('edge-device', 'icon-img inline-icon')}Edge Cluster`;
            }
        }
    }

    // Activate next queued step
    for (const [k, v] of Object.entries(_procPipelineState)) {
        if (v.status === 'queued') {
            markStepActive(k);
            break;
        }
    }
}

// Cluster data cache for processing dashboard
let _lastClusterData = null;

// ==========================================================
// Settings Panel
// ==========================================================

function initSettingsPanel() {
    document.getElementById('local-model-refresh').addEventListener('click', checkSystemHealth);
    // LUFS slider live value
    const slider = document.getElementById('setting-loudness');
    const val = document.getElementById('setting-loudness-val');
    if (slider && val) {
        slider.addEventListener('input', () => {
            val.textContent = slider.value + ' LUFS';
        });
    }
}

async function loadRuntimePrivacySettings() {
    try {
        const response = await fetch('/api/settings/privacy', { cache: 'no-store' });
        if (!response.ok) throw new Error('Privacy settings unavailable');
        state.runtimePrivacy = await response.json();
        document.getElementById('setting-external-services').checked = state.runtimePrivacy.external_services_allowed;
        document.getElementById('setting-ollama-editorial').checked = state.runtimePrivacy.ollama_editorial_allowed;
        document.getElementById('setting-trusted-lan').checked = state.runtimePrivacy.trusted_lan_processing_allowed;
        applyRuntimePrivacyUi();
        document.getElementById('privacy-settings-status').textContent = state.runtimePrivacy.warning || 'Current boundaries loaded from this Mac.';
        if (['invalid', 'unavailable'].includes(state.runtimePrivacy.status) && state.runtimePrivacy.warning) {
            showToast('warning', state.runtimePrivacy.warning);
        }
    } catch (error) {
        const status = document.getElementById('privacy-settings-status');
        if (status) status.textContent = error.message;
    }
}

async function saveRuntimePrivacySettings() {
    const button = document.getElementById('btn-save-privacy');
    button.disabled = true;
    try {
        const response = await fetch('/api/settings/privacy', {
            method: 'PATCH',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                external_services_allowed: document.getElementById('setting-external-services').checked,
                ollama_editorial_allowed: document.getElementById('setting-ollama-editorial').checked,
                trusted_lan_processing_allowed: document.getElementById('setting-trusted-lan').checked,
            }),
        });
        if (!response.ok) throw new Error('Could not save privacy boundaries');
        state.runtimePrivacy = await response.json();
        applyRuntimePrivacyUi();
        document.getElementById('privacy-settings-status').textContent = 'Saved locally. New jobs now enforce these boundaries.';
        showToast('success', 'Privacy boundaries saved');
    } catch (error) {
        showToast('error', error.message);
    } finally {
        button.disabled = false;
    }
}

function applyRuntimePrivacyUi() {
    if (typeof refreshMusicAssistantPrivacy === 'function') refreshMusicAssistantPrivacy();
    if (!state.runtimePrivacy) return;
    refreshTTSVoiceAvailability();
    const allowOllama = state.runtimePrivacy.ollama_editorial_allowed;
    const allowLan = state.runtimePrivacy.trusted_lan_processing_allowed;
    const dynamicTuning = document.getElementById('setting-dynamic-tuning');
    if (dynamicTuning) {
        dynamicTuning.checked = allowOllama;
        dynamicTuning.disabled = true;
    }
    const offload = document.getElementById('setting-offload-dsp');
    if (offload) {
        offload.checked = allowLan;
        offload.disabled = !allowLan;
    }
}

// ==========================================================
// About Panel
// ==========================================================

async function initAboutPanel() {
    // Fetch acceleration info
    try {
        const accel = await fetch('/api/acceleration').then(r => r.json());
        const accelEl = document.getElementById('about-accel-list');
        if (accelEl && accel.accelerations) {
            accelEl.innerHTML = accel.accelerations.map(a =>
                `<div class="about-accel-item">${escapeHtml(a)}</div>`
            ).join('');
        }
    } catch (e) {
        console.warn('Accel info unavailable:', e);
    }

    // Fetch system + benchmark info
    try {
        const health = await fetch('/api/health').then(r => r.json());
        const sysEl = document.getElementById('about-sysinfo');
        if (sysEl && health.system) {
            const s = health.system;
            const items = [
                ['Chip', s.chip || 'Unknown'],
                ['CPU Cores', s.cpu_per_core?.length ? `${s.cpu_per_core.length} cores` : 'Unmeasured'],
                ['CPU Freq', Number.isFinite(s.cpu_freq_ghz) ? `${s.cpu_freq_ghz} GHz` : 'Unmeasured'],
                ['RAM', s.ram_total_gb > 0 ? `${s.ram_used_gb.toFixed(1)} / ${s.ram_total_gb.toFixed(1)} GB` : 'Unmeasured'],
                ['PyTorch MPS', mpsAvailability(health.mps_available)],
                ['Version', health.version || 'Unavailable'],
                ['Benchmark', s.benchmark_score > 0 ? `${s.benchmark_score} ops/s` : 'Not measured'],
            ];
            sysEl.innerHTML = items.map(([label, value]) =>
                `<div class="about-sysinfo-item"><span class="label">${label}</span><span class="value">${escapeHtml(value)}</span></div>`
            ).join('');
        }

        // Update sidebar chip
        const sideChip = document.getElementById('sidebar-chip');
        if (sideChip) {
            sideChip.textContent = health.system?.chip?.replace(/^Apple /, '') || 'Chip not detected';
        }
    } catch (e) {
        console.warn('System info unavailable:', e);
    }
}

// ==========================================================
// Sidebar Filter Labels - Edge / ML badges
// ==========================================================

function injectFilterCapabilityBadges() {
    // DSP filters that can run on edge workers
    const edgeCapable = {
        'remove_noise': true, 'wind_noise_remover': true, 'buzzing_noise_remover': true,
        'static_noise_remover': true, 'reverb_echo_remover': true, 'remove_mouth_sounds': true,
        'remove_breaths': true, 'remove_long_silences': true, 'auto_eq': true,
        'studio_sound': true, 'normalize': true, 'frequency_restoration': true,
    };
    // Speech filters can use local Whisper.
    const mlLocal = {
        'remove_filler_words': true, 'eliminate_hesitations': true,
        'remove_stuttering': true,
    };

    document.querySelectorAll('.feature-item input[data-option]').forEach(input => {
        const key = input.dataset.option;
        const featureItem = input.closest('.feature-item');
        if (!featureItem) return;

        const nameEl = featureItem.querySelector('.feature-name');
        if (!nameEl || nameEl.querySelector('.feat-cap-badge')) return; // already injected

        let badge = null;
        if (key === 'keep_music') {
            badge = document.createElement('span');
            badge.className = 'feat-cap-badge ml';
            badge.textContent = 'ML';
            badge.title = 'Optional local Demucs source separation';
        } else if (edgeCapable[key]) {
            badge = document.createElement('span');
            badge.className = 'feat-cap-badge edge';
            badge.textContent = 'Edge';
            badge.title = 'Can be offloaded to connected smartphones';
        } else if (mlLocal[key]) {
            badge = document.createElement('span');
            badge.className = 'feat-cap-badge ml';
            badge.textContent = 'ML';
            badge.title = 'Can use the local Whisper engine';
        }

        if (badge) {
            nameEl.appendChild(badge);
        }
    });
}

// CSS for the capability badges
(function() {
    const style = document.createElement('style');
    style.textContent = `
        .feat-cap-badge {
            display: inline-block;
            font-size: 0.55rem;
            font-weight: 700;
            padding: 1px 5px;
            border-radius: 6px;
            margin-left: 6px;
            vertical-align: middle;
            text-transform: uppercase;
            letter-spacing: 0.5px;
        }
        .feat-cap-badge.edge {
            background: rgba(6, 182, 212, 0.12);
            color: #67e8f9;
            border: 1px solid rgba(6, 182, 212, 0.2);
        }
        .feat-cap-badge.ml {
            background: rgba(245, 158, 11, 0.12);
            color: #fbbf24;
            border: 1px solid rgba(245, 158, 11, 0.2);
        }
        .feat-cap-badge.gpu {
            background: rgba(16, 185, 129, 0.12);
            color: #6ee7b7;
            border: 1px solid rgba(16, 185, 129, 0.25);
        }
    `;
    document.head.appendChild(style);
})();

// Inject badges on page load
document.addEventListener('DOMContentLoaded', () => {
    setTimeout(injectFilterCapabilityBadges, 500);
});

// ══════════════════════════════════════════════════════════
// Intent-Based Dashboard Personalization
// ══════════════════════════════════════════════════════════

function applyIntentProfile(profile) {
    localStorage.setItem('aemax_intent_profile', profile);

    const badge = document.getElementById('intent-badge');
    const navItems = {
        'upload-panel': document.querySelector('[data-panel="upload-panel"]'),
        'presets-panel': document.querySelector('[data-panel="presets-panel"]'),
        'batch-panel': document.querySelector('[data-panel="batch-panel"]'),
        'stt-panel': document.querySelector('[data-panel="stt-panel"]'),
        'speech-editor-panel': document.querySelector('[data-panel="speech-editor-panel"]'),
        'tts-panel': document.querySelector('[data-panel="tts-panel"]'),
        'music-panel': document.querySelector('[data-panel="music-panel"]'),
        'diarize-panel': document.querySelector('[data-panel="diarize-panel"]'),
        'smart-panel': document.querySelector('[data-panel="smart-panel"]'),
        'watermark-panel': document.querySelector('[data-panel="watermark-panel"]'),
        'cluster-panel': document.querySelector('[data-panel="cluster-panel"]'),
        'settings-panel': document.querySelector('[data-panel="settings-panel"]'),
        'about-panel': document.querySelector('[data-panel="about-panel"]'),
    };

    // Helper to toggle visibility of nav elements
    function toggleNav(id, visible) {
        const el = navItems[id];
        if (el) el.style.display = visible ? '' : 'none';
    }

    // Toggle tab buttons in the upload/process panel
    const tabs = {
        'enhance': document.getElementById('btn-tab-enhance'),
        'noise': document.getElementById('btn-tab-noise'),
        'advanced': document.getElementById('btn-tab-advanced'),
    };
    function toggleTabBtn(tabKey, visible) {
        const btn = tabs[tabKey];
        if (btn) btn.style.display = visible ? '' : 'none';
    }

    // Default reset: show everything
    Object.keys(navItems).forEach(key => toggleNav(key, true));
    Object.keys(tabs).forEach(key => toggleTabBtn(key, true));
    document.querySelectorAll('.sidebar-section').forEach(s => s.style.display = '');

    if (profile === 'podcast') {
        badge.textContent = 'Podcast Clean';
        badge.style.background = 'rgba(244, 183, 64, 0.15)';
        badge.style.color = 'var(--amber)';

        // Hide non-podcast panels
        toggleNav('batch-panel', false);
        toggleNav('stt-panel', false);
        toggleNav('tts-panel', false);
        toggleNav('diarize-panel', false);
        toggleNav('smart-panel', false);
        toggleNav('watermark-panel', false);
        toggleNav('cluster-panel', false);
        toggleNav('settings-panel', false);

        // Hide tabs
        toggleTabBtn('enhance', false);
        toggleTabBtn('noise', false);
        toggleTabBtn('advanced', false);

        // Filter sections
        document.querySelectorAll('.sidebar-section').forEach(section => {
            const titleEl = section.querySelector('.sidebar-section-title');
            if (titleEl) {
                const title = titleEl.textContent;
                if (title === 'Audio' || title === 'Infrastructure') {
                    section.style.display = 'none';
                }
            }
        });

        // Ensure active is one of the visible panels
        const activeItem = document.querySelector('.sidebar-nav-item.active');
        if (activeItem && activeItem.style.display === 'none') {
            switchPanel('upload-panel', navItems['upload-panel']);
        }
        // Force cleanup tab
        const cleanupBtn = document.getElementById('btn-tab-cleanup');
        if (cleanupBtn) switchTab('tab-cleanup', cleanupBtn);

    } else if (profile === 'analysis') {
        badge.textContent = 'AI Insights';
        badge.style.background = 'rgba(40, 208, 176, 0.15)';
        badge.style.color = 'var(--aqua)';

        toggleNav('presets-panel', false);
        toggleNav('batch-panel', false);
        toggleNav('tts-panel', false);
        toggleNav('watermark-panel', false);
        toggleNav('cluster-panel', false);
        toggleNav('settings-panel', false);

        toggleTabBtn('enhance', false);
        toggleTabBtn('noise', false);
        toggleTabBtn('advanced', false);

        document.querySelectorAll('.sidebar-section').forEach(section => {
            const titleEl = section.querySelector('.sidebar-section-title');
            if (titleEl) {
                const title = titleEl.textContent;
                if (title === 'Audio' || title === 'Infrastructure') {
                    section.style.display = 'none';
                }
            }
        });

        const activeItem = document.querySelector('.sidebar-nav-item.active');
        if (activeItem && activeItem.style.display === 'none') {
            switchPanel('upload-panel', navItems['upload-panel']);
        }
        const cleanupBtn = document.getElementById('btn-tab-cleanup');
        if (cleanupBtn) switchTab('tab-cleanup', cleanupBtn);

    } else if (profile === 'expert') {
        badge.textContent = 'Expert DSP';
        badge.style.background = 'rgba(90, 167, 255, 0.15)';
        badge.style.color = 'var(--blue)';

        // Show everything (default reset handles this)

    } else if (profile === 'secure') {
        badge.textContent = 'Secure Mode';
        badge.style.background = 'rgba(255, 118, 95, 0.15)';
        badge.style.color = 'var(--coral)';

        toggleNav('presets-panel', false);
        toggleNav('batch-panel', false);
        toggleNav('stt-panel', false);
        toggleNav('tts-panel', false);
        toggleNav('music-panel', false);
        toggleNav('diarize-panel', false);
        toggleNav('smart-panel', false);
        toggleNav('cluster-panel', false);

        toggleTabBtn('enhance', false);
        toggleTabBtn('noise', false);
        toggleTabBtn('advanced', false);

        document.querySelectorAll('.sidebar-section').forEach(section => {
            const titleEl = section.querySelector('.sidebar-section-title');
            if (titleEl) {
                const title = titleEl.textContent;
                if (title === 'AI Tools' || title === 'Infrastructure') {
                    section.style.display = 'none';
                }
            }
        });

        const activeItem = document.querySelector('.sidebar-nav-item.active');
        if (activeItem && activeItem.style.display === 'none') {
            switchPanel('upload-panel', navItems['upload-panel']);
        }
        const cleanupBtn = document.getElementById('btn-tab-cleanup');
        if (cleanupBtn) switchTab('tab-cleanup', cleanupBtn);

    } else {
        // 'all'
        badge.textContent = 'Full Mode';
        badge.style.background = 'rgba(124, 58, 237, 0.15)';
        badge.style.color = 'var(--accent-primary-light)';
    }
}

// Restore saved profile on page load
document.addEventListener('DOMContentLoaded', () => {
    const saved = localStorage.getItem('aemax_intent_profile') || 'all';
    const select = document.getElementById('user-intent-select');
    if (select) {
        select.value = saved;
        setTimeout(() => applyIntentProfile(saved), 200);
    }
});

if (typeof module !== 'undefined' && module.exports) {
    module.exports = {
        state, options, startProcessing, loadDeliveryCompliance, downloadFile,
        loadRuntimePrivacySettings, saveRuntimePrivacySettings, updateOptions, copyTranscript,
    };
}
