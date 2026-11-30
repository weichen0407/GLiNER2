import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from hashlib import sha256
import json
from pathlib import Path
from random import Random
import re

from orchestration_pilot_language import actions, combine, context, negative_action, scope
from orchestration_pilot_profiles import DOMAINS, SETTINGS


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "orchestration_pilot_v1"
SEED = 35125
TOOLS = tuple(row["id"] for row in json.loads((ROOT / "orchestration_tools.json").read_text()))
STYLES = ("structured", "narrative", "conversational", "messy")
LENGTHS = ("short", "medium", "long")
LEVELS = ("easy", "medium", "hard")
NEGATIVE_TYPES = ("language", "coordination", "formatting")
FAMILIES = {
    "evidence": (6, ("research", "project_lookup", "literature_search", "patent_search", "standards_lookup", "material_search")),
    "intelligence": (4, ("company_intel", "technology_landscape", "prior_art_check", "patent_search")),
    "engineering": (6, ("analyze", "concept_generate", "feasibility_assess", "cost_optimize", "material_search")),
    "delivery": (5, ("review", "report")),
    "history": (4, ("project_lookup", "analyze", "review", "report")),
}
EVIDENCE = FAMILIES["evidence"][1]
DECISIONS = ("analyze", "prior_art_check", "concept_generate", "feasibility_assess", "cost_optimize")
CONTRASTS = (
    ("literature_search", "patent_search"), ("research", "standards_lookup"),
    ("company_intel", "technology_landscape"), ("patent_search", "prior_art_check"),
    ("analyze", "cost_optimize"), ("concept_generate", "feasibility_assess"),
    ("project_lookup", "research"), ("material_search", "literature_search"),
    ("review", "report"), ("analyze", "review"),
)
TRAIN_STYLE = (
    ((150, 38), (250, 62), (100, 25)),
    ((150, 37), (250, 63), (100, 25)),
    ((150, 38), (250, 62), (100, 25)),
    ((150, 37), (250, 63), (100, 25)),
)
VALIDATION_STYLE = (
    ((37, 9), (63, 16), (25, 6)),
    ((37, 9), (63, 16), (25, 6)),
    ((38, 10), (62, 15), (25, 7)),
    ((38, 10), (62, 15), (25, 6)),
)


@dataclass
class Row:
    branch: str
    turn: int
    pair: str = ""
    plan: tuple = ()
    negative: str = ""
    level: str = ""
    style: str = ""
    length: str = ""
    query: str = ""


@dataclass
class Scenario:
    domain: str
    family: str
    ident: str
    facts: dict
    size: int
    kind: str = ""
    rows: list = field(default_factory=list)


def allocate_scenarios():
    rng = Random(SEED)
    partitions = {"train": [], "validation": []}
    prefixes = "Alder Aster Birch Cedar Coral Cove Delta Elm Fern Flint Grove Harbor Hazel Iris Jade Juniper Lake Larch Maple Moss Pearl Pine Reed Slate Thorn".split()
    suffixes = "Arch Bank Bay Bend Bluff Bridge Brook Court Creek Cross Dale Drift Edge Field Ford Gate Hill Hollow Knoll Path Point Ridge Rise Run Vale View".split()
    names = [f"{prefix}-{suffix}" for prefix in prefixes for suffix in suffixes]
    rng.shuffle(names)
    for domain, profiles in DOMAINS.items():
        available = [(profile, setting) for profile in profiles for setting in SETTINGS]
        rng.shuffle(available)
        domain_index = 0
        for family, (validation_count, _) in FAMILIES.items():
            cell = []
            for _ in range(validation_count * 5):
                profile, setting = available[domain_index]
                item, issue, limit, option, alternative = profile
                place, detail = setting
                domain_index += 1
                ident = f"pilot-{domain}-{domain_index:03d}"
                name = names.pop()
                facts = dict(name=name, company=f"{name} Labs", item=item, issue=issue, limit=limit,
                             option=option, alternative=alternative, setting=place, setting_detail=detail)
                facts["article_item"] = f"{'an' if item[0] in 'aeiou' else 'a'} {item}"
                cell.append((ident, facts))
            rng.shuffle(cell)
            for split, scale in (("train", 4), ("validation", 1)):
                outer_count = 2 if family == "evidence" else 1
                sizes = [3] * (outer_count * scale) + [4] * ((validation_count - 2 * outer_count) * scale)
                sizes += [5] * (outer_count * scale)
                rng.shuffle(sizes)
                for size in sizes:
                    ident, facts = cell.pop()
                    partitions[split].append(Scenario(domain, family, ident, facts, size))
            assert not cell
        assert domain_index == 125
    return partitions


def forms(scenarios, scale, rng):
    for domain in DOMAINS:
        for family, (history, requirement) in zip(FAMILIES, ((1, 1), (1, 0), (1, 1), (0, 1), (1, 1)), strict=True):
            candidates = [case for case in scenarios if case.domain == domain and case.family == family and case.size >= 4]
            rng.shuffle(candidates)
            kinds = ["history"] * (history * scale) + ["requirement"] * (requirement * scale)
            for case, kind in zip(candidates[:len(kinds)], kinds, strict=True):
                case.kind = kind
    pairs = Counter(case.kind for case in scenarios if case.kind)
    assert pairs == {"history": 20 * scale, "requirement": 20 * scale}, pairs
    for case in scenarios:
        if case.kind:
            level = "hard" if case.kind == "history" else "medium"
            case.rows = [Row("a", 1), Row("a", 2, case.kind, level=level), Row("b", 1), Row("b", 2, case.kind, level=level)]
            if case.size == 5:
                case.rows.append(Row(rng.choice(("a", "b")), 3))
        else:
            case.rows = [Row("a", turn) for turn in range(1, case.size + 1)]
        case.rows.sort(key=lambda row: (row.branch, row.turn))


def pair_rows(case):
    return [row for row in case.rows if row.pair]


def opening_rows(case):
    return [row for row in case.rows if row.turn == 1]


def set_negative_rows(scenarios, scale, rng):
    plain = [case for case in scenarios if not case.kind]
    rng.shuffle(plain)
    first = {case.ident for case in plain[:41 * scale]}
    first_rows = [case.rows[0] for case in plain if case.ident in first]
    later = [(case, row) for case in scenarios if case.ident not in first for row in case.rows
             if row.turn > 1 and not row.pair]
    also_later = [(case, row) for case in plain if case.ident in first for row in case.rows if row.turn >= 3]
    later.extend(also_later)
    rng.shuffle(later)
    chosen = []
    for case in plain:
        if case.family == "history" and case.ident not in first:
            chosen.append(next(row for owner, row in later if owner is case))
    chosen_ids = {id(row) for row in chosen}
    chosen.extend([row for _, row in later if id(row) not in chosen_ids][:84 * scale - len(chosen)])
    categories = [kind for kind, count in zip(NEGATIVE_TYPES, (50, 44, 31), strict=True) for _ in range(count * scale)]
    rng.shuffle(categories)
    for row, category in zip(first_rows + chosen, categories, strict=True):
        row.negative = category


def recipes():
    for source in (*EVIDENCE, "company_intel", "technology_landscape"):
        for action in (*DECISIONS, "review"):
            yield (source, action)
            yield (source, action, "report")
        for other_source in EVIDENCE:
            if other_source != source:
                for action in (*DECISIONS, "review"):
                    yield (source, other_source, action)
                    yield (source, other_source, action, "report")
                    if action != "review":
                        yield (source, other_source, action, "review", "report")
    for action in DECISIONS:
        yield (action, "report")
        yield (action, "review", "report")
        yield ("project_lookup", action, "review", "report")
    yield ("review", "report")
    yield ("concept_generate", "feasibility_assess")
    yield ("concept_generate", "feasibility_assess", "report")
    yield ("project_lookup", "concept_generate", "feasibility_assess", "report")


ROUTES = {length: tuple(route for route in dict.fromkeys(recipes()) if len(route) == length)
          for length in range(2, 6)}


def assign_routes(scenarios, scale, rng):
    singles = defaultdict(set)
    remaining = Counter({1: 113 * scale, 2: 131 * scale, 3: 94 * scale, 4: 26 * scale, 5: 11 * scale})

    def assign(case, row, route):
        row.plan = route
        remaining[len(route)] -= 1
        if len(route) == 1:
            singles[route[0]].add(case.ident)

    def choose_single(case, exclude=()):
        candidates = [tool for tool in TOOLS if tool not in exclude]
        preferred = FAMILIES[case.family][1]
        return min(candidates, key=lambda tool: (case.ident in singles[tool],
                    len(singles[tool]) - (1.5 * scale if tool in preferred else 0), rng.random()))

    ordered = scenarios.copy()
    rng.shuffle(ordered)
    for case in ordered:
        if not case.kind:
            continue
        first, other_first = opening_rows(case)
        left, right = pair_rows(case)
        if case.kind == "history":
            anchor = choose_single(case, ("project_lookup",))
            assign(case, first, ("project_lookup", anchor))
            assign(case, other_first, (anchor,))
            common = choose_single(case, ("project_lookup", anchor))
            assign(case, left, (common,))
            assign(case, right, ("project_lookup", common))
        else:
            choices = [pair for pair in CONTRASTS if set(pair).intersection(FAMILIES[case.family][1])]
            route_change = list(rng.choice(choices))
            rng.shuffle(route_change)
            shared = rng.choice([tool for tool in ("project_lookup", "research", "standards_lookup", "literature_search")
                                 if tool not in route_change])
            anchor = choose_single(case, (*route_change, shared))
            for row in (first, other_first):
                assign(case, row, (anchor,))
            assign(case, left, (shared, route_change[0]))
            assign(case, right, (shared, route_change[1]))
    assert min(remaining.values()) >= 0
    free = [(case, row) for case in ordered for row in case.rows if not (row.negative or row.plan)]
    rng.shuffle(free)
    lengths = [length for length, count in remaining.items() for _ in range(count)]
    rng.shuffle(lengths)
    allocation = list(zip(free, lengths, strict=True))
    for (case, row), length in sorted(allocation, key=lambda item: item[1] != 1):
        if length == 1:
            assign(case, row, (choose_single(case),))
            continue
        previous = {other.plan for other in case.rows if other.plan}
        preferred = set(FAMILIES[case.family][1])
        focused = [route for route in ROUTES[length] if route not in previous and preferred.intersection(route)]
        route = rng.choice(focused if focused and rng.random() < 0.78 else ROUTES[length])
        assign(case, row, route)
    for case in ordered:
        preferred = set(FAMILIES[case.family][1])
        if any(preferred.intersection(row.plan) for row in case.rows):
            continue
        candidates = [row for row in case.rows if len(row.plan) > 1 and not case.kind]
        if not candidates:
            raise ValueError(f"Missing the requested task family for {case.ident}")
        row = rng.choice(candidates)
        row.plan = rng.choice([route for route in ROUTES[len(row.plan)] if preferred.intersection(route)])
    assert not any(remaining.values())
    assert all(len(singles[tool]) >= 5 * scale for tool in TOOLS), {tool: len(singles[tool]) for tool in TOOLS}


def assign_levels(scenarios, scale, rng):
    rows = [row for case in scenarios for row in case.rows]
    negative_quota = (150, 225, 125) if scale == 4 else (38, 56, 31)
    positive_quota = tuple(total * scale - neg for total, neg in zip((150, 225, 125), negative_quota, strict=True))
    for is_rd, quotas in ((False, negative_quota), (True, positive_quota)):
        pool = [row for row in rows if bool(row.plan) == is_rd]
        for level, total in zip(LEVELS, quotas, strict=True):
            count = total - sum(row.level == level for row in pool)
            available = [row for row in pool if not row.level]
            rng.shuffle(available)
            if is_rd and level == "easy":
                available.sort(key=lambda row: len(row.plan))
            for row in available[:count]:
                row.level = level
    assert all(row.level for row in rows)


def assign_style(scenarios, scale, rng):
    style_counts = TRAIN_STYLE if scale == 4 else VALIDATION_STYLE
    budgets = {(style, length, is_rd): (total - negative if is_rd else negative)
               for style, distribution in zip(STYLES, style_counts, strict=True)
               for length, (total, negative) in zip(LENGTHS, distribution, strict=True) for is_rd in (False, True)}
    for kind in ("history", "requirement"):
        pairs = [pair_rows(case) for case in scenarios if case.kind == kind]
        rng.shuffle(pairs)
        distribution = [(style, length) for index, style in enumerate(STYLES)
                        for length, count in zip(LENGTHS, ((1, 3, 1) if index % 2 == 0 else (2, 2, 1)), strict=True)
                        for _ in range(count * scale)]
        rng.shuffle(distribution)
        for pair, (style, length) in zip(pairs, distribution, strict=True):
            for row in pair:
                row.style, row.length = style, length
                budgets[(style, length, True)] -= 1
    for is_rd in (False, True):
        free = [row for case in scenarios for row in case.rows if not row.style and bool(row.plan) == is_rd]
        slots = [(style, length) for (style, length, outcome), count in budgets.items() if is_rd == outcome
                 for _ in range(count)]
        rng.shuffle(slots)
        rng.shuffle(free)
        for row, (style, length) in zip(free, slots, strict=True):
            row.style, row.length = style, length


def word_bucket(query):
    words = len(query.split())
    if 1 <= words <= 20:
        return "short"
    if words <= 70:
        return "medium"
    if words <= 150:
        return "long"
    return "overflow"


def render_case(case, rng):
    used = set()
    facts = case.facts
    optional = ("Pull internal notes only if nobody did this session", "Get build notes only if the lookup hasn't run yet",
                "Fetch internal notes if we haven't done that this session")

    def format_query(row, clauses, opening=None):
        prompt = opening if opening is not None else context(facts, row.style, row.length, rng, row.negative, row.turn > 1)
        request = combine(clauses, row.style)
        if row.length == "short" and len(f"{prompt} {request}".split()) > 20:
            prefix = {"structured": "Tasks:", "narrative": "", "conversational": "Hey:", "messy": "Actually:"}[row.style]
            prompt = f"{facts['name']} {facts['item']}: {prefix}".rstrip()
            request = "; ".join(clause[0].lower() + clause[1:] for clause in clauses).rstrip(".") + "."
            if len(f"{prompt} {request}".split()) > 20:
                prompt = f"{facts['name']}: {prefix}".rstrip()
        return f"{prompt} {request}"

    if case.kind:
        left, right = pair_rows(case)
        brief = left.length == "short"
        for _ in range(120):
            shared_opening = context(facts, left.style, left.length, rng, followup=True)
            if case.kind == "history":
                tasks = [rng.choice(optional), *actions(left.plan, facts, brief, rng)]
                candidates = [format_query(left, tasks, shared_opening)] * 2
            else:
                common = actions(left.plan[:1], facts, brief, rng)
                candidates = [format_query(row, [*common, *actions(row.plan[1:], facts, brief, rng)], shared_opening)
                              for row in (left, right)]
            if all(word_bucket(query) == left.length for query in candidates):
                left.query, right.query = candidates
                used.update(candidates)
                break
        else:
            raise ValueError(f"Could not render contrast: {case.ident} ({left.style}, {left.length})")
    for row in case.rows:
        if row.query:
            continue
        brief = row.length == "short"
        earlier = {tool for previous in case.rows if previous.branch == row.branch and previous.turn < row.turn
                   for tool in previous.plan}
        for _ in range(150):
            compact = brief or (row.length == "medium" and len(row.plan) >= 4) or (len(row.plan) >= 4 and rng.random() < 0.65)
            tasks = (actions(row.plan, facts, compact, rng, tight=brief and len(row.plan) >= 3, earlier=earlier)
                     if row.plan else [negative_action(row.negative, facts, brief, rng)])
            guard = scope(row.plan, row.level, brief, facts)
            if guard:
                tasks.append(guard)
            query = format_query(row, tasks)
            if word_bucket(query) == row.length and query not in used:
                row.query = query
                used.add(query)
                break
        else:
            raise ValueError(f"Could not render {case.ident}:{row.turn} ({row.style}, {row.length}, {row.level}, {row.plan}); {query}")


def build_split(scenarios, scale, rng):
    forms(scenarios, scale, rng)
    set_negative_rows(scenarios, scale, rng)
    assign_routes(scenarios, scale, rng)
    assign_levels(scenarios, scale, rng)
    assign_style(scenarios, scale, rng)
    for case in scenarios:
        render_case(case, rng)
    return serialize(scenarios)


def serialize(scenarios):
    records = []
    for case in scenarios:
        histories = defaultdict(list)
        for row in case.rows:
            session = f"{case.ident}-{row.branch}"
            history = histories[session]
            records.append({"id": f"{session}:{row.turn}", "scenario_id": case.ident, "session_id": session,
                            "turn": row.turn, "input": {"query": row.query, "history": history.copy()},
                            "target": {"is_rd": bool(row.plan), "plan": list(row.plan)}})
            history.extend(row.plan)
    return records


def audit(scenarios, records, scale):
    assert len(records) == len({record["id"] for record in records}) == 500 * scale
    assert len(scenarios) == len({case.ident for case in scenarios}) == 125 * scale
    assert Counter(case.size for case in scenarios) == {3: 30 * scale, 4: 65 * scale, 5: 30 * scale}
    domain_family = Counter((case.domain, case.family) for case in scenarios)
    assert domain_family == {(domain, family): count * scale for domain in DOMAINS for family, (count, _) in FAMILIES.items()}
    assert all(sum(case.size for case in scenarios if case.domain == domain and case.family == family) == count * 4
               for (domain, family), count in domain_family.items())
    metadata = {f"{case.ident}-{row.branch}:{row.turn}": row for case in scenarios for row in case.rows}
    histories = defaultdict(list)
    positions = Counter()
    singleton_scenarios = defaultdict(set)
    tool_style = Counter()
    style_length_gate = Counter()
    difficulty_gate = Counter()
    negative_types = Counter()
    route_lengths = Counter()
    history_buckets = Counter()
    length_difficulty = Counter()
    style_difficulty = Counter()
    negatives_with_history = 0
    for record in records:
        row = metadata[record["id"]]
        session = record["session_id"]
        assert set(record) == {"id", "scenario_id", "session_id", "turn", "input", "target"}
        positions[session] += 1
        assert record["turn"] == positions[session] and record["id"] == f"{session}:{record['turn']}"
        assert record["input"]["history"] == histories[session]
        plan = record["target"]["plan"]
        is_rd = record["target"]["is_rd"]
        assert is_rd is bool(plan) and len(plan) == len(set(plan)) and set(plan) <= set(TOOLS)
        assert word_bucket(record["input"]["query"]) == row.length
        assert all(char.isascii() or char in "—…’°" for char in record["input"]["query"])
        length = len(histories[session])
        history_bucket = "0" if length == 0 else "1-2" if length <= 2 else "3-5" if length <= 5 else "6+"
        history_buckets[f"{history_bucket}/{str(is_rd).lower()}"] += 1
        if not is_rd:
            negative_types[row.negative] += 1
            negatives_with_history += length > 0
        else:
            route_lengths[str(len(plan)) if len(plan) < 4 else "4-5"] += 1
            for tool in plan:
                tool_style[f"{tool}/{row.style}"] += 1
            if len(plan) == 1:
                singleton_scenarios[plan[0]].add(record["scenario_id"])
        style_length_gate[f"{row.style}/{row.length}/{str(is_rd).lower()}"] += 1
        difficulty_gate[f"{row.level}/{str(is_rd).lower()}"] += 1
        length_difficulty[f"{row.length}/{row.level}"] += 1
        style_difficulty[f"{row.style}/{row.level}"] += 1
        histories[session].extend(plan)
    assert negatives_with_history == 84 * scale
    assert sum(negative_types.values()) == 125 * scale
    assert negative_types == dict(zip(NEGATIVE_TYPES, (50 * scale, 44 * scale, 31 * scale), strict=True))
    assert route_lengths == dict(zip(("1", "2", "3", "4-5"), (113 * scale, 131 * scale, 94 * scale, 37 * scale), strict=True))
    assert all(len(singleton_scenarios[tool]) >= 5 * scale for tool in TOOLS)
    assert all(tool_style[f"{tool}/{style}"] for tool in TOOLS for style in STYLES)
    assert all(length_difficulty[f"{length}/{level}"] for length in LENGTHS for level in LEVELS)
    style_counts = TRAIN_STYLE if scale == 4 else VALIDATION_STYLE
    for style, buckets in zip(STYLES, style_counts, strict=True):
        for length, (total, negative) in zip(LENGTHS, buckets, strict=True):
            assert style_length_gate[f"{style}/{length}/false"] == negative
            assert style_length_gate[f"{style}/{length}/true"] == total - negative
    negative_quota = (150, 225, 125) if scale == 4 else (38, 56, 31)
    for level, total, negative in zip(LEVELS, (150, 225, 125), negative_quota, strict=True):
        assert difficulty_gate[f"{level}/false"] == negative
        assert difficulty_gate[f"{level}/true"] == scale * total - negative
    ids = {record["id"]: record for record in records}
    pairs = Counter()
    for case in scenarios:
        if not case.kind:
            continue
        left, right = [ids[f"{case.ident}-{branch}:2"] for branch in "ab"]
        assert left["target"]["plan"] != right["target"]["plan"]
        if case.kind == "history":
            assert left["input"]["query"] == right["input"]["query"]
            assert left["input"]["history"] == ["project_lookup", *right["input"]["history"]]
            assert right["target"]["plan"] == ["project_lookup", *left["target"]["plan"]]
        else:
            assert left["input"]["query"] != right["input"]["query"]
            assert left["input"]["history"] == right["input"]["history"]
            assert left["target"]["plan"][:1] == right["target"]["plan"][:1]
        pairs[case.kind] += 1
    assert pairs == {"history": 20 * scale, "requirement": 20 * scale}
    assert len({record["input"]["query"] for record in records}) == len(records) - pairs["history"]
    return {
        "records": len(records), "scenarios": len(scenarios), "sessions": len(histories),
        "history_mode": "full", "max_observed_history_calls": max(len(record["input"]["history"]) for record in records),
        "max_query_words": max(len(record["input"]["query"].split()) for record in records),
        "negatives_with_history": negatives_with_history, "contrast_pairs": pairs,
        "domain_family_scenarios": {f"{domain}/{family}": count for (domain, family), count in domain_family.items()},
        "scenario_sizes": Counter(case.size for case in scenarios),
        "style_length_gate": style_length_gate, "difficulty_gate": difficulty_gate,
        "route_lengths": route_lengths, "negative_types": negative_types,
        "standalone_tool_scenarios": {tool: len(singleton_scenarios[tool]) for tool in TOOLS},
        "diagnostics": {"history_gate": history_buckets, "tool_style": tool_style,
                        "length_difficulty": length_difficulty, "style_difficulty": style_difficulty},
    }


def signature(case):
    return tuple(case.facts[key] for key in ("item", "issue", "option", "alternative", "setting", "limit"))


def normalized_query(row, names=None):
    query = row["input"]["query"]
    if names is not None:
        query = query.replace(names[row["scenario_id"]], "PROJECT")
    return re.sub(r"[^a-z0-9]+", " ", query.lower()).strip()


def main():
    parser = argparse.ArgumentParser(description="Build or verify the English orchestration pilot without training.")
    parser.add_argument("--check", action="store_true", help="Verify the existing files against a reproducible build.")
    args = parser.parse_args()
    partitions = allocate_scenarios()
    results = {}
    for split, scale in (("train", 4), ("validation", 1)):
        cases = partitions[split]
        records = build_split(cases, scale, Random(SEED + scale))
        contents = "".join(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n" for record in records)
        report = audit(cases, records, scale)
        report["sha256"] = sha256(contents.encode()).hexdigest()
        results[split] = (records, contents, report)
    train, validation = (results[split][0] for split in ("train", "validation"))
    for key in ("id", "scenario_id", "session_id"):
        assert {row[key] for row in train}.isdisjoint(row[key] for row in validation)
    names = {case.ident: case.facts["name"] for cases in partitions.values() for case in cases}
    assert {normalized_query(row) for row in train}.isdisjoint(normalized_query(row) for row in validation)
    assert {normalized_query(row, names) for row in train}.isdisjoint(normalized_query(row, names) for row in validation)
    signatures = [signature(case) for cases in partitions.values() for case in cases]
    assert len(signatures) == len(set(signatures)) == 625
    manifest = {"seed": SEED, "history_mode": "full", "max_tool_calls": None, "training_run": False,
                "provenance": "Deterministic synthetic scenario profiles and rule-labeled tool requests; not real user traffic.",
                "checks": ["scenario/session/row IDs disjoint", "scenario facts disjoint", "normalized queries disjoint",
                           "queries disjoint after removing project aliases", "full ordered history replay",
                           "documented cross quotas", "matched contrast pairs"],
                "splits": {split: report for split, (_, _, report) in results.items()}}
    files = {f"{split}.jsonl": contents for split, (_, contents, _) in results.items()}
    files["audit.json"] = json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    if not args.check:
        OUTPUT.mkdir(exist_ok=True)
    for filename, contents in files.items():
        path = OUTPUT / filename
        if args.check:
            if path.read_bytes() != contents.encode():
                raise SystemExit(f"Reproducibility check failed: {path}")
        else:
            path.write_text(contents, encoding="utf-8")
    for split, (_, _, report) in results.items():
        print(f"{split}: {report['records']} rows, {report['scenarios']} scenarios, {report['sessions']} sessions, "
              f"max history {report['max_observed_history_calls']} calls, contrast pairs {dict(report['contrast_pairs'])}")


if __name__ == "__main__":
    main()
