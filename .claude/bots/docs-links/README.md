# docs-links

Find broken local file links in Markdown documentation without network access.

```sh
uv run python scripts/bots.py run docs-links
```

Argument: optional directory, default `.`; must remain in the project.

Writes `links.json`, including source paths, line numbers and broken destinations. Exit 1 for broken or outside-project links, 0 otherwise. Checks common inline links/images and reference definitions, ignoring fenced and inline code. URL fragments and queries are ignored; heading anchors, reference usage, HTML links, nested parentheses and full CommonMark syntax are not validated. Root-relative links resolve from the repository root. External URLs are skipped. Generated directories and symbolic links are skipped.

Requires Python 3.11+ standard library only. No external services, installations, or source changes. All output goes to the runner-provided directory under `var/bots/`. Invalid arguments or unreadable input fail the run.
