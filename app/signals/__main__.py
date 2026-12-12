"""Assess the news items of bonus track B and print the result (uses the language model).

Run: python -m app.signals [--json] [--drafts]
"""

import argparse

from app import config, dataset, llm
from app.signals import assess, inquiries, sources


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--drafts", action="store_true", help="Also print the inquiry drafts (never sent).")
    args = parser.parse_args()
    settings = config.load()
    data = dataset.load(str(settings.db_path))
    assessor = assess.Assessor(llm.Llm(settings), data, sources.load_retailers(settings.db_path))
    for found in assessor.assess_all(sources.load_news()):
        if args.json:
            print(found.model_dump_json(indent=2))
            continue
        changed = "" if found.relevance == found.model_relevance else f" (model said {found.model_relevance})"
        print(f"[{found.relevance}{changed}] {found.title}")
        print(f"  {found.reason}")
        if found.products or found.suppliers:
            print(f"  products: {', '.join(m.name for m in found.products) or '-'}; suppliers hit: {', '.join(m.name for m in found.suppliers) or '-'}; may help: {', '.join(m.name for m in found.alternatives) or '-'}")
            print(f"  effects: {', '.join(found.effects)}; from {found.from_date} to {found.to_date}")
        print(f"  quote{'' if found.quote_found else ' (NOT FOUND)'}: {found.quote}")
        for note in found.notes:
            print(f"  note: {note}")
        if args.drafts:
            for draft in inquiries.drafts(found, data):
                print(f"  draft to {draft.supplier} ({draft.role}): {draft.subject}")
        print()


if __name__ == "__main__":
    main()
