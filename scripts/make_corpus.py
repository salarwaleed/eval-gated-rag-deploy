"""Writes the synthetic corpus (data/invoices.json) and the golden set (eval/golden.jsonl).

    uv run python scripts/make_corpus.py --seed 7

Deterministic: the same seed gives byte-identical files on every OS (random.Random
with an int seed, sorted JSON keys, LF line endings, no clock). The golden truth
comes from the generator itself, so no label is guessed. Companies are placeholders.

Golden set: four gated categories of 20 queries (exact_id, item_keyword, word_form,
field_lookup) plus 10 hand-written paraphrase queries that are reported, not gated.
"""

import argparse
import json
import random
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# The three invoices of invoice-hybrid-rag-mcp's sample_data, word for word except
# the customer, renamed to an obviously invented name.
ORIGINALS = [
    {
        "invoice_number": "INV-59027",
        "date": "2026-06-18",
        "bill_to": "Fictional Contracting Co",
        "line_items": [("Copper wiring (50m)", 30, 12.0), ("Junction boxes", 15, 6.0)],
    },
    {
        "invoice_number": "INV-70481",
        "date": "2026-06-25",
        "bill_to": "Fictional Contracting Co",
        "line_items": [("Safety helmets", 25, 18.0), ("First aid kits", 5, 22.0)],
    },
    {
        "invoice_number": "INV-48213",
        "date": "2026-06-02",
        "bill_to": "Fictional Contracting Co",
        "line_items": [("Steel brackets (10cm)", 120, 2.5), ("Delivery fee", 1, 40.0)],
    },
]

COMPANIES = [
    "Fictional Contracting Co",
    "Example Builders Ltd",
    "Placeholder Facilities Co",
    "Sample Site Services Inc",
    "Demo Renovations LLC",
    "Test Street Developments Ltd",
]

METALS = ["Copper", "Steel", "Galvanised steel", "Brass", "Aluminium", "Stainless steel"]
METAL_PARTS = [
    "hinges",
    "anchors",
    "washers",
    "clamps",
    "rivets",
    "pipe fittings",
    "bolts",
    "screws",
    "nails",
    "brackets",
    "chains",
    "mesh panels",
    "springs",
    "hooks",
    "plates",
]
PLASTICS = ["PVC", "Nylon", "Rubber", "Polyethylene"]
PLASTIC_PARTS = [
    "conduit",
    "hoses",
    "sheeting",
    "gaskets",
    "cable ties",
    "tubing",
    "seals",
    "end caps",
    "valves",
    "connectors",
]
WOODS = ["Oak", "Pine", "Birch plywood", "Cedar"]
WOOD_PARTS = ["battens", "boards", "posts", "beams", "skirting"]
SAFETY = [
    "Safety goggles",
    "Hi-vis vests",
    "Ear defenders",
    "Work gloves",
    "Steel-toe boots",
    "Dust masks",
    "Fall arrest harnesses",
    "Knee pads",
    "Welding visors",
    "Hard hat liners",
]
ELECTRICAL = [
    "Circuit breakers",
    "Wall sockets",
    "Light switches",
    "LED floodlights",
    "Extension reels",
    "Cable trays",
    "Fuse boxes",
    "Copper wiring (25m)",
    "Earth rods",
    "Weatherproof enclosures",
]
TOOLS = [
    "Cordless drills",
    "Angle grinders",
    "Spirit levels",
    "Tape measures",
    "Wheelbarrows",
    "Sledgehammers",
    "Utility knives",
    "Socket sets",
    "Pipe wrenches",
    "Laser levels",
]
MATERIALS = [
    "Cement bags",
    "Sand (1 tonne)",
    "Gravel (1 tonne)",
    "Plasterboard sheets",
    "Timber planks",
    "Roof tiles",
    "Insulation rolls",
    "Paint (20L)",
    "Floor tiles",
    "Mortar mix",
]
SERVICES = [
    "Equipment hire",
    "Site survey",
    "Waste removal",
    "Scaffolding hire",
    "Skip hire",
    "Labour (day rate)",
    "Crane hire",
    "Asbestos survey",
]

# Hand-written paraphrase queries: no word of the query is in the target items'
# descriptions, so only a model that knows meaning could find them. Reported, not gated.
PARAPHRASES = [
    ("what did we buy to protect worker safety on site", ["Safety helmets", "First aid kits", "Safety goggles"]),
    ("protection for the crew's hearing", ["Ear defenders"]),
    ("gear so staff are seen near traffic", ["Hi-vis vests"]),
    ("what did we pay to get rid of rubbish", ["Waste removal", "Skip hire"]),
    ("battery powered tools for making holes", ["Cordless drills"]),
    ("checking that a shelf is perfectly flat", ["Spirit levels", "Laser levels"]),
    ("lighting for working outside at night", ["LED floodlights"]),
    ("protecting the electrics from tripping and overload", ["Circuit breakers", "Fuse boxes"]),
    ("keeping the building warm", ["Insulation rolls"]),
    ("covering the top of the house", ["Roof tiles"]),
]

ITEMS_PER_INVOICE = (2, 4)
N_INVOICES = 60
PER_CATEGORY = 20


def catalogue() -> list[str]:
    items = [f"{m} {p}" for m in METALS for p in METAL_PARTS]
    items += [f"{m} {p}" for m in PLASTICS for p in PLASTIC_PARTS]
    items += [f"{m} {p}" for m in WOODS for p in WOOD_PARTS]
    items += SAFETY + ELECTRICAL + TOOLS + MATERIALS + SERVICES
    used = {d for inv in ORIGINALS for d, _, _ in inv["line_items"]}
    return [i for i in items if i not in used]


def _invoice(inv_id: str, number: str, date: str, bill_to: str, lines: list[tuple[str, int, float]]) -> dict:
    items = [{"description": d, "quantity": q, "unit_price": p, "total": round(q * p, 2)} for d, q, p in lines]
    subtotal = round(sum(i["total"] for i in items), 2)
    tax = round(subtotal * 0.1, 2)
    return {
        "id": inv_id,
        "invoice_number": number,
        "date": date,
        "bill_to": bill_to,
        "line_items": items,
        "subtotal": subtotal,
        "tax": tax,
        "total_due": round(subtotal + tax, 2),
    }


def make_invoices(rng: random.Random) -> list[dict]:
    invoices = [
        _invoice(o["invoice_number"], o["invoice_number"], o["date"], o["bill_to"], o["line_items"]) for o in ORIGINALS
    ]
    numbers = {o["invoice_number"] for o in ORIGINALS}
    dates = {o["date"] for o in ORIGINALS}
    pool = catalogue()
    reserved = sorted({d for _, targets in PARAPHRASES for d in targets} & set(pool))
    rest = [i for i in pool if i not in reserved]
    rng.shuffle(rest)
    # Paraphrase targets first, so each one is guaranteed a place in the corpus.
    queue = reserved + rest
    while len(invoices) < N_INVOICES:
        number = f"INV-{rng.randint(10000, 99999)}"
        date = f"2026-{rng.randint(1, 11):02d}-{rng.randint(1, 28):02d}"
        if number in numbers or date in dates:
            continue
        numbers.add(number)
        dates.add(date)
        count = rng.randint(*ITEMS_PER_INVOICE)
        lines = []
        if len(queue) < count:
            raise RuntimeError("item catalogue exhausted; add items or lower ITEMS_PER_INVOICE")
        for _ in range(count):
            desc = queue.pop(0)
            lines.append(
                (
                    desc,
                    rng.randint(1, 200),
                    rng.choice([1.25, 2.5, 4.0, 6.0, 9.5, 12.0, 18.0, 22.0, 35.0, 48.0, 75.0, 120.0]),
                )
            )
        invoices.append(_invoice(number, number, date, rng.choice(COMPANIES), lines))
    return invoices


def _query_text(description: str) -> str:
    """Lower case, without a parenthesised size such as '(50m)'."""
    return re.sub(r"\s*\([^)]*\)", "", description).lower()


def _plural_variant(text: str) -> str:
    head, _, last = text.rpartition(" ")
    last = last[:-1] if last.endswith("s") else last + "s"
    return f"{head} {last}".strip()


def _hyphen_variant(text: str) -> str:
    if "-" in text:
        return text.replace("-", " ")
    return text.replace(" ", "-", 1)


def _typo_variant(text: str, rng: random.Random) -> str:
    """Drops one interior letter of the longest word."""
    words = text.split(" ")
    idx = max(range(len(words)), key=lambda i: len(words[i]))
    word = words[idx]
    cut = rng.randint(1, len(word) - 2)
    words[idx] = word[:cut] + word[cut + 1 :]
    return " ".join(words)


def make_golden(invoices: list[dict], rng: random.Random) -> list[dict]:
    golden: list[dict] = []

    def add(category: str, query: str, relevant: list[str], **extra) -> None:
        n = sum(1 for g in golden if g["category"] == category) + 1
        golden.append(
            {
                "qid": f"{category}-{n:02d}",
                "category": category,
                "query": query,
                "relevant_ids": sorted(relevant),
                "gated": category != "paraphrase",
                **extra,
            }
        )

    for i, inv in enumerate(rng.sample(invoices, PER_CATEGORY)):
        template = ["invoice {n}", "what is on invoice {n}?", "show me {n}", "details for {n}"][i % 4]
        relevant = [f"{inv['id']}_header"] + [f"{inv['id']}_item{j}" for j in range(len(inv["line_items"]))]
        add("exact_id", template.format(n=inv["invoice_number"]), relevant)

    items = [(inv, j, item) for inv in invoices for j, item in enumerate(inv["line_items"])]
    by_desc: dict[str, list[str]] = {}
    for inv, j, item in items:
        by_desc.setdefault(item["description"], []).append(f"{inv['id']}_item{j}")
    # Keyword and word-form queries use items whose description occurs once and
    # whose query text is at least two words, so the truth is a single chunk.
    candidates = [
        (inv, j, item)
        for inv, j, item in items
        if len(by_desc[item["description"]]) == 1 and " " in _query_text(item["description"])
    ]
    picked = rng.sample(candidates, 2 * PER_CATEGORY)

    for i, (inv, j, item) in enumerate(picked[:PER_CATEGORY]):
        template = ["how much did the {d} cost", "{d}", "which invoice has {d}?", "price of {d}"][i % 4]
        add("item_keyword", template.format(d=_query_text(item["description"])), [f"{inv['id']}_item{j}"])

    for i, (inv, j, item) in enumerate(picked[PER_CATEGORY:]):
        text = _query_text(item["description"])
        variant = ["plural", "hyphen", "typo"][i % 3]
        if variant == "plural":
            query = _plural_variant(text)
        elif variant == "hyphen":
            query = _hyphen_variant(text)
        else:
            query = _typo_variant(text, rng)
        add("word_form", f"how much did the {query} cost", [f"{inv['id']}_item{j}"], variant=variant)

    for i, inv in enumerate(rng.sample(invoices, PER_CATEGORY)):
        if i % 2 == 0:
            add(
                "field_lookup",
                f"what was the total due on {inv['invoice_number']}?",
                [f"{inv['id']}_header"],
                field="total_due",
            )
        else:
            add("field_lookup", f"which invoice was dated {inv['date']}?", [f"{inv['id']}_header"], field="date")

    for query, targets in PARAPHRASES:
        relevant = [cid for d in targets for cid in by_desc.get(d, [])]
        if not relevant:
            raise RuntimeError(f"paraphrase target missing from corpus: {targets}")
        add("paraphrase", query, relevant)
    return golden


def write(out_dir: Path, seed: int) -> tuple[Path, Path]:
    rng = random.Random(seed)
    invoices = make_invoices(rng)
    golden = make_golden(invoices, rng)
    corpus_path = out_dir / "data" / "invoices.json"
    golden_path = out_dir / "eval" / "golden.jsonl"
    corpus_path.parent.mkdir(parents=True, exist_ok=True)
    golden_path.parent.mkdir(parents=True, exist_ok=True)
    corpus = {"generator": "scripts/make_corpus.py", "seed": seed, "invoices": invoices}
    with corpus_path.open("w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(corpus, indent=2, sort_keys=True) + "\n")
    with golden_path.open("w", encoding="utf-8", newline="\n") as f:
        for row in golden:
            f.write(json.dumps(row, sort_keys=True) + "\n")
    return corpus_path, golden_path


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--out-dir", type=Path, default=ROOT)
    args = parser.parse_args(argv)
    for path in write(args.out_dir, args.seed):
        print(f"wrote {path}")


if __name__ == "__main__":
    main()
