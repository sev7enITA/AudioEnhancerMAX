(() => {
  "use strict";

  const language = document.documentElement.lang === "it" ? "it" : "en";
  const translations = {
    en: {
      types: {
        Proposal: "Proposal", Feature: "Feature", Surface: "App surface", ArtifactType: "Artifact",
        Build: "Build", Milestone: "Milestone", Control: "Control", Evidence: "Evidence", Gate: "Next gate",
      },
      predicates: {
        motivates: "Motivates", exposedIn: "Available through", produces: "Produces", verifiedThrough: "Verified through",
        governedBy: "Governed by", complementedBy: "Complemented by", partialCoverageOf: "Partially covers",
        localMilestone: "Has local milestone", feature: "Implements feature", proposal: "Responds to proposal",
        build: "Tested in build", pilot: "Pilot", nextGate: "Next gate", hasEvidence: "Supported by evidence", verifies: "Verifies",
        supportedBy: "Supported by", observedOn: "Observed on", motivatedBy: "Motivated by",
        extendsFeature: "Extends feature", consumes: "Uses as input", supportsFormat: "Supports format",
        accepts: "Accepts", contains: "Contains", appliesTo: "Applies to", specializes: "Specializes",
        reuses: "Reuses", dependsOn: "Depends on", sharesSurfaceWith: "Shares app surface with", signs: "Signs", anchors: "Anchors",
      },
      fields: {
        identifier: "Identifier", priority: "Priority", command: "Command", signatureAlgorithm: "Signature",
        algorithm: "Algorithm", platform: "Platform", distribution: "Distribution", channel: "Channel",
        version: "Version", buildNumber: "Build", revision: "Revision", publicDistribution: "Public availability",
        stage: "Stage", scope: "Scope", result: "Result", recordedOn: "Observed on", fixture: "Test fixture",
        byteCount: "Bytes", hashedArtifact: "Hashed artifact", dataSHA256: "SHA-256",
        receiptSHA256: "Receipt SHA-256", contentType: "Content type",
      },
      values: { "local-qa": "Local QA", "local-pilot": "Local pilot", "document-review": "Document review",
        partial: "Partial", observed: "Observed", "transfer-held": "Transfer held", passed: "Passed", pending: "Pending", unreleased: "Unreleased", development: "Development" },
      nodeCount: count => count === 1 ? "1 node" : `${count} nodes`,
      more: count => `Show ${count} more`,
      all: count => `View all ${count} relationships`,
      empty: "No nodes match these filters.",
      clear: "Clear filters",
      noLinks: "No links",
      destination: "Open related page",
    },
    it: {
      types: {
        Proposal: "Proposta", Feature: "Funzionalità", Surface: "Interfaccia", ArtifactType: "Artefatto",
        Build: "Build", Milestone: "Tappa", Control: "Controllo", Evidence: "Evidenza", Gate: "Prossima verifica",
      },
      predicates: {
        motivates: "Motiva", exposedIn: "Disponibile tramite", produces: "Produce", verifiedThrough: "Verificata tramite",
        governedBy: "Governata da", complementedBy: "Completata da", partialCoverageOf: "Copre in parte",
        localMilestone: "Ha una tappa locale", feature: "Implementa la funzionalità", proposal: "Risponde alla proposta",
        build: "Provata nella build", pilot: "Pilota", nextGate: "Prossima verifica", hasEvidence: "Supportata da evidenze", verifies: "Verifica",
        supportedBy: "Supportata da", observedOn: "Osservata su", motivatedBy: "Motivata da",
        extendsFeature: "Estende la funzionalità", consumes: "Usa come input", supportsFormat: "Supporta il formato",
        accepts: "Accetta", contains: "Contiene", appliesTo: "Si applica a", specializes: "Specializza",
        reuses: "Riutilizza", dependsOn: "Dipende da", sharesSurfaceWith: "Condivide l’interfaccia con", signs: "Firma", anchors: "Vincola",
      },
      fields: {
        identifier: "Identificatore", priority: "Priorità", command: "Comando", signatureAlgorithm: "Firma",
        algorithm: "Algoritmo", platform: "Piattaforma", distribution: "Distribuzione", channel: "Canale",
        version: "Versione", buildNumber: "Build", revision: "Revisione", publicDistribution: "Disponibilità pubblica",
        stage: "Stato", scope: "Ambito", result: "Esito", recordedOn: "Data della prova", fixture: "Campione di prova",
        byteCount: "Byte", hashedArtifact: "File dell’evidenza", dataSHA256: "SHA-256",
        receiptSHA256: "SHA-256 della ricevuta", contentType: "Tipo di contenuto",
      },
      values: { "local-qa": "QA locale", "local-pilot": "Pilota locale", "document-review": "Verifica documentale",
        partial: "Parziale", observed: "Osservato", "transfer-held": "Consegna sospesa", passed: "Superato", pending: "In attesa", unreleased: "Non pubblicata", development: "Development" },
      nodeCount: count => count === 1 ? "1 nodo" : `${count} nodi`,
      more: count => `Mostra altri ${count} collegamenti`,
      all: count => `Vedi tutte le relazioni (${count})`,
      empty: "Nessun nodo corrisponde ai filtri.",
      clear: "Azzera filtri",
      noLinks: "Nessun collegamento",
      destination: "Apri la pagina collegata",
    },
  };
  const words = translations[language];
  const get = id => document.getElementById(id);
  const elements = {
    workbench: get("graph-workbench"), loading: get("graph-loading"), error: get("graph-error"),
    unavailable: get("graph-unavailable"), retry: get("graph-retry"), search: get("node-search"),
    filter: get("node-type"), clear: get("clear-filters"), count: get("graph-count"), catalog: get("graph-nodes"),
    diagram: get("graph-diagram"), center: get("graph-visual-focus"), visualIn: get("graph-visual-in"),
    visualOut: get("graph-visual-out"), details: get("graph-details"), incoming: get("graph-incoming"),
    outgoing: get("graph-outgoing"), relations: get("graph-relations"), all: get("graph-all"),
    alternate: get("graph-language"),
  };
  const alternateName = elements.alternate.getAttribute("href");
  const wires = elements.diagram.querySelector("svg");
  const svgNS = "http://www.w3.org/2000/svg";
  const linkLimit = 4;
  const lanePriorityTypes = ["Evidence", "Control", "Gate", "Feature"];
  const knownTypes = Object.keys(words.types);
  const data = new Map();
  const connections = new Map();
  const collator = new Intl.Collator(language, { numeric: true, sensitivity: "base" });
  let active;
  let moveFocus = false;

  function create(tag, className, value) {
    const item = document.createElement(tag);
    if (className) item.className = className;
    if (value !== undefined) item.textContent = value;
    return item;
  }

  function svg(tag, attributes = {}) {
    const item = document.createElementNS(svgNS, tag);
    for (const [attribute, value] of Object.entries(attributes)) item.setAttribute(attribute, value);
    return item;
  }

  function local(value) {
    if (typeof value === "string") return value;
    return value?.[language] ?? value?.en ?? value?.it ?? "";
  }

  function humanize(value) {
    return value.replace(/([a-z])([A-Z])/g, "$1 $2").replace(/[-_]/g, " ").replace(/^./, char => char.toUpperCase());
  }

  function name(node) {
    return local(node.name) || humanize(node["@id"].slice(1));
  }

  function type(node) {
    return Array.isArray(node["@type"]) ? node["@type"][0] : node["@type"];
  }

  function typeName(value) {
    return words.types[value] || humanize(value);
  }

  function predicateName(value) {
    return words.predicates[value] || humanize(value);
  }

  function kind(node) {
    const label = create("span", "graph-kind", typeName(type(node)));
    label.dataset.type = type(node);
    return label;
  }

  function textForSearch(value) {
    return value.normalize("NFD").replace(/\p{Diacritic}/gu, "").toLocaleLowerCase(language);
  }

  function references(value) {
    if (Array.isArray(value)) return value.flatMap(references);
    if (value && typeof value === "object") {
      return typeof value["@id"] === "string" ? [value["@id"]] : Object.values(value).flatMap(references);
    }
    return [];
  }

  function indexNodes(graph) {
    data.clear();
    connections.clear();
    for (const node of graph) {
      if (!node || !/^#[a-zA-Z0-9._-]+$/.test(node["@id"]) || typeof type(node) !== "string") continue;
      data.set(node["@id"], node);
      connections.set(node["@id"], { in: [], out: [] });
    }
    if (!data.size) throw new Error("Missing graph nodes");
    for (const [source, node] of data) {
      for (const [predicate, value] of Object.entries(node)) {
        if (predicate.startsWith("@")) continue;
        for (const target of new Set(references(value))) {
          if (!data.has(target)) continue;
          connections.get(source).out.push({ predicate, node: data.get(target) });
          connections.get(target).in.push({ predicate, node });
        }
      }
    }
  }

  function link(node, className) {
    const anchor = create("a", className);
    anchor.href = node["@id"];
    if (node === active) anchor.setAttribute("aria-current", "true");
    return anchor;
  }

  function sortedNodes() {
    return [...data.values()].sort((first, second) => {
      const byType = [type(first), type(second)].map(value =>
        knownTypes.includes(value) ? knownTypes.indexOf(value) : knownTypes.length
      );
      return byType[0] - byType[1] || collator.compare(name(first), name(second)) ||
        collator.compare(first["@id"], second["@id"]);
    });
  }

  function renderCatalog(revealActive = false) {
    const query = textForSearch(elements.search.value).trim();
    const filter = elements.filter.value;
    const matches = sortedNodes().filter(node => {
      const matchesType = !filter || filter === type(node);
      const searchable = [name(node), node["@id"], node.identifier ?? ""].join(" ");
      return matchesType && textForSearch(searchable).includes(query);
    });
    elements.clear.disabled = !query && !filter;
    elements.count.textContent = words.nodeCount(matches.length);
    const previousOffset = elements.catalog.scrollTop;
    elements.catalog.replaceChildren(...matches.map(node => {
      const item = create("li");
      const anchor = link(node, "graph-index-link");
      anchor.append(create("span", "", name(node)), kind(node));
      item.append(anchor);
      return item;
    }));
    elements.catalog.scrollTop = previousOffset;
    if (revealActive) {
      const current = elements.catalog.querySelector("[aria-current]");
      if (current) {
        const bounds = elements.catalog.getBoundingClientRect();
        const item = current.getBoundingClientRect();
        if (item.top < bounds.top || item.bottom > bounds.bottom) {
          elements.catalog.scrollTop += item.top - bounds.top;
        }
      }
    }
    if (!matches.length) {
      const item = create("li", "graph-empty", words.empty);
      const action = create("button", "", words.clear);
      action.type = "button";
      action.addEventListener("click", clearFilters);
      item.append(create("br"), action);
      elements.catalog.append(item);
    }
  }

  function clearFilters() {
    elements.search.value = "";
    elements.filter.value = "";
    renderCatalog();
    elements.search.focus();
  }

  function addFilterOptions() {
    const available = [...new Set([...data.values()].map(type))];
    for (const category of available.sort((a, b) => collator.compare(typeName(a), typeName(b)))) {
      const option = create("option", "", typeName(category));
      option.value = category;
      elements.filter.append(option);
    }
  }

  function graphNode(node, selected = false) {
    const item = selected ? create("div", "graph-node graph-node-current") : link(node, "graph-node");
    if (selected) item.tabIndex = -1;
    item.append(kind(node), create("strong", "", name(node)));
    return item;
  }

  function focusRelations(event) {
    if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    elements.relations.focus();
  }

  function drawLane(container, relations, reciprocal = []) {
    const distinct = new Map();
    for (const { node, predicate } of relations) {
      if (!distinct.has(node)) distinct.set(node, []);
      distinct.get(node).push(predicateName(predicate));
    }
    const reciprocalNodes = new Set(reciprocal.map(edge => edge.node));
    const nodes = [...distinct.keys()].sort((first, second) =>
      Number(reciprocalNodes.has(first)) - Number(reciprocalNodes.has(second)));
    const representativeNodes = lanePriorityTypes
      .map(category => nodes.find(node => type(node) === category))
      .filter(Boolean);
    const ordered = [...new Set([...representativeNodes, ...nodes])];
    const items = ordered.slice(0, linkLimit).map(node => {
      const item = create("li");
      const card = graphNode(node);
      card.append(create("span", "graph-edge-label", distinct.get(node).join(" · ")));
      item.append(card);
      return item;
    });
    if (distinct.size > linkLimit) {
      const item = create("li", "graph-lane-more");
      const all = create("a", "", words.more(distinct.size - linkLimit));
      all.href = "#graph-relations";
      all.addEventListener("click", focusRelations);
      item.append(all);
      items.push(item);
    }
    if (!items.length) items.push(create("li", "graph-lane-empty", words.noLinks));
    container.replaceChildren(...items);
  }

  function graphMarkers() {
    const defs = svg("defs");
    for (const direction of ["in", "out"]) {
      const marker = svg("marker", {
        id: `graph-arrow-${direction}`, class: `graph-arrow-${direction}`, markerWidth: "8",
        markerHeight: "8", refX: "7", refY: "4", orient: "auto", markerUnits: "userSpaceOnUse",
      });
      marker.append(svg("path", { d: "M0 0 L8 4 L0 8 L2 4 Z" }));
      defs.append(marker);
    }
    return defs;
  }

  function drawWires() {
    const center = elements.center.firstElementChild;
    const frame = elements.diagram.getBoundingClientRect();
    if (!center || !frame.width || !frame.height) return;
    const vertical = getComputedStyle(elements.diagram).getPropertyValue("--graph-axis").trim() === "vertical";
    const middle = center.getBoundingClientRect();
    const laneIn = elements.visualIn.getBoundingClientRect();
    const laneOut = elements.visualOut.getBoundingClientRect();
    const gutter = (laneIn.right + laneOut.left) / 2 - frame.left;
    const paths = [];
    for (const [direction, lane] of [["in", elements.visualIn], ["out", elements.visualOut]]) {
      const rects = [...lane.querySelectorAll(".graph-node")].map(node => node.getBoundingClientRect());
      rects.forEach((neighbor, index) => {
        let start;
        let end;
        let path;
        if (vertical) {
          const branchY = neighbor.top + neighbor.height / 2 - frame.top;
          const focusY = middle.bottom - frame.top + 1;
          if (direction === "in") {
            const rail = gutter - 3;
            path = `M${neighbor.right - frame.left + 1} ${branchY} H${rail} V${focusY + 2}`;
          } else {
            const rail = gutter + 3;
            path = `M${rail} ${focusY} V${branchY} H${neighbor.left - frame.left - 3}`;
          }
        } else {
          const [source, target] = direction === "in" ? [neighbor, middle] : [middle, neighbor];
          const spread = Math.min(7, middle.height / (rects.length + 1));
          const delta = spread * (index - (rects.length - 1) / 2);
          start = [source.right - frame.left + 1, source.top + source.height / 2 - frame.top + (source === middle ? delta : 0)];
          end = [target.left - frame.left - 3, target.top + target.height / 2 - frame.top + (target === middle ? delta : 0)];
          const bend = (start[0] + end[0]) / 2;
          path = `M${start.join(" ")} C${bend} ${start[1]} ${bend} ${end[1]} ${end.join(" ")}`;
        }
        paths.push(svg("path", {
          class: `graph-line graph-line-${direction}`, d: path, "marker-end": `url(#graph-arrow-${direction})`,
        }));
      });
    }
    wires.setAttribute("viewBox", `0 0 ${frame.width} ${frame.height}`);
    wires.replaceChildren(graphMarkers(), ...paths);
  }

  function readDestination(node) {
    const base = "https://www.fabriziodegni.com/AudioEnhancerMAX/";
    if (typeof node.url !== "string") return null;
    try {
      const destination = new URL(node.url, base);
      if (!destination.href.startsWith(base)) return null;
      const path = destination.href.slice(base.length);
      return language === "it" ? path.replace(/^feature-atlas\.html(?=$|[?#])/, "feature-atlas-it.html").replace(/^experimental-labs(\.html|\-dfir\.html)/, (_, ending) =>
        ending === ".html" ? "experimental-labs-it.html" : "experimental-labs-dfir-it.html"
      ) : path;
    } catch {
      return null;
    }
  }

  function renderDetails(node) {
    const title = create("h3", "", name(node));
    const details = [kind(node), title, create("code", "graph-entity-id", node["@id"])];
    const description = local(node.description);
    if (description) details.push(create("p", "graph-description", description));
    const facts = create("dl", "graph-facts");
    for (const [key, label] of Object.entries(words.fields)) {
      const value = node[key];
      if (typeof value !== "string" && typeof value !== "number") continue;
      const line = create("div");
      const labelElement = create("dt", "", label);
      const valueElement = create("dd");
      if (key === "recordedOn") {
        const date = create("time", "", value);
        date.dateTime = value;
        valueElement.append(date);
      } else {
        valueElement.textContent = words.values[value] || value;
      }
      line.append(labelElement, valueElement);
      facts.append(line);
    }
    if (facts.childElementCount) details.push(facts);
    const destination = readDestination(node);
    if (destination) {
      const anchor = create("a", "graph-entity-link", words.destination);
      anchor.href = destination;
      details.push(anchor);
    }
    elements.details.replaceChildren(...details);
  }

  function renderRelations(container, edges) {
    const rows = edges.map(({ node, predicate }) => {
      const item = create("li");
      const anchor = link(node, "graph-relation");
      anchor.append(create("span", "graph-predicate", predicateName(predicate)), create("span", "", name(node)));
      item.append(anchor);
      return item;
    });
    container.replaceChildren(...(rows.length ? rows : [create("li", "graph-empty", words.noLinks)]));
  }

  function selectedFromAddress() {
    let id = "";
    try {
      id = decodeURIComponent(location.hash);
    } catch {
      // Invalid escape sequences are handled as unknown fragments.
    }
    const requested = data.get(id);
    const newest = [...data.keys()].filter(key => /^#f[0-9]{2}-macos-direct$/.test(key)).sort().at(-1);
    const fallback = data.get(newest) || sortedNodes()[0];
    const isPageAnchor = ["#content", "#graph-relations", "#graph-workbench"].includes(id);
    elements.unavailable.hidden = !!requested || !location.hash || isPageAnchor;
    return requested || (isPageAnchor && active) || fallback;
  }

  function renderSelection(reveal = false) {
    active = selectedFromAddress();
    elements.alternate.href = alternateName + active["@id"];
    renderCatalog(reveal);
    const { in: incoming, out: outgoing } = connections.get(active["@id"]);
    const selected = graphNode(active, true);
    elements.center.replaceChildren(selected);
    drawLane(elements.visualIn, incoming);
    drawLane(elements.visualOut, outgoing, incoming);
    elements.all.textContent = words.all(incoming.length + outgoing.length);
    renderDetails(active);
    renderRelations(elements.incoming, incoming);
    renderRelations(elements.outgoing, outgoing);
    drawWires();
    if (moveFocus) {
      selected.focus();
      moveFocus = false;
    }
  }

  async function loadGraph() {
    elements.loading.hidden = false;
    elements.error.hidden = true;
    try {
      const response = await fetch("feature-graph.jsonld?v=development-freeze-1fee09cacf35", { credentials: "same-origin", cache: "no-cache" });
      if (!response.ok) throw new Error("Graph unavailable");
      const graph = (await response.json())["@graph"];
      if (!Array.isArray(graph)) throw new Error("Graph is not an array");
      indexNodes(graph);
      addFilterOptions();
      elements.workbench.hidden = false;
      renderSelection(true);
    } catch {
      elements.workbench.hidden = true;
      elements.error.hidden = false;
    } finally {
      elements.loading.hidden = true;
    }
  }

  elements.workbench.addEventListener("click", event => {
    const target = event.target.closest("a[href^='#']");
    if (target && !event.defaultPrevented && !event.ctrlKey && !event.metaKey && !event.shiftKey && !event.altKey) {
      const id = target.getAttribute("href");
      moveFocus = data.has(id) && location.hash !== id;
    }
  });
  elements.all.addEventListener("click", focusRelations);
  elements.clear.addEventListener("click", clearFilters);
  elements.search.addEventListener("input", () => renderCatalog());
  elements.filter.addEventListener("change", () => renderCatalog());
  elements.retry.addEventListener("click", loadGraph);
  window.addEventListener("hashchange", () => { if (data.size) renderSelection(true); });
  new ResizeObserver(drawWires).observe(elements.diagram);

  loadGraph();
})();
