# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

"""TDS Stakeholders: the names the shared list compares. Pure: no `frappe` import.

Two names are the same company when they are equal after ignoring capitals and extra spaces ("Made-up  Builders"
and "made-up builders"). Nothing else is merged: no typo fixes, no punctuation folding. The doctype's uniqueness
check (`TDSStakeholders.validate`) and the seed patch (`patches/v3_0/seed_tds_stakeholders`) both fold with this.
"""

import re
from collections import Counter
from dataclasses import dataclass, field

# The six TDS setup boxes, in the dialog's order. Also the doctype's Type options (pinned by test).
STAKEHOLDER_TYPES = ("Client", "Project Manager", "Architect", "Consultant", "GC Contractor", "MEP Contractor")


def fold_stakeholder_name(name: str | None) -> str:
    """`name` as the list compares it: trimmed, inner runs of spaces made one, lower case."""
    return re.sub(r"\s+", " ", name or "").strip().lower()


# ── Seed: the list as first filled from every project's TDS setup ─────────────────────────────────────────────


@dataclass(frozen=True)
class Usage:
    """One name typed into one setup box of one project, with that box's logo URL."""

    project: str
    role: str
    name: str | None
    logo: str | None = None


@dataclass
class PlannedCompany:
    """A company the seed adds: its spelling, Types, logo (and the project it comes from) and every use.

    `types`: every role it was used in, once each, in the setup dialog's order. `type`: the one used most (a tie: the
    newest project's), kept for the old single-Type field until that field is removed."""

    name: str
    type: str
    logo: str | None
    logo_project: str | None
    sources: list = field(default_factory=list)
    types: list = field(default_factory=list)


@dataclass(frozen=True)
class SkippedUsage:
    """One use the seed leaves out, and why: "blank", "NA" or "test project"."""

    project: str
    role: str
    name: str
    reason: str


@dataclass
class SeedPlan:
    """What the seed would add (`companies`, each a `PlannedCompany`) and every use it left out (`skipped`)."""

    companies: list
    skipped: list


def plan_stakeholders(usages, skip_projects=()):
    """The companies to seed from `usages`, which run NEWEST PROJECT FIRST.

    - A blank name, "NA" (any case) and every use on a project in `skip_projects` are skipped.
    - Names stay as typed: the only collapse is names equal after ignoring capitals and extra spaces, and the
      company keeps the spelling typed most often (a tie: the newest project's).
    - Types: every role the name was used in, once each, in the setup dialog's order (owner, 2026-12-04). The old
      single Type is the role used most often (a tie: the newest project's).
    - Logo: the newest project's that has one for the name, in any role.
    """
    skipped = []
    groups: dict[str, list[Usage]] = {}
    for usage in usages:
        typed = (usage.name or "").strip()
        if usage.project in skip_projects:
            reason = "test project"
        elif not typed:
            reason = "blank"
        elif fold_stakeholder_name(typed) == "na":
            reason = "NA"
        else:
            reason = None
        if reason:
            skipped.append(SkippedUsage(usage.project, usage.role, typed, reason))
            continue
        groups.setdefault(fold_stakeholder_name(typed), []).append(usage)

    companies = []
    for uses in groups.values():
        with_logo = next((u for u in uses if u.logo), None)
        companies.append(
            PlannedCompany(
                name=_most_used([u.name.strip() for u in uses]),
                type=_most_used([u.role for u in uses]),
                logo=with_logo.logo if with_logo else None,
                logo_project=with_logo.project if with_logo else None,
                sources=[(u.project, u.role) for u in uses],
                types=[t for t in STAKEHOLDER_TYPES if any(u.role == t for u in uses)],
            )
        )
    return SeedPlan(companies=companies, skipped=skipped)


def _most_used(values):
    """The value seen most often; a tie goes to the one seen first (the newest project's)."""
    counts = Counter(values)
    return max(values, key=lambda v: (counts[v], -values.index(v)))
