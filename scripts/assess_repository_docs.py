"""Check the repository homepage and its linked quality documentation offline."""

import re
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
GITHUB = "https://github.com/sev7enITA/AudioEnhancerMAX"
SONAR = "https://sonarcloud.io"
LINK = re.compile(r"\[[^\]\n]+\]\(([^\s()]+)\)")
RELEASES = {
    ("Mac", "App Store"): "https://apps.apple.com/app/audioenhancermax/id6791591803",
    ("Mac", "Earlier direct stable"): f"{GITHUB}/releases/tag/",
    ("Mac", "Direct beta"): f"{GITHUB}/releases/tag/",
    ("iPhone and iPad", "App Store"): "https://apps.apple.com/app/audioenhancermax-companion/id6839935301",
    ("Android", "Direct beta"): f"{GITHUB}/releases/tag/",
}
TEMPLATES = {
    "bug_report.md": "bug",
    "documentation.md": "documentation",
    "feature_request.md": "enhancement",
    "research_feedback.md": "feedback",
}


def markdown_anchors(path):
    headings = re.findall(r"^#{1,6} (.+)$", path.read_text(encoding="utf-8"), re.MULTILINE)
    return {re.sub(r"[^\w -]", "", heading.strip().lower()).replace(" ", "-") for heading in headings}


def main():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    headings = re.findall(r"^## (.+)$", readme, re.MULTILINE)
    problems = []
    for heading in ("Downloads", "Workflow", "Documentation", "Transparency and AI Governance"):
        if headings.count(heading) != 1:
            problems.append(f"README must contain one '{heading}' section.")

    for filename in ("README.md", "docs/capabilities-and-versions.md", "docs/repository-quality.md"):
        path = ROOT / filename
        contents = path.read_text(encoding="utf-8")
        for target in LINK.findall(contents):
            url = urlsplit(target)
            if url.scheme or url.netloc:
                continue
            destination = path.parent / unquote(url.path) if url.path else path
            if not destination.exists():
                problems.append(f"{filename} links to missing path {target}.")
            elif url.fragment and destination.suffix == ".md":
                if unquote(url.fragment) not in markdown_anchors(destination):
                    problems.append(f"{filename} links to missing section {target}.")

    for workflow in ("ci.yml", "repository-assessment.yml"):
        workflow_url = f"{GITHUB}/actions/workflows/{workflow}"
        badge = f"]({workflow_url}/badge.svg?branch=main&event=push)]({workflow_url}"
        if badge not in readme or not (ROOT / ".github/workflows" / workflow).is_file():
            problems.append(f"README needs the main push badge and workflow link for {workflow}.")

    workflow = readme.partition("\n## Workflow\n")[2].partition("\n## ")[0]
    if not re.search(r"^`{3}mermaid\n[\s\S]+?^`{3}$", workflow, re.MULTILINE):
        problems.append("README workflow needs a Mermaid diagram.")

    if f"[Latest release]({GITHUB}/releases/latest)" not in readme:
        problems.append("README must link to the current GitHub release.")

    project = "sev7enITA_AudioEnhancerMAX"
    for metric in ("alert_status", "reliability_rating", "security_rating", "sqale_rating", "duplicated_lines_density"):
        badge = f"{SONAR}/api/project_badges/measure?project={project}&metric={metric}"
        if f"]({badge})]({SONAR}/dashboard?id={project})" not in readme:
            problems.append(f"README needs the SonarQube badge for {metric} linked to its project.")

    rows = set()
    seen_destinations = set()
    downloads = readme.partition("\n## Downloads\n")[2].partition("\n## ")[0]
    for line in downloads.splitlines():
        if not line.startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        channel = tuple(cells[:2])
        if channel not in RELEASES:
            continue
        links = LINK.findall(cells[2]) if len(cells) == 4 else []
        if channel in rows or len(links) != 1 or not cells[3]:
            problems.append(f"Invalid or duplicate release row for {channel}.")
            continue
        destination = links[0]
        expected_url = RELEASES[channel]
        if channel[1] == "App Store":
            if destination != expected_url:
                problems.append(f"Unexpected store listing for {channel}.")
        else:
            version = re.search(r"\b\d+\.\d+\.\d+\b", cells[2])
            tag = destination.removeprefix(expected_url)
            suffixes = {"Android": r"-mobile-beta\.\d+", "Mac": r"-beta\.\d+"}
            suffix = suffixes[channel[0]] if channel[1] == "Direct beta" else ""
            if not destination.startswith(expected_url) or not version or not re.fullmatch(
                "v" + re.escape(version[0]) + suffix, tag
            ):
                problems.append(f"Release tag {tag} does not match the displayed version for {channel}.")
        if destination in seen_destinations:
            problems.append(f"Release channels share a destination: {destination}.")
        seen_destinations.add(destination)
        rows.add(channel)

    for channel in RELEASES.keys() - rows:
        problems.append(f"Missing release row for {channel}.")
    for template, label in TEMPLATES.items():
        text = (ROOT / ".github/ISSUE_TEMPLATE" / template).read_text(encoding="utf-8")
        front_matter = re.match(r"^---\n(.*?)\n---", text, re.DOTALL)
        if not front_matter or f"labels: {label}" not in front_matter[1].splitlines():
            problems.append(f"{template} should default to '{label}'.")

    if problems:
        raise SystemExit("\n".join(sorted(problems)))
    print("Repository assessment passed: homepage, documentation links, badges, channels and issue templates.")


if __name__ == "__main__":
    main()
