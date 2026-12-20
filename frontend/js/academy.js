(() => {
    const byId = id => document.getElementById(id);
    const panel = byId('academy-panel');
    if (!panel) return;

    const search = byId('academy-search');
    const topic = byId('academy-topic');
    const list = byId('academy-guide-list');
    const reader = byId('academy-reader');
    const title = byId('academy-guide-title');
    const status = byId('academy-status');
    const retry = byId('academy-retry');
    const open = byId('academy-open-tool');
    let catalog;
    let selected;
    let loading = false;

    const textNode = (tag, text) => {
        const node = document.createElement(tag);
        node.textContent = text;
        return node;
    };
    const normalize = value => String(value || '').normalize('NFD')
        .replace(/[\u0300-\u036f]/g, '').toLowerCase();
    const navigationTarget = panelId => document.querySelector('#workspace-dock [data-panel="' + panelId + '"]');

    function renderReader(guide) {
        reader.hidden = !guide;
        if (!guide) return;
        byId('academy-guide-topic').textContent = catalog.topics[guide.topic];
        title.textContent = guide.title;
        byId('academy-guide-summary').textContent = guide.summary;
        const requirement = byId('academy-guide-requirement');
        requirement.textContent = guide.requirement || '';
        requirement.hidden = !guide.requirement;
        byId('academy-guide-steps').replaceChildren(...guide.steps.map(step => textNode('li', step)));
        const launch = navigationTarget(guide.panel);
        open.disabled = !launch || launch.hidden || launch.style.display === 'none' || launch.disabled;
        open.textContent = open.disabled ? 'Tool unavailable' : 'Open ' + launch.textContent.trim().replace(/\s+/g, ' ');
    }

    function choose(guide, button) {
        selected = guide;
        list.querySelector('[aria-current=true]')?.removeAttribute('aria-current');
        button.setAttribute('aria-current', 'true');
        renderReader(guide);
        title.focus();
    }

    function renderCatalog() {
        const terms = normalize(search.value).trim().split(/\s+/).filter(Boolean);
        const matches = catalog.guides.filter(guide => {
            if (topic.value && topic.value !== guide.topic) return false;
            const haystack = normalize([guide.title, guide.summary, guide.terms, guide.requirement,
                catalog.topics[guide.topic], ...guide.steps].join(' '));
            return terms.every(term => haystack.includes(term));
        });
        if (!matches.includes(selected)) selected = matches[0];
        status.textContent = matches.length === 0 ? 'No matching guides. Try another word or topic.'
            : matches.length === 1 ? '1 guide' : matches.length + ' guides';
        list.replaceChildren(...matches.map(guide => {
            const row = document.createElement('li');
            const button = textNode('button', guide.title);
            button.type = 'button';
            if (guide === selected) button.setAttribute('aria-current', 'true');
            button.addEventListener('click', () => choose(guide, button));
            row.append(button);
            return row;
        }));
        renderReader(selected);
    }

    async function load() {
        if (catalog || loading) return;
        loading = true;
        retry.hidden = true;
        status.textContent = 'Loading guides…';
        try {
            const response = await fetch('/static/academy/guides.json', {
                cache: 'no-store', credentials: 'same-origin', mode: 'same-origin', redirect: 'error',
            });
            if (!response.ok) throw new Error('Academy catalog unavailable');
            catalog = await response.json();
            for (const [id, label] of Object.entries(catalog.topics)) topic.add(new Option(label, id));
            search.disabled = topic.disabled = false;
            renderCatalog();
        } catch (error) {
            catalog = undefined;
            topic.options.length = 1;
            search.disabled = topic.disabled = true;
            status.textContent = 'The bundled guides could not be opened.';
            retry.hidden = false;
        } finally {
            loading = false;
        }
    }

    for (const [control, event] of [[search, 'input'], [topic, 'change']]) {
        control.addEventListener(event, renderCatalog);
    }
    open.addEventListener('click', () => {
        if (!selected || open.disabled) return;
        const target = navigationTarget(selected.panel);
        target?.click();
        const control = byId(selected.control);
        const destination = document.querySelector('#main-content > .panel.active');
        if (control && destination?.contains(control) && control.getClientRects().length && !control.matches(':disabled')) {
            if (control.matches('[role="tab"]')) control.click();
            control.focus({preventScroll: true});
        }
    });
    retry.addEventListener('click', load);
    document.addEventListener('aem:panel', ({detail}) => { if (detail.panel === panel.id) void load(); });
    if (panel.classList.contains('active')) void load();
})();
