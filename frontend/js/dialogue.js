(() => {
    const tool = document.getElementById('dialogue-tool');
    if (!tool) return;

    const form = document.getElementById('dialogue-form');
    const controls = document.getElementById('dialogue-controls');
    const turns = document.getElementById('dialogue-turns');
    const template = document.getElementById('dialogue-turn-template');
    const voiceList = document.getElementById('tts-voice');
    const glossary = document.getElementById('dialogue-pronunciation');
    const ipa = document.getElementById('dialogue-ipa');
    const add = document.getElementById('dialogue-add');
    const restart = document.getElementById('dialogue-restart');
    const status = document.getElementById('dialogue-status');
    const preview = document.getElementById('dialogue-preview');
    const result = document.getElementById('dialogue-result');
    const toStudio = document.getElementById('dialogue-to-studio');
    const governancePane = document.getElementById('dialogue-governance-panel');
    const governanceList = document.getElementById('dialogue-governance-list');
    const governanceStatus = document.getElementById('dialogue-governance-status');
    const governanceExport = document.getElementById('dialogue-governance-export');
    let governanceUrl = null;
    let savingDecision = false;
    const studioDialog = document.getElementById('dialogue-studio-dialog');
    const projectSelect = document.getElementById('dialogue-project');
    const projectName = document.getElementById('dialogue-project-name');
    const studioStatus = document.getElementById('dialogue-studio-status');
    const studioConfirm = document.getElementById('dialogue-studio-confirm');
    const studioCancel = document.getElementById('dialogue-studio-cancel');
    const maxTurns = 24;
    const streamPlayer = window.aemAudioPreview(document.getElementById('dialogue-stream-controls'), time => {
        status.textContent = `Playing local preview · first audio ≈ ${Math.round(time)} ms`;
    });
    const livePlayer = window.aemDialogueLive(document.getElementById('dialogue-live-controls'), message => {
        status.textContent = message;
    });
    let previousRender = null;
    let renderedScript = null;
    let destination = null;

    function refreshVoiceOptions(select, selected) {
        const placeholder = new Option('Choose a local voice', '', false, false);
        placeholder.disabled = true;
        const groups = [...voiceList.querySelectorAll('optgroup')].map(group => {
            const clone = group.cloneNode(false);
            clone.removeAttribute('id');
            clone.hidden = false;
            [...group.children].filter(option => option.value && !option.disabled)
                .forEach(option => clone.append(option.cloneNode(true)));
            return clone;
        }).filter(group => group.children.length);
        const ipaVoices = state.dialogueIpaVoices || [];
        if (ipaVoices.length) {
            const group = document.createElement('optgroup');
            group.label = 'macOS IPA voices';
            for (const voice of ipaVoices) {
                const option = new Option(`${voice.name} (${voice.language}, IPA)`, voice.id);
                option.dataset.language = voice.language;
                option.dataset.engine = voice.engine;
                group.append(option);
            }
            groups.push(group);
        }
        select.replaceChildren(placeholder, ...groups);
        select.value = [...select.options].some(option => option.value === selected) ? selected : '';
    }

    function updateTurns() {
        const rows = [...turns.children];
        rows.forEach((row, index) => {
            row.querySelector('legend').textContent = `Turn ${index + 1}`;
            row.querySelector('[data-turn-action="remove"]').disabled = rows.length === 1;
            row.querySelector('[data-turn-action="regenerate"]').hidden = !previousRender;
        });
        add.disabled = rows.length >= maxTurns;
        restart.hidden = !previousRender;
    }

    function markChanged() {
        livePlayer.clear();
        streamPlayer.clear();
        preview.querySelector('audio').pause();
        preview.hidden = true;
        toStudio.disabled = true;
        status.textContent = previousRender ? 'The mix below is from the previous script.' : '';
    }

    function addTurn(focus = true) {
        const row = template.content.firstElementChild.cloneNode(true);
        const select = row.querySelector('select');
        refreshVoiceOptions(select, voiceList.value);
        turns.append(row);
        updateTurns();
        if (focus) {
            markChanged();
            select.focus();
        }
    }

    function turnPayload(row) {
        const option = row.querySelector('select').selectedOptions[0];
        const reference = row.querySelector('[data-voice-license]').value.trim();
        const scope = row.querySelector('[data-voice-license-scope]').value;
        return {
            text: row.querySelector('textarea').value.trim(),
            voice_id: option.value,
            language: option.dataset.language || 'en',
            voice_profile_id: option.dataset.profileId || null,
            voice_license: reference || scope ? {reference, scope} : null,
        };
    }

    async function readGovernance(url, body) {
        const response = await fetch(url, body ? {
            method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body),
        } : {});
        const report = await response.json();
        if (!response.ok) throw new Error(typeof report.detail === 'string' ? report.detail : 'Could not load the decision.');
        return report;
    }

    function showGovernance(report) {
        const rows = report.turns.map(turn => {
            const row = document.createElement('li');
            const title = document.createElement('strong');
            title.textContent = `Turn ${turn.turn} · ${turn.voice.voice_name || turn.voice.voice_id}`;
            const detail = document.createElement('p');
            detail.className = 'speech-voice-status';
            const model = turn.model;
            const license = turn.voice_license;
            const latest = turn.latest_decision;
            detail.textContent = [
                model.identifier || 'Model not disclosed by the runtime',
                model.revision ? `Model revision: ${model.revision}` : null,
                model.runtime_version ? `Runtime: ${model.runtime_version}` : null,
                license.status === 'operator-declared' ? `Declared: ${license.reference} · ${license.scope}` : 'Voice license unrecorded',
                latest ? `Local decision: ${latest.decision}` : 'Awaiting review',
            ].filter(Boolean).join(' · ');
            const actions = document.createElement('div');
            actions.className = 'dialogue-actions';
            for (const decision of ['approved', 'rejected']) {
                const button = document.createElement('button');
                button.type = 'button';
                button.className = 'btn btn-secondary';
                const label = decision === 'approved' ? 'Approve turn' : 'Reject turn';
                button.textContent = label;
                button.setAttribute('aria-label', `${label} ${turn.turn}`);
                button.disabled = latest?.decision === decision;
                button.addEventListener('click', async () => {
                    if (savingDecision) return;
                    savingDecision = true;
                    const url = governanceUrl;
                    try {
                        const updated = await readGovernance(`${url}/${turn.turn}`, {
                            decision, binding_sha256:turn.provenance.binding_sha256,
                            expected_event_sha256:latest?.event_sha256 || null,
                        });
                        if (governanceUrl === url) {
                            showGovernance(updated);
                            governanceStatus.textContent = `Turn ${turn.turn} decision recorded locally.`;
                        }
                    } catch (error) {
                        governanceStatus.textContent = error.message;
                    } finally {
                        savingDecision = false;
                    }
                });
                actions.append(button);
            }
            row.append(title, detail, actions);
            return row;
        });
        governanceList.replaceChildren(...rows);
        governanceExport.href = governanceUrl;
        governanceExport.download = `Dialogue-${report.render_id}-governance.json`;
    }

    async function loadGovernance(url) {
        governanceUrl = url;
        governancePane.hidden = !url;
        governanceList.replaceChildren();
        governanceExport.removeAttribute('href');
        if (!url) return;
        governanceStatus.textContent = 'Loading local governance evidence…';
        try {
            const report = await readGovernance(url);
            if (governanceUrl !== url) return;
            showGovernance(report);
            governanceStatus.textContent = '';
        } catch (error) {
            if (governanceUrl === url) governanceStatus.textContent = error.message;
        }
    }

    async function render({previewIndex, regenerateIndex, fromScratch = false, streaming = false} = {}) {
        if (controls.disabled) return;
        const allRows = [...turns.children];
        const rows = previewIndex === undefined ? allRows : [allRows[previewIndex]];
        const incomplete = rows.find(row => Boolean(row.querySelector('[data-voice-license]').value.trim())
            !== Boolean(row.querySelector('[data-voice-license-scope]').value));
        if (incomplete) {
            incomplete.querySelector('details').open = true;
            status.textContent = 'Enter a voice license reference and choose a scope, or leave both blank.';
            return;
        }
        const invalid = rows.flatMap(row => [...row.querySelectorAll('select, textarea')])
            .find(field => !field.checkValidity());
        if (invalid) {
            invalid.reportValidity();
            return;
        }

        const payload = {
            turns: rows.map(turnPayload),
            pronunciation: glossary.value,
            pronunciation_ipa: ipa.value,
        };
        if (previewIndex === undefined && previousRender && !fromScratch) {
            payload.previous_render_id = previousRender;
            if (regenerateIndex !== undefined) payload.regenerate_turn = regenerateIndex;
        }

        const focused = document.activeElement;
        controls.disabled = true;
        toStudio.disabled = true;
        form.setAttribute('aria-busy', 'true');
        status.textContent = previewIndex === undefined ? 'Rendering dialogue on this Mac…' : 'Rendering turn on this Mac…';
        preview.querySelector('audio').pause();
        result.querySelector('audio').pause();
        const live = streaming ? livePlayer.begin() : null;
        if (!streaming) livePlayer.clear();
        if (live || !streaming) streamPlayer.clear();
        const session = streaming && !live ? streamPlayer.begin() : null;
        try {
            let data;
            if (live) {
                data = await livePlayer.stream(live, payload);
            } else if (session) {
                data = await streamPlayer.stream(session, '/api/tts/dialogue/stream', payload);
            } else {
                const response = await fetch('/api/tts/dialogue', {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify(payload),
                });
                data = await response.json();
                if (!response.ok) {
                    throw new Error(typeof data.detail === 'string' ? data.detail : 'Check the dialogue script and voice selections.');
                }
            }

            const playback = previewIndex === undefined ? result : preview;
            playback.querySelector('audio').src = data.audio_url;
            playback.hidden = false;
            const ipaStatus = !payload.pronunciation_ipa.trim() ? ''
                : data.ipa_matches ? ` Applied IPA to ${data.ipa_matches} ${data.ipa_matches === 1 ? 'match' : 'matches'}.`
                : ' No IPA entry matched.';
            const first = data.browser?.estimated_first_output_ms;
            const timing = first == null ? '' : ` First audio ≈ ${Math.round(first)} ms.`;
            if (previewIndex !== undefined) {
                document.getElementById('dialogue-preview-label').textContent = `Turn ${previewIndex + 1} preview`;
                status.textContent = 'Turn preview ready.' + ipaStatus + timing;
                return;
            }

            previousRender = data.render_id;
            renderedScript = {render_id: data.render_id, turns: payload.turns, pronunciation: payload.pronunciation,
                pronunciation_ipa: payload.pronunciation_ipa};
            document.getElementById('dialogue-wav').href = data.audio_url;
            document.getElementById('dialogue-evidence').href = data.report_url;
            void loadGovernance(data.governance_url);
            status.textContent = (data.reused_turns
                ? `Mix ready. Kept the audio for ${data.reused_turns} of ${rows.length} turns.`
                : `Mix ready. Rendered ${rows.length === 1 ? '1 turn' : `${rows.length} turns`}.`) + ipaStatus + timing;
            updateTurns();
        } catch (error) {
            status.textContent = error.name === 'AbortError' ? 'Dialogue preview stopped.' : error.message || 'Dialogue rendering failed.';
        } finally {
            controls.disabled = false;
            toStudio.disabled = !renderedScript || !scriptMatchesRender();
            form.setAttribute('aria-busy', 'false');
            if (document.activeElement === document.body && focused instanceof HTMLElement) focused.focus();
        }
    }

    function scriptMatchesRender() {
        return glossary.value === renderedScript.pronunciation
            && ipa.value === renderedScript.pronunciation_ipa
            && [...turns.children].every(row => row.querySelector('select').value)
            && JSON.stringify([...turns.children].map(turnPayload)) === JSON.stringify(renderedScript.turns);
    }

    function chooseProject() {
        const creating = !projectSelect.value;
        projectName.required = creating;
        projectName.hidden = !creating;
        document.getElementById('dialogue-project-name-label').hidden = !creating;
    }

    toStudio.addEventListener('click', async () => {
        if (!renderedScript || !scriptMatchesRender()) return;
        toStudio.disabled = true;
        try {
            const projects = await window.aemStudioProjects.listForDialogue();
            projectSelect.replaceChildren(...projects.map(project => new Option(project.name, project.id)),
                new Option('Create a project', ''));
            if (destination && projects.some(project => project.id === destination)) projectSelect.value = destination;
            projectName.value = 'Dialogue';
            studioStatus.textContent = '';
            chooseProject();
            studioDialog.showModal();
        } catch (error) {
            status.textContent = error.message;
        } finally {
            toStudio.disabled = false;
        }
    });
    projectSelect.addEventListener('change', chooseProject);
    studioCancel.addEventListener('click', () => studioDialog.close());
    studioDialog.addEventListener('cancel', event => {
        if (studioConfirm.disabled) event.preventDefault();
    });
    document.getElementById('dialogue-studio-form').addEventListener('submit', async event => {
        event.preventDefault();
        if (studioConfirm.disabled || !scriptMatchesRender()) return;
        studioConfirm.disabled = studioCancel.disabled = true;
        studioStatus.textContent = 'Adding verified turns…';
        try {
            const projectId = await window.aemStudioProjects.addDialogue(projectSelect.value, projectName.value, renderedScript);
            destination = projectId;
            studioDialog.close();
            switchPanel('project-studio-panel');
        } catch (error) {
            studioStatus.textContent = error.message;
        } finally {
            studioConfirm.disabled = studioCancel.disabled = false;
        }
    });

    turns.addEventListener('click', event => {
        const button = event.target.closest('[data-turn-action]');
        if (!button) return;
        const row = button.closest('.dialogue-turn');
        const index = [...turns.children].indexOf(row);
        if (button.dataset.turnAction === 'preview') {
            void render({previewIndex: index, streaming: true});
        } else if (button.dataset.turnAction === 'regenerate') {
            void render({regenerateIndex: index});
        } else if (turns.children.length > 1) {
            const following = row.nextElementSibling || row.previousElementSibling;
            row.remove();
            updateTurns();
            markChanged();
            following.querySelector('select').focus();
        }
    });
    form.addEventListener('input', event => {
        if (event.target.matches('.dialogue-voice select')) {
            const row = event.target.closest('.dialogue-turn');
            row.querySelector('[data-voice-license]').value = '';
            row.querySelector('[data-voice-license-scope]').value = '';
        }
        markChanged();
    });
    form.addEventListener('submit', event => {
        event.preventDefault();
        void render();
    });
    add.addEventListener('click', () => addTurn());
    document.getElementById('dialogue-stream').addEventListener('click', () => {
        void render({streaming:true, fromScratch:true});
    });
    restart.addEventListener('click', () => void render({fromScratch: true}));
    tool.addEventListener('toggle', () => {
        if (tool.open && !turns.children.length) addTurn(false);
        if (!tool.open) {
            streamPlayer.stop();
            livePlayer.stop();
        }
    });
    const panel = document.getElementById('tts-panel');
    new MutationObserver(() => {
        if (!panel.classList.contains('active')) {
            streamPlayer.stop();
            livePlayer.stop();
        }
    }).observe(panel, {attributes:true, attributeFilter:['class']});
    new MutationObserver(() => {
        let missing = false;
        turns.querySelectorAll('select').forEach(select => {
            const selected = select.value;
            refreshVoiceOptions(select, selected);
            if (selected && !select.value) missing = true;
        });
        if (missing && !controls.disabled) markChanged();
    }).observe(voiceList, {childList: true, subtree: true});

    window.aemDialogue = {
        refreshVoiceOptions,
        compose(projectId) {
            destination = projectId;
            switchPanel('tts-panel');
            tool.open = true;
            tool.querySelector(':scope > summary').focus();
            tool.scrollIntoView({block:'start'});
        },
    };
})();
