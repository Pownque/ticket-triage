"""ticket-triage library package.

`__version__` is the single source of truth for the build label. It feeds
`triage.py --version`, the dashboard `/api/summary` + `/api/autotriage`
payloads, and the UI footer. Release convention (PLAN.md §18): bump here,
add a CHANGELOG.md entry, and cut an annotated git tag together.
"""

__version__ = "alpha-0.0.3"