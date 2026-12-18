(() => {
  const toolbar = document.querySelector('#labs-controls');
  const list = document.querySelector('#labs-features');
  if (!toolbar || !list) return;
  const search = document.querySelector('#feature-search');
  const phase = document.querySelector('#feature-phase');
  const order = document.querySelector('#feature-order');
  const result = document.querySelector('#feature-count');
  const reset = document.querySelector('#feature-reset');
  const expand = document.querySelector('#feature-expand');
  const cards = [...list.querySelectorAll('details')];
  const italian = document.documentElement.lang === 'it';
  const labels = italian ? {
    results: (shown, total) => `${shown} di ${total} proposte`,
    empty: 'Nessuna proposta corrisponde alla ricerca.',
    expand: 'Apri i dettagli visibili',
    collapse: 'Chiudi i dettagli visibili',
  } : {
    results: (shown, total) => `${shown} of ${total} proposals`,
    empty: 'No proposals match your search.',
    expand: 'Expand visible details',
    collapse: 'Collapse visible details',
  };
  const fold = value => value.normalize('NFD').replace(/\p{Diacritic}/gu, '').toLocaleLowerCase('it');
  const indexed = cards.map(card => ({
    card, text: fold(card.textContent), phase: card.dataset.phase, score: Number(card.dataset.score),
    effort: Number(card.dataset.effort),
  }));

  function render() {
    const terms = fold(search.value).trim().split(/\s+/).filter(Boolean);
    const sorted = [...indexed];
    if (order.value === 'score') sorted.sort((a, b) => b.score - a.score);
    if (order.value === 'effort') sorted.sort((a, b) => a.effort - b.effort);
    let shown = 0;
    for (const item of sorted) {
      const match = (!phase.value || item.phase === phase.value) && terms.every(term => item.text.includes(term));
      item.card.hidden = !match;
      list.append(item.card);
      if (match) shown += 1;
    }
    result.textContent = shown ? labels.results(shown, cards.length) : labels.empty;
    expand.disabled = shown === 0;
    expand.textContent = labels.expand;
  }

  search.addEventListener('input', render);
  phase.addEventListener('change', render);
  order.addEventListener('change', render);
  reset.addEventListener('click', () => {
    search.value = phase.value = '';
    order.value = 'roadmap';
    render();
    search.focus();
  });
  expand.addEventListener('click', () => {
    const visible = cards.filter(card => !card.hidden);
    const open = visible.some(card => !card.open);
    for (const card of visible) card.open = open;
    expand.textContent = open ? labels.collapse : labels.expand;
  });
  function revealAnchor() {
    const match = /^#(f\d{2})$/i.exec(location.hash);
    if (!match) return;
    const card = document.getElementById(match[1].toLowerCase());
    if (!card) return;
    if (card.hidden) {
      search.value = phase.value = '';
      render();
    }
    card.open = true;
    card.scrollIntoView({block: 'start'});
  }
  window.addEventListener('hashchange', revealAnchor);
  let printStates = [];
  window.addEventListener('beforeprint', () => {
    printStates = cards.map(card => [card.hidden, card.open]);
    for (const card of cards) {
      card.hidden = false;
      card.open = true;
    }
  });
  window.addEventListener('afterprint', () => {
    cards.forEach((card, index) => {
      if (!printStates[index]) return;
      [card.hidden, card.open] = printStates[index];
    });
    printStates = [];
  });
  toolbar.hidden = false;
  render();
  revealAnchor();
})();
