"""Command line: `grants discover`, `grants list`, `grants export`, `grants queries`."""

from __future__ import annotations

import argparse
import csv
import json
import sys

from . import db
from .settings import load_settings, load_yaml

SHEET_COLUMNS = [
    "Opportunity", "Stage", "Decision", "Score", "Deadline", "Applicant", "Funder",
    "Award size", "Eligibility", "Questions for shaping call", "Official page", "Found via",
]


def cmd_queries(_args) -> None:
    from .discover import generated_queries

    cfg = load_yaml("search.yaml")
    for q in cfg["linkedin_queries"] + cfg["web_queries"]:
        print(q)
    print("# generated this week:")
    for q in generated_queries(cfg):
        print(q)
    print("# Grants.gov keywords:")
    for k in (cfg.get("grants_gov") or {}).get("keywords", []):
        print(k)


def cmd_discover(args) -> None:
    from .discover import Discovery
    from .llm import make_llm
    from .providers import make_providers

    s = load_settings()
    conn = db.connect(s.db_path)
    search, fetcher, linkedin = make_providers(s, linkedin=not args.no_linkedin)
    llm = make_llm(s)
    print(f"Running discovery: search={s.search_provider}, fetch={s.fetch_provider}, "
          f"linkedin={'on' if linkedin else 'off'}, model={llm.name}")
    from .grantsgov import GrantsGov

    grantsgov = None if args.no_grantsgov else GrantsGov()
    stats = Discovery(search, fetcher, llm, conn, linkedin=linkedin, grantsgov=grantsgov).run(
        max_queries=args.max_queries, max_candidates=args.max_candidates,
        recency=args.recency, watchlist=not args.no_watchlist,
    )
    if llm.calls:
        spent = llm.spend_usd
        cost = f", about ${spent:.3f}" if spent is not None else ""
        print(f"Model: {llm.calls} calls, {llm.input_tokens:,} tokens in, "
              f"{llm.output_tokens:,} out{cost}")
    used = getattr(fetcher, "used", {})
    if used:
        fallbacks = {u: f for u, f in used.items() if f not in ("DirectFetcher", "GrantsGov")}
        if fallbacks:
            print("Pages fetched via fallback:")
            for u, f in fallbacks.items():
                print(f"  {f}: {u}")
    print(json.dumps(stats.__dict__, indent=2))


def _rows(conn):
    for row in conn.execute("SELECT * FROM opportunities ORDER BY score DESC"):
        a = json.loads(row["assessment_json"])
        yield {
            "Opportunity": a.get("program_name") or a.get("lead_title", ""),
            "Stage": row["stage"],
            "Decision": row["decision"],
            "Score": row["score"],
            "Deadline": row["deadline"] or ("Rolling" if a.get("rolling") else ""),
            "Applicant": a.get("applicant", ""),
            "Funder": a.get("funder", ""),
            "Award size": a.get("award_text", ""),
            "Eligibility": a.get("eligibility", ""),
            "Questions for shaping call": " | ".join(a.get("questions_for_shaping_call", [])),
            "Official page": row["official_url"] if a.get("official_page_found", True)
                             else (row["official_url"] + " (could not fetch)" if row["official_url"]
                                   else "not found"),
            "Found via": row["lead_url"],
        }


def cmd_list(_args) -> None:
    conn = db.connect(load_settings().db_path)
    for r in _rows(conn):
        print(f"{r['Score']:>3}  {r['Decision']:<5}  {r['Deadline'] or '-':<10}  "
              f"{r['Opportunity']}  ({r['Funder']})")


def cmd_export(args) -> None:
    conn = db.connect(load_settings().db_path)
    out = open(args.out, "w", newline="", encoding="utf-8") if args.out else sys.stdout
    writer = csv.DictWriter(out, fieldnames=SHEET_COLUMNS)
    writer.writeheader()
    writer.writerows(_rows(conn))
    if args.out:
        out.close()
        print(f"Wrote {args.out}")


def main() -> None:
    p = argparse.ArgumentParser(prog="grants")
    sub = p.add_subparsers(dest="command", required=True)

    sub.add_parser("queries", help="print the search queries").set_defaults(func=cmd_queries)

    d = sub.add_parser("discover", help="search, filter, triage and qualify new leads")
    d.add_argument("--max-queries", type=int, default=None, help="run only the first N queries")
    d.add_argument("--max-candidates", type=int, default=15,
                   help="most keyword-matched leads to send to the model this run")
    d.add_argument("--recency", choices=["d", "w", "m", "y", ""], default=None,
                   help="override config: past day/week/month/year, or '' for any time")
    d.add_argument("--no-watchlist", action="store_true", help="skip the funder watchlist")
    d.add_argument("--no-grantsgov", action="store_true", help="skip the Grants.gov search")
    d.add_argument("--no-linkedin", action="store_true",
                   help="skip the LinkedIn post scraper (always off unless SEARCH or FETCH uses Bright Data)")
    d.set_defaults(func=cmd_discover)

    sub.add_parser("list", help="show qualified opportunities").set_defaults(func=cmd_list)

    e = sub.add_parser("export", help="CSV in the tracker Sheet's column order")
    e.add_argument("--out", help="file path (default: stdout)")
    e.set_defaults(func=cmd_export)

    args = p.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
