"""Rehearse a new checked/*.json file on a throwaway database before pushing it.

Run from the project folder:  python scripts/rehearse_check.py checked/<file>.json
Loads the two original reports and every earlier checked file in name order, then the new one, and prints what
would be published, held or withdrawn. Exits 1 if the file has any error. Touches nothing outside memory.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import create_app  # noqa: E402
from app.config import TestConfig  # noqa: E402
from app.extensions import db  # noqa: E402
from app.models import FundingOpportunity  # noqa: E402
from app.research import autopilot, importer  # noqa: E402
from app.seed import seed_all  # noqa: E402


def load(path):
    doc, errs = importer.parse_json_input(path.read_text(encoding="utf-8"))
    batch = importer.stage_document(doc, path.stem, "json", filename=path.name, pre_errors=errs)
    db.session.commit()
    result = autopilot.maybe_process(batch)
    db.session.commit()
    return batch, result


def live():
    return {o.name for o in FundingOpportunity.query.filter_by(publication_status="published")}


def main():
    target = Path(sys.argv[1]).resolve()
    with create_app(TestConfig).app_context():
        db.create_all()
        seed_all()
        earlier = sorted((ROOT / "seed_data").glob("*.json"))
        earlier += [p for p in sorted((ROOT / "checked").glob("*.json")) if p.resolve() != target]
        for p in earlier:
            load(p)
        before = live()
        batch, result = load(target)
        problems = [f"{e['field']}: {e['message']}" for e in batch.errors or []]
        problems += [f"{r.title} - {e['field']}: {e['message']}" for r in batch.records
                     for e in r.validation_errors or []]
        if result is None:
            problems.append('not treated as an AI check: "agent" must be "verification"')
        for line in problems:
            print("ERROR", line)
        after = live()
        print("Newly live:", sorted(after - before) or "none")
        print("Rechecked and still live:", sorted({o.name for o in result[0]} & before) if result else "none")
        print("Taken down:", sorted(before - after) or "none")
        print("Held:", result[1] if result else "none")
        return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
