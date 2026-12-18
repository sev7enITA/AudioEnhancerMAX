#!/usr/bin/env python3
"""Render feature milestones, evidence and website links from JSON-LD."""

import argparse
import json
from html import escape
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
BASE = "https://www.fabriziodegni.com/AudioEnhancerMAX/"
GRAPH = "feature-graph.jsonld"
PAGES = {"en": "feature-atlas.html", "it": "feature-atlas-it.html"}
EXPLORERS = {"en": "feature-graph.html", "it": "feature-graph-it.html"}
LABS = {"en": "experimental-labs.html", "it": "experimental-labs-it.html"}
REVIEWS = {"en": "experimental-labs-dfir.html", "it": "experimental-labs-dfir-it.html"}
ROADMAP_WORKFLOWS = {
    "custody": {"F01", "F02", "F04", "F08", "F12", "F14", "F19"},
    "studio": {"F03", "F07", "F09", "F10", "F11", "F13", "F16", "F20"},
    "ai": {"F05", "F06", "F10", "F11", "F15", "F18"},
    "forensics": {"F03", "F08", "F16", "F17", "F18"},
    "integrations": {"F01", "F04", "F12", "F13", "F14", "F19", "F20"},
}

COPY = {
    "en": {
        "atlas": "Feature Atlas", "lang_switch": "Italiano", "skip": "Skip to content", "nav": "Site navigation",
        "original": "Original research proposal", "state": "Local QA", "build": "build", "next_gate": "Next gate", "roadmap": "Roadmap milestone",
        "evidence": "Controls and evidence", "evidence_scope": "Evidence scope", "relations": "Feature relationships",
        "subject": "Subject", "relation": "Relationship", "target": "Related entity",
        "controls": "Control", "result": "Observed result", "details": "See the checks and their scope",
        "graph": "Download JSON-LD", "explore": "Explore the feature graph", "research": "Labs research proposal", "technical": "DFIR technical review",
        "published": "Public availability", "state_description": "The recorded build was tested locally in the development channel. The second-Mac pilot is still pending.",
        "stable_link": "Current macOS Direct stable release", "about": "The atlas records which build supports a feature and what has been verified for it.",
        "boundary": "The proof covers one synthetic audio file, the local data-fork copy and its signed receipt. It leaves human identity, original capture time, resource forks and transfers after acquisition outside the verified scope.",
        "local_pass": "Passed in local QA",
        "links": {"motivation": "Motivates", "surface": "Available through", "verification": "Verified using", "artifact": "Produces", "coverage": "Partially covers", "build": "Tested in"},
    },
    "it": {
        "atlas": "Atlante delle funzionalità", "lang_switch": "English", "skip": "Vai al contenuto", "nav": "Navigazione del sito",
        "original": "Proposta originale di ricerca", "state": "QA locale", "build": "build", "next_gate": "Prossima verifica", "roadmap": "Tappa della roadmap",
        "evidence": "Controlli ed evidenze", "evidence_scope": "Ambito della verifica", "relations": "Relazioni della funzionalità",
        "subject": "Soggetto", "relation": "Relazione", "target": "Entità collegata",
        "controls": "Controllo", "result": "Esito osservato", "details": "Vedi i controlli e il loro ambito",
        "graph": "Scarica JSON-LD", "explore": "Esplora il grafo delle funzionalità", "research": "Proposta in Experimental Labs", "technical": "Revisione tecnica DFIR",
        "published": "Disponibilità pubblica", "state_description": "La build indicata è stata collaudata in locale sul canale Development. La prova sul secondo Mac è ancora da eseguire.",
        "stable_link": "Versione stabile macOS Direct", "about": "L’atlante indica in quale build è presente una funzionalità e quali controlli sono stati verificati.",
        "boundary": "La prova copre un file audio sintetico, la copia locale del data fork e la ricevuta firmata. Restano fuori dall’ambito verificato l’identità della persona, l’ora della registrazione originale, i resource fork e i trasferimenti successivi all’acquisizione.",
        "local_pass": "Superato in QA locale",
        "links": {"motivation": "Motiva", "surface": "Disponibile tramite", "verification": "Verificata tramite", "artifact": "Produce", "coverage": "Copre parzialmente", "build": "Provata nella build"},
    },
}


def linked_ids(value):
    if isinstance(value, dict):
        if "@id" in value:
            yield value["@id"]
        else:
            for item in value.values():
                yield from linked_ids(item)
    elif isinstance(value, list):
        for item in value:
            yield from linked_ids(item)


def graph_index(path):
    records = json.loads(path.read_text(encoding="utf-8"))["@graph"]
    nodes = {item["@id"]: item for item in records}
    if len(nodes) != len(records):
        raise ValueError("Duplicate graph entity")
    for node in records:
        for ref in linked_ids({key: value for key, value in node.items() if not key.startswith("@")}):
            if ref not in nodes:
                raise ValueError(f"Unresolved entity {ref} in {node['@id']}")
    return nodes


def milestone_details(nodes, identifier):
    milestone = nodes[identifier]
    build = nodes[milestone["build"]["@id"]]
    gate = nodes[milestone["nextGate"]["@id"]]
    evidence = [nodes[ref["@id"]] for ref in milestone["hasEvidence"]]
    accepted = {("local-qa", "passed")}
    if milestone["stage"] == "local-pilot":
        pilot = nodes[milestone["pilot"]["@id"]]
        if pilot["build"] != milestone["build"] or pilot["nextGate"] != milestone["nextGate"]:
            raise ValueError(f"{identifier} has inconsistent pilot references")
        accepted.update({("document-review", "transfer-held"), ("local-pilot", "passed"), ("local-pilot", "observed")})
    if (milestone["stage"] not in {"local-qa", "local-pilot"}
            or build["publicDistribution"] != "unreleased" or gate["result"] != "pending"
            or not any((node["scope"], node["result"]) == ("local-qa", "passed") for node in evidence)
            or any(node["@type"] != "Evidence" or (node["scope"], node["result"]) not in accepted
                   or node["build"] != milestone["build"] for node in evidence)):
        raise ValueError(f"{identifier} requires scoped evidence and a pending independent gate")
    return milestone, build, gate, evidence


def localized(node, field, lang):
    return escape(node[field][lang])


def build_label(build, lang):
    return f'{escape(build["name"][lang])} {escape(build["version"])} {COPY[lang]["build"]} {escape(build["buildNumber"])}'


def roadmap_milestone(code, label, priority, phase, content, links):
    short = code.lower()
    workflows = " ".join(workflow for workflow, codes in ROADMAP_WORKFLOWS.items() if code in codes)
    if not workflows:
        raise ValueError(f"{code} requires a Roadmap workflow")
    return f'''<section class="roadmap-milestone" id="{short}" aria-labelledby="{short}-roadmap-title" data-workflows="{workflows}">
    <div>
        <p class="milestone-label">Experimental Labs · {priority}</p>
        <h3 id="{short}-roadmap-title">{code} · {label}</h3>
        <p class="milestone-build">{phase}</p>
    </div>
    <div class="milestone-body">
        {content}
        <div class="milestone-links">{links}</div>
    </div>
</section>'''


def status_block(nodes, build, gate, lang, placement):
    words = COPY[lang]
    label = localized(nodes["#verified-copy"], "name", lang)
    version = build_label(build, lang)
    phase = f'<strong>{words["state"]}</strong> · {version}'
    atlas_link = f'<a href="{PAGES[lang]}#f01">{escape(words["atlas"])}</a>'
    if placement == "roadmap":
        content = (
            f"<p>{localized(nodes['#verified-copy'], 'description', lang)}</p>\n"
            f"        <p><strong>{words['next_gate']}</strong> · {localized(gate, 'name', lang)}. "
            f"{localized(gate, 'description', lang)}</p>"
        )
        links = (f'<a href="{LABS[lang]}#f01">{words["research"]}</a> {atlas_link} '
                 '<a href="status.html#mac-stable-427">Stable release record</a>')
        return roadmap_milestone("F01", label, "P0", phase, content, links)
    if placement == "review":
        return f'''<section id="f01-status" aria-labelledby="f01-review-title">
<h2 id="f01-review-title">F01 · {label}</h2>
<p>{phase}</p>
<p>{words['state_description']} <a href="{PAGES[lang]}#evidence">{words['details']}</a> · <a href="roadmap.html#f01" hreflang="en">{words['roadmap']}</a></p>
</section>'''
    return f'''<div class="card-body" aria-label="F01 · {label}">
<p>{phase}</p>
<p>{localized(nodes['#verified-copy'], 'description', lang)}</p>
<p><strong>{words['next_gate']}</strong> · {localized(gate, 'name', lang)}. {atlas_link} · <a href="roadmap.html#f01" hreflang="en">{words['roadmap']}</a></p>
<h3>{words['original']}</h3>
</div>'''


def update_block(html, marker, anchor, block):
    start, end = f"<!-- {marker}:start -->", f"<!-- {marker}:end -->"
    content = f"{start}\n{block}\n{end}"
    if start in html:
        before, separator, after = html.partition(start)
        _, separator, after = after.partition(end)
        if not separator:
            raise ValueError(f"Missing end marker for {marker}")
        return before + content + after
    if html.count(anchor) != 1:
        raise ValueError(f"Expected a unique anchor for {marker}")
    return html.replace(anchor, f"{anchor}\n{content}", 1)


def atlas(nodes, milestone, build, gate, evidence, lang, extra_sections, followups):
    words = COPY[lang]
    other = "it" if lang == "en" else "en"
    release = build_label(build, lang)
    title = localized(nodes["#verified-copy"], "name", lang)
    description = localized(nodes["#verified-copy"], "description", lang)
    feature, proposal = "#verified-copy", milestone["proposal"]["@id"]
    entry = nodes[feature]
    verifier = entry["verifiedThrough"]["@id"]
    relations = [
        (proposal, "motivation", feature), (feature, "surface", entry["exposedIn"]["@id"]),
        (feature, "verification", verifier), (verifier, "coverage", nodes[verifier]["partialCoverageOf"]["@id"]),
        *((feature, "artifact", artifact["@id"]) for artifact in entry["produces"]),
        (feature, "build", build["@id"]),
    ]
    rows = "\n".join(f"<tr><th scope=\"row\">{localized(nodes[source], 'name', lang)}</th><td>{words['links'][predicate]}</td>"
                     f"<td>{localized(nodes[target], 'name', lang)}</td></tr>" for source, predicate, target in relations)
    control_list = "\n".join(f"<li><strong>{localized(nodes[ref['@id']], 'name', lang)}</strong> {localized(nodes[ref['@id']], 'description', lang)}</li>"
                             for ref in entry["governedBy"])
    evidence_items = []
    for item in evidence:
        digest = item.get("dataSHA256") or item.get("receiptSHA256")
        hash_detail = f'<p>SHA-256 <code>{escape(digest)}</code></p>' if digest else ""
        heading = localized(item, "name", lang)
        evidence_items.append(f'<section class="card" id="{item["@id"][1:]}"><div class="card-body">'
                              f'<h3>{heading}</h3><p><strong>{words["local_pass"]}</strong> · '
                              f'<time datetime="{item["recordedOn"]}">{item["recordedOn"]}</time></p>'
                              f'<p>{localized(item, "description", lang)}</p>{hash_detail}</div></section>')
    checks = "\n".join(evidence_items)
    action_links = "".join(
        f'<a class="button" href="#{code.lower()}">{code} · {localized(nodes[scope[0]["feature"]["@id"]], "name", lang)}</a>'
        for code, scope in followups.items()
    )
    milestone_links = "".join(f'<li><a href="#{code.lower()}">{code}</a></li>' for code in followups)
    return f'''<!doctype html>
<html lang="{lang}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{words['atlas']} | AudioEnhancerMAX</title>
<meta name="description" content="{escape(words['about'], quote=True)}">
<link rel="canonical" href="{BASE + PAGES[lang]}">
<link rel="alternate" hreflang="en" href="{BASE + PAGES['en']}">
<link rel="alternate" hreflang="it" href="{BASE + PAGES['it']}">
<link rel="alternate" hreflang="x-default" href="{BASE + PAGES['en']}">
<link rel="alternate" type="application/ld+json" href="{GRAPH}">
<link rel="icon" href="img/icons/aem-mark.svg" type="image/svg+xml">
<link rel="stylesheet" href="experimental-labs.css">
</head>
<body>
<a class="skip" href="#content">{words['skip']}</a>
<header class="site-header"><div class="wrap header-wrap">
<a class="brand" href="./"><img alt="" width="32" height="32" src="img/icons/aem-mark.svg">AudioEnhancerMAX</a>
<nav class="site-nav" aria-label="{words['nav']}">
<a href="{LABS[lang]}">Experimental Labs</a><a href="roadmap.html#f01" hreflang="en">Roadmap</a>
<a href="{PAGES[lang]}" aria-current="page">{words['atlas']}</a><a href="{EXPLORERS[lang]}">{words['explore']}</a><a href="{PAGES[other]}" lang="{other}" hreflang="{other}">{words['lang_switch']}</a>
</nav>
</div></header>
<main class="wrap" id="content" tabindex="-1">
<header class="hero" id="f01">
<p class="breadcrumb">{words['atlas']} · P0</p>
<h1>F01 · {title}</h1>
<p class="lede">{description}</p>
<p><strong>{words['state']}</strong> · {release}</p>
<div class="actions">
<a class="button button-primary" href="{EXPLORERS[lang]}#f01-macos-direct">{words['explore']}</a><a class="button" href="#evidence">{words['evidence']}</a>{action_links}<a class="button" href="{GRAPH}" download="{GRAPH}">{words['graph']}</a>
</div>
</header>
<div class="layout">
<article class="body study">
<section id="availability" aria-labelledby="availability-title">
<h2 id="availability-title">{words['published']}</h2>
<p>{words['state_description']}</p><p><strong>{words['next_gate']}</strong> · {localized(gate, 'name', lang)}. {localized(gate, 'description', lang)}</p>
<p><a href="{LABS[lang]}#f01">{words['research']}</a> · <a href="roadmap.html#f01" hreflang="en">{words['roadmap']}</a> · <a href="status.html#mac-stable-427" hreflang="en">{words['stable_link']}</a></p>
</section>
<section id="relations" aria-labelledby="relations-title">
<h2 id="relations-title">{words['relations']}</h2>
<div class="table-scroll" tabindex="0" role="region" aria-labelledby="relations-title"><table>
<thead><tr><th scope="col">{words['subject']}</th><th scope="col">{words['relation']}</th><th scope="col">{words['target']}</th></tr></thead><tbody>
{rows}
</tbody></table></div>
</section>
<section id="evidence" aria-labelledby="evidence-title">
<h2 id="evidence-title">{words['evidence']}</h2>
<ul>{control_list}</ul>
{checks}
<h3>{words['evidence_scope']}</h3><p>{words['boundary']}</p>
<p><a href="{REVIEWS[lang]}">{words['technical']}</a></p>
</section>
{extra_sections}
</article>
<aside class="toc" aria-label="{words['atlas']}"><strong>{words['atlas']}</strong><ul>
<li><a href="#availability">{words['published']}</a></li><li><a href="#relations">{words['relations']}</a></li><li><a href="#evidence">{words['evidence']}</a></li>{milestone_links}
</ul></aside>
</div>
</main>
<footer class="footer"><p class="wrap"><a href="./">AudioEnhancerMAX</a> · <a href="{LABS[lang]}">Experimental Labs</a></p></footer>
</body>
</html>
'''


def milestone_block(nodes, scope, code, lang, placement):
    milestone, build, gate, evidence = scope
    feature = nodes[milestone["feature"]["@id"]]
    words = COPY[lang]
    short = code.lower()
    explorer_link = f'<a href="{EXPLORERS[lang]}{milestone["@id"]}">{words["explore"]}</a>'
    label = localized(feature, "name", lang)
    version = build_label(build, lang)
    summary = localized(feature, "description", lang)
    priority = escape(nodes[milestone["proposal"]["@id"]]["priority"])
    next_gate = localized(gate, "name", lang)
    atlas_link = f'<a href="{PAGES[lang]}#{short}">{words["atlas"]}</a>'
    roadmap_link = f'<a href="roadmap.html#{short}" hreflang="en">{words["roadmap"]}</a>'
    labs_link = f'<a href="{LABS[lang]}#{short}">{words["research"]}</a>'
    pilot_summary = ""
    if "pilot" in milestone:
        pilot = nodes[milestone["pilot"]["@id"]]
        pilot_link = f'{EXPLORERS[lang]}{pilot["@id"]}'
        pilot_summary = (
            f'<p><strong><a href="{pilot_link}">{localized(pilot, "name", lang)}</a></strong> '
            f'{localized(pilot, "description", lang)}</p>\n'
        )
    phase = f"<strong>{words['state']}</strong> · {version}"
    content = f"""<p>{summary}</p>
{pilot_summary}<p><strong>{words['next_gate']}</strong> · {next_gate}. {localized(gate, 'description', lang)}</p>"""
    header = f"<p>{phase}</p>\n{content}"
    if placement == "labs":
        return f"""<div class="card-body" aria-label="{code} · {label}">
{header}
<p>{atlas_link} · {explorer_link} · {roadmap_link}</p>
<h3>{words['original']}</h3>
</div>"""
    if placement == "roadmap":
        return roadmap_milestone(code, label, priority, phase, content.replace("\n", "\n        "),
                                 f"{labs_link} {atlas_link} {explorer_link}")
    if placement == "review":
        return f"""<section id="{short}-status" aria-labelledby="{short}-review-title">
<h2 id="{short}-review-title">{code} · {label}</h2>
{header}
<p>{atlas_link} · {explorer_link} · {roadmap_link}</p>
</section>"""
    items = "\n".join(
        f"<li><strong>{localized(nodes[ref['@id']], 'name', lang)}</strong> "
        f"{localized(nodes[ref['@id']], 'description', lang)}</li>" for ref in feature["governedBy"]
    )
    results = {
        ("document-review", "transfer-held"): {"en": "Transfer held", "it": "Consegna sospesa"},
        ("local-pilot", "observed"): {"en": "Observed in local pilot", "it": "Osservato nel pilota locale"},
        ("local-pilot", "passed"): {"en": "Passed in local pilot", "it": "Superato nel pilota locale"},
    }
    evidence_ids = dict.fromkeys([
        *(item["@id"] for item in evidence),
        *linked_ids(feature.get("supportedBy")),
        *linked_ids(milestone.get("supportedBy")),
    ])
    checks = []
    for identifier in evidence_ids:
        item = nodes[identifier]
        evidence_build = build_label(nodes[item["build"]["@id"]], lang)
        outcome = results.get((item["scope"], item["result"]), {}).get(lang, words["local_pass"])
        checks.append(
            f'<section class="card" id="{item["@id"][1:]}"><div class="card-body">'
            f'<h3>{localized(item, "name", lang)}</h3><p><strong>{outcome}</strong> · '
            f'<time datetime="{item["recordedOn"]}">{item["recordedOn"]}</time> · {evidence_build}</p>'
            f'<p>{localized(item, "description", lang)}</p></div></section>'
        )
    checks_html = "\n".join(checks)
    return f"""<section id="{short}" aria-labelledby="{short}-atlas-title">
<h2 id="{short}-atlas-title">{code} · {label}</h2>
{header}
<p>{localized(nodes[feature['supportsFormat']['@id']], 'description', lang)}</p>
<h3>{words['evidence']}</h3>
<ul>{items}</ul>
{checks_html}
<p>{labs_link} · {roadmap_link} · {explorer_link} · <a href="{REVIEWS[lang]}#{short}-status">{words['technical']}</a></p>
</section>"""


def sitemap(html, evidence_date):
    roadmap_date = re.compile(r"(<loc>" + re.escape(BASE + "roadmap.html") + r"</loc>\s*<lastmod>)\d{4}-\d{2}-\d{2}")
    match = roadmap_date.search(html)
    if match:
        previous_date = match[0][-10:]
        html = roadmap_date.sub(lambda existing: existing[1] + max(previous_date, evidence_date), html, count=1)
    urls = "\n".join(f'''  <url>
    <loc>{BASE + page}</loc>
    <lastmod>{evidence_date}</lastmod>
    <xhtml:link rel="alternate" hreflang="en" href="{BASE + group['en']}"/>
    <xhtml:link rel="alternate" hreflang="it" href="{BASE + group['it']}"/>
    <xhtml:link rel="alternate" hreflang="x-default" href="{BASE + group['en']}"/>
  </url>''' for group in (PAGES, EXPLORERS) for page in group.values())
    marker = "feature-atlas-urls"
    if f"<!-- {marker}:start -->" in html:
        return update_block(html, marker, "", urls)
    if html.count("</urlset>") != 1:
        raise ValueError("Invalid sitemap closing tag")
    return html.replace("</urlset>", f"<!-- {marker}:start -->\n{urls}\n<!-- {marker}:end -->\n</urlset>", 1)


def insert_after(html, marker, section_start, closing_tag, block):
    if f"<!-- {marker}:start -->" in html:
        return update_block(html, marker, "", block)
    start = html.index(section_start)
    end = html.index(closing_tag, start) + len(closing_tag)
    return update_block(html, marker, html[start:end], block)


def render(directory):
    nodes = graph_index(directory / GRAPH)
    milestone, build, gate, evidence = milestone_details(nodes, "#f01-macos-direct")
    followups = {
        identifier[1:4].upper(): milestone_details(nodes, identifier)
        for identifier in sorted(nodes)
        if re.fullmatch(r"#f[0-9]{2}-(?:macos-direct|linux-guest)", identifier) and identifier != "#f01-macos-direct"
    }

    def read(name):
        return (directory / name).read_text(encoding="utf-8")

    roadmap_html = update_block(read("roadmap.html"), "feature-atlas-f01", '<div class="milestone-list" id="milestone-list">',
                                status_block(nodes, build, gate, "en", "roadmap"))
    roadmap_html = update_block(roadmap_html, "feature-graph-roadmap-link", '<li><a href="experimental-labs.html">Experimental Labs</a></li>',
                                '                <li><a href="feature-graph.html">Feature Graph</a></li>')
    shortcut_milestones = {"F01": milestone, **{code: scope[0] for code, scope in followups.items()}}
    shortcuts = "\n".join(
        f'                    <a href="#{code.lower()}"><span class="milestone-code">{code}</span>'
        f'<span>{localized(nodes[item["feature"]["@id"]], "name", "en")}</span></a>'
        for code, item in shortcut_milestones.items()
    )
    roadmap_html = update_block(roadmap_html, "roadmap-shortcuts", '<nav class="pilot-index" aria-label="Milestone shortcuts">',
                                shortcuts)
    preceding = "<!-- feature-atlas-f01:end -->"
    for code, scope in followups.items():
        marker = f"feature-atlas-{code.lower()}"
        roadmap_html = update_block(roadmap_html, marker, preceding,
                                    milestone_block(nodes, scope, code, "en", "roadmap"))
        preceding = f"<!-- {marker}:end -->"
    results = {"roadmap.html": roadmap_html}
    for lang in COPY:
        labs, reviews = LABS[lang], REVIEWS[lang]
        labs_html = read(labs).replace("The baseline distinguishes", "The research baseline distinguished", 1)
        labs_html = labs_html.replace("The research baseline compared", "The research baseline distinguished", 1)
        labs_html = labs_html.replace("La baseline distingue", "La baseline della ricerca confrontava", 1)
        graph_action = f'<a class="button" href="{EXPLORERS[lang]}">{COPY[lang]["explore"]}</a>'
        marker = "feature-graph-labs"
        labs_html = labs_html.replace(f"<!-- {marker}:start -->{graph_action}</div>", "</div>", 1)
        if f"<!-- {marker}:start -->" in labs_html:
            labs_html = update_block(labs_html, marker, "", graph_action)
        else:
            actions_start = '<div class="actions">'
            labs_html = update_block(labs_html, marker, actions_start, graph_action)
        labs_html = insert_after(labs_html, "feature-atlas-f01", 'id="f01">', "</summary>",
                                 status_block(nodes, build, gate, lang, "labs"))
        review_html = insert_after(read(reviews), "feature-atlas-f01", '<div class="actions">', "</header>",
                                   status_block(nodes, build, gate, lang, "review"))
        extra_sections = []
        preceding = "<!-- feature-atlas-f01:end -->"
        for code, scope in followups.items():
            short = code.lower()
            marker = f"feature-atlas-{short}"
            labs_html = insert_after(labs_html, marker, f'id="{short}">', "</summary>",
                                     milestone_block(nodes, scope, code, lang, "labs"))
            review_html = update_block(review_html, marker, preceding,
                                       milestone_block(nodes, scope, code, lang, "review"))
            preceding = f"<!-- {marker}:end -->"
            extra_sections.append(milestone_block(nodes, scope, code, lang, "atlas"))
        results[labs], results[reviews] = labs_html, review_html
        results[PAGES[lang]] = atlas(nodes, milestone, build, gate, evidence, lang, "\n".join(extra_sections), followups)
    dates = [item["recordedOn"] for item in evidence]
    dates.extend(item["recordedOn"] for scope in followups.values() for item in scope[-1])
    results["sitemap.xml"] = sitemap(read("sitemap.xml"), max(dates))
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", nargs="?", type=Path, default=ROOT / "web")
    parser.add_argument("--check", action="store_true", help="Fail if generated views differ on disk")
    args = parser.parse_args()
    for filename, rendered in render(args.directory).items():
        path = args.directory / filename
        if args.check:
            if not path.exists() or path.read_text(encoding="utf-8") != rendered:
                raise SystemExit(f"Out of date: {path}")
        else:
            path.write_text(rendered, encoding="utf-8")
