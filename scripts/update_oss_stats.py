"""Refresh the public OSS contribution section of the profile README."""
import datetime as dt
import html
import json
import os
import re
from collections import defaultdict
from pathlib import Path
from urllib.parse import urlencode, urlparse
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

USER = "Devesh-Yadav10"
BASE = f"is:pr is:public author:{USER}"
START = "<!-- OSS-STATS:START -->"
END = "<!-- OSS-STATS:END -->"
README = Path(__file__).resolve().parents[1] / "README.md"


def api(path, **params):
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "profile-oss-stats",
    }
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    with urlopen(Request("https://api.github.com/" + path + "?" + urlencode(params), headers=headers), timeout=30) as response:
        return json.load(response)


def search(query):
    """Fetch every matching PR or fail without publishing partial statistics."""
    items = []
    total = None
    for page in range(1, 11):
        result = api("search/issues", q=query, sort="created", order="asc", per_page=100, page=page)
        count = result["total_count"]
        if result.get("incomplete_results") or count > 1000 or (total is not None and count != total):
            raise RuntimeError("GitHub search incomplete, changing, or above its 1000-result limit")
        total = count
        items.extend(result["items"])
        if len(items) >= total:
            break
    if len(items) != total or len({item["id"] for item in items}) != total:
        raise RuntimeError("GitHub search returned an inconsistent result set")
    return items


def repo_name(pr):
    parts = urlparse(pr["repository_url"]).path.strip("/").split("/")
    if len(parts) != 3 or parts[0] != "repos" or not all(re.fullmatch(r"[A-Za-z0-9_.-]+", p) for p in parts[1:]):
        raise ValueError("Unexpected repository URL")
    return "/".join(parts[1:])


def external(pr):
    return repo_name(pr).split("/")[0].casefold() != USER.casefold()


def last_year(today):
    try:
        return today.replace(year=today.year - 1)
    except ValueError:
        return today.replace(year=today.year - 1, day=28)


def safe_title(value):
    # External PR titles are untrusted; prevent Markdown or HTML injection.
    value = html.escape(" ".join(value.split()))
    return value.translate(str.maketrans({
        "|": "&#124;", "[": "&#91;", "]": "&#93;",
        "*": "&#42;", "_": "&#95;", "~": "&#126;",
        chr(96): "&#96;", "\\": "&#92;",
    }))


def link(query):
    return "https://github.com/search?" + urlencode({"q": query, "type": "pullrequests"})


def render(today, all_prs, merged_prs, recent_merged_prs, own_repos):
    since = last_year(today).isoformat()
    all_ids = {p["id"] for p in all_prs}
    merged_ids = {p["id"] for p in merged_prs}
    recent_merged_ids = {p["id"] for p in recent_merged_prs}
    if not recent_merged_ids <= merged_ids <= all_ids:
        raise RuntimeError("Search results changed during refresh; try again later")
    merged_external = [p for p in merged_prs if external(p)]
    recent_merged = [p for p in recent_merged_prs if external(p)]
    ext = [p for p in all_prs if external(p)]
    recent = [p for p in ext if p["created_at"][:10] >= since]
    def metrics(prs, merged):
        return (
            len(merged),
            len(prs),
            sum(p["state"] == "open" for p in prs),
            sum(p["state"] == "closed" and p["id"] not in merged_ids for p in prs),
            len({repo_name(p).casefold() for p in prs}),
            len({repo_name(p).casefold() for p in merged}),
        )
    names = [
        "**Merged external pull requests**", "External pull requests opened",
        "External pull requests currently open", "Closed without merging",
        "Distinct external repositories with PRs", "Distinct external repositories with merged PRs",
    ]
    period = metrics(recent, recent_merged)
    lifetime = metrics(ext, merged_external)
    base = BASE + f" -user:{USER}"
    lines = [
        f"#### Contribution snapshot — {today.strftime('%d %B %Y')}",
        "",
        f"Public pull requests authored by [@{USER}](https://github.com/{USER}), targeting repositories owned by other accounts. The rolling 12-month window starts on {since}. Merges are counted by merge date; other period metrics use PR creation date.",
        "",
        "| Metric | Last 12 months | All time |",
        "| :--- | ---: | ---: |",
    ]
    for idx, (name, a, b) in enumerate(zip(names, period, lifetime)):
        lines.append(f"| {name} | {'**'+str(a)+'**' if idx == 0 else a} | {'**'+str(b)+'**' if idx == 0 else b} |")
    lines += [
        "",
        "**Live GitHub evidence:** " + " · ".join(
            f"[{label}]({link(query)})"
            for label, query in [
                ("Merged PRs in the snapshot period", base + " is:merged merged:>=" + since),
                ("All merged external PRs", base + " is:merged"),
                ("Open external PRs", base + " is:open"),
                ("All external PRs", base),
            ]
        ) + f" · [Contribution activity](https://github.com/{USER}?tab=overview)",
        "",
        "Automatically refreshed by GitHub Actions every six hours. Open PRs and PRs targeting my own repositories do not count toward external merges. Counts reflect public GitHub records, not submissions or approvals.",
        "",
        f"Broader GitHub activity: **{len(all_prs)}** public authored PRs (including personal repositories) and **{own_repos}** public non-fork repositories. These are separate from the external contribution totals.",
        "",
        "<details>",
        "<summary>Explore merged PRs by upstream project</summary>",
        "",
        "| Upstream repository | Merged PRs | Contributions |",
        "| :--- | ---: | :--- |",
    ]
    groups = defaultdict(list)
    for pr in recent_merged:
        groups[repo_name(pr)].append(pr)
    for repo, prs in sorted(groups.items(), key=lambda item: (-len(item[1]), item[0].casefold())):
        entries = []
        for pr in sorted(prs, key=lambda p: p["number"], reverse=True):
            n = int(pr["number"])
            entries.append(f"[#{n}](https://github.com/{repo}/pull/{n}) {safe_title(pr['title'])}")
        lines.append(f"| [{repo}](https://github.com/{repo}) | {len(prs)} | " + " · ".join(entries) + " |")
    if not groups:
        lines.append("| — | 0 | No merged external PRs in this period |")
    older = len(merged_external) - len(recent_merged)
    if older:
        lines += ["", f"Earlier merged external PRs: **{older}** — [view history]({link(base+' is:merged merged:<'+since)})."]
    lines += ["", "</details>"]
    return "\n".join(lines)


def replace_section(original, section):
    if original.count(START) != 1 or original.count(END) != 1:
        raise RuntimeError("README must contain exactly one pair of OSS stats markers")
    prefix, remainder = original.split(START)
    _, suffix = remainder.split(END)
    return prefix + START + "\n\n" + section + "\n\n" + END + suffix


def main():
    today = dt.datetime.now(ZoneInfo("Asia/Kolkata")).date()
    since = last_year(today).isoformat()
    all_prs = search(BASE)
    merged = search(BASE + " is:merged")
    recent = search(BASE + " is:merged merged:>=" + since)
    repos = api("search/repositories", q=f"user:{USER} is:public fork:false", per_page=1)
    if repos.get("incomplete_results"):
        raise RuntimeError("Incomplete repository search")
    current = README.read_text(encoding="utf-8")
    updated = replace_section(current, render(today, all_prs, merged, recent, repos["total_count"]))
    if current != updated:
        README.write_text(updated, encoding="utf-8")
        print("Updated OSS contribution statistics")
    else:
        print("OSS contribution statistics are unchanged")


if __name__ == "__main__":
    main()
