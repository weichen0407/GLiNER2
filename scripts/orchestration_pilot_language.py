PHRASES = {
    "research": (("find public examples", "look up public case studies", "check public product pages"),
                 ("Find public engineering case studies addressing {issue}",
                  "Check public product pages for recent examples of how others address {issue}",
                  "Look up real-world examples on public engineering sites, not in journals")),
    "project_lookup": (("pull internal build notes", "retrieve our test records", "get the project files"),
                       ("Pull the internal test notes for our {item}",
                        "Retrieve the design notes and measurements from the project folder",
                        "Check our internal build records for {issue}")),
    "analyze": (("compare both design options", "break down the engineering problem", "weigh the two options"),
                ("Compare {option} with {alternative} against {limit}",
                 "Break down {issue} into likely causes and constraints",
                 "Weigh the two candidate designs using the available evidence")),
    "review": (("audit the draft's evidence", "check the technical claims", "review the draft conclusions"),
               ("Review the existing draft for claims that the tests do not support",
                "Check the draft's reasoning about {issue} for errors and missing evidence",
                "Check whether the existing recommendation follows from the cited measurements")),
    "report": (("write a decision memo", "produce a technical brief", "update the engineering report"),
               ("Write a one-page engineering memo with the decision and open points",
                "Update the technical report with the findings on {issue}",
                "Turn the outcome into a brief technical report for the next review")),
    "literature_search": (("find peer-reviewed papers", "pull published studies", "find relevant journal papers"),
                          ("Find peer-reviewed studies on {issue} in {article_item}",
                           "Pull journal papers with measured results, not trade press",
                           "Find published experimental studies relevant to the two approaches")),
    "patent_search": (("list relevant patents", "pull related patent claims", "find published patents"),
                      ("List published patents that describe {option} in {article_item}",
                       "Find related patent documents and pull their independent claims",
                       "Return the relevant patent documents, without judging novelty")),
    "standards_lookup": (("find the test standard", "look up test-method clauses", "pull relevant standard clauses"),
                         ("Find the engineering standard and test-method clauses relevant to {issue}",
                          "Look up the applicable standard's edition and test conditions for the {item}",
                          "Locate the specification clauses for the proposed qualification method")),
    "material_search": (("find material property data", "look up candidate materials", "find comparable material grades"),
                        ("Find material grades and supporting property data for the {item}",
                         "Look up material candidates with comparable property measurements",
                         "Find published material-property values relevant to {limit}")),
    "company_intel": (("profile {company}'s engineering", "look up {company}'s R&D", "profile {company}'s technical work"),
                      ("Profile {company}'s technical capabilities and work on this product type",
                       "Find out what {company} develops in-house for products like the {item}",
                       "Give me a technical profile of {company}, including its engineering focus")),
    "technology_landscape": (("map industry-wide design trends", "map approaches across manufacturers", "map the technology landscape"),
                             ("Map how designs for {issue} have evolved across manufacturers",
                              "Describe the main technology branches and how they have changed across companies",
                              "Map approaches across the field, rather than profiling a single supplier")),
    "prior_art_check": (("check whether our design already exists", "check novelty against prior art", "check if this was disclosed"),
                        ("Check whether earlier disclosures already describe {option} in this configuration",
                         "Compare the proposed feature with prior art and identify any novelty gaps",
                         "Check whether the feature underlying {option} was already disclosed")),
    "concept_generate": (("propose new design concepts", "suggest new design mechanisms", "give me fresh design options"),
                         ("Propose new engineering concepts for reducing {issue}",
                          "Suggest alternative design mechanisms beyond {option} and {alternative}",
                          "Give me new ways to change the {item} while preserving {limit}")),
    "feasibility_assess": (("assess the proposed design's feasibility", "check whether this design can work", "assess if the candidate meets limits"),
                           ("Assess whether the proposed use of {option} can meet {limit}",
                            "Check whether the proposed {item} can meet its engineering constraints",
                            "Assess the proposed configuration and identify any validation still needed")),
    "cost_optimize": (("propose BOM savings", "find ways to cut build cost", "reduce cost without changing performance"),
                      ("Propose savings against the current BOM while preserving {limit}",
                       "Find ways to lower the {item}'s build cost without losing the required function",
                       "Recommend cost reductions using the supplied materials and assembly cost baseline")),
}

NEGATIVES = {
    "language": (
        ("Translate the heading '{issue} notes' into French", "Translate '{item} review' into Spanish", "Fix typos in the pasted {item} heading"),
        ("Translate the supplied title for the {item} report into French without rewriting it",
         "Fix grammar in the pasted notes about {issue} without changing any technical wording",
         "Polish the supplied title, keeping the existing meaning and measurements"),
    ),
    "coordination": (
        ("Draft a scheduling note for our {item} review", "Draft a reminder for tomorrow's design meeting", "Draft a note asking when the team can meet"),
        ("Draft a chat message asking whether Wednesday afternoon works for the {item} review",
         "Write a reminder asking the team to join tomorrow's {item} meeting, but do not send it",
         "Draft a note asking which of the two proposed review times works for everyone"),
    ),
    "formatting": (
        ("Sort the pasted {item} test rows by sample ID", "Copy the {item} headings into a list", "Fix capitalization in the pasted test headings"),
        ("Sort the pasted trial rows by sample ID without changing or interpreting the values",
         "Make the {item} table headers title case and leave the cells untouched",
         "Copy the pasted test columns to a Markdown table without adding or calculating values"),
    ),
}

INTRODUCTIONS = {
    "structured": ("Context: {name}, {item}.", "Item: {item} ({name}).", "Reference: {name} / {issue}."),
    "narrative": ("This is for {name}.", "I'm working on {name}.", "This is about {name}."),
    "conversational": ("Hey, on {name}:", "Quick one for {name}:", "Ok, for {name}—"),
    "messy": ("{name} again—right:", "Wait, for {name}:", "{name}, sorry, this:", "{name}, actually—"),
}

FOLLOWUPS = {
    "structured": ("Follow-up: {name}.", "Next pass: {name}.", "Update request for {name}:"),
    "narrative": ("This follows up on {name}.", "I have one more request for {name}.", "For the next pass on {name}:"),
    "conversational": ("One more on {name}:", "Back to {name}:", "And for {name}…"),
    "messy": ("Hold on, one more on {name}:", "{name}, nearly forgot:", "Actually, another thing for {name}:"),
}

BACKGROUND = (
    "The project is evaluating {article_item} for {setting}, and {issue} is the issue on the review list.",
    "Our team is working on {article_item} for {setting}. The current concern is {issue}.",
    "This question is for the {item} work in {setting}. The design discussion has focused on {issue}.",
    "We have been looking at {issue} on the {item}, with {setting} as the intended setup.",
    "The {item} goes into {setting}. The team raised {issue} when it met about the current build.",
    "The current work concerns {issue} on {article_item} that will be used in {setting}.",
)

LONG_CONTEXT = (
    "The two design directions currently on the table are {option} and {alternative}; neither is an approved replacement. One constraint the team noted is {limit}.",
    "One draft uses {option}, and a second draft uses {alternative}. Both are still under discussion. The design owner said we need to preserve {limit}.",
    "We have an existing option based on {option} and a second idea based on {alternative}. The open work is about the current build, not a blank-slate redesign. Keep {limit} in mind.",
    "The team has been discussing {option} versus {alternative}. For now the project still depends on {limit}, and nobody has agreed to change that constraint.",
)

LONG_BOUNDARY = (
    "The discussion notes are provisional and the listed options are not approved. Treat earlier assumptions as background rather than as fresh measurements from the current build.",
    "There are notes from earlier builds and a short account of the current trial. Keep those sources distinct so that an older observation is not mistaken for a result from this setup.",
    "A few people will read the result without attending the design meeting. Anything described as an open question in the project notes is still open as far as this request is concerned.",
    "The attached material is for this work item, not for other prototypes. The team wants to keep the request narrow enough to fit the time available before the next review.",
)


TIGHT = dict(zip(PHRASES, (
    "find public cases", "pull internal notes", "compare options", "check draft evidence", "write technical memo",
    "find journal papers", "find related patents", "find test standards", "find material grades", "profile {company}",
    "map industry trends", "check prior art", "propose alternatives", "assess design feasibility", "suggest BOM savings",
), strict=True))

REFRESH = {
    "research": "Look for newer public examples of how others address {issue}",
    "project_lookup": "Pull the latest revision of the internal build notes for {name}",
    "analyze": "Revisit the comparison of {option} and {alternative} with the latest measurements in mind",
    "review": "Review the revised draft and flag any claims that are still unsupported",
    "report": "Update the existing technical memo with the latest findings on {issue}",
    "literature_search": "Extend the paper search to recently published studies on {issue}",
    "patent_search": "Refresh the patent list and include claims from newly found documents",
    "material_search": "Refresh the material shortlist with any better documented candidates",
    "feasibility_assess": "Reassess the proposed {item} against {limit} in light of the latest checks",
}


def actions(tool_ids, facts, brief, rng, tight=False, earlier=()):
    if tight:
        return [TIGHT[tool].format_map(facts) for tool in tool_ids]
    return [(REFRESH[tool] if not brief and tool in earlier and tool in REFRESH and rng.random() < 0.7
             else rng.choice(PHRASES[tool][not brief])).format_map(facts) for tool in tool_ids]


def negative_action(kind, facts, brief, rng):
    return rng.choice(NEGATIVES[kind][not brief]).format_map(facts)


def combine(clauses, style):
    def capitalized(text):
        return text[0].upper() + text[1:]

    def lowercase(text):
        return text[0].lower() + text[1:]

    if style == "structured":
        return " ".join(f"{index}) {capitalized(clause).rstrip('.')}." for index, clause in enumerate(clauses, 1))
    if len(clauses) == 1:
        return capitalized(clauses[0]).rstrip(".") + "."
    if style == "conversational":
        return capitalized(clauses[0]) + "; then " + "; ".join(map(lowercase, clauses[1:])).rstrip(".") + "."
    if style == "messy":
        return capitalized(clauses[0]) + "; " + "; then ".join(map(lowercase, clauses[1:])).rstrip(".") + "."
    return capitalized(clauses[0]) + ". Then " + ". Then ".join(map(lowercase, clauses[1:])).rstrip(".") + "."


def context(facts, style, length, rng, negative="", followup=False):
    openings = FOLLOWUPS if followup and rng.random() < 0.6 else INTRODUCTIONS
    opening = rng.choice(openings[style]).format_map(facts)
    if length == "short":
        subject = rng.choice((facts["item"], facts["issue"]))
        if style == "structured":
            return f"{facts['name']} ({subject}):"
        return f"{opening.rstrip(':.—…')} ({subject}):"
    body = rng.choice(BACKGROUND).format_map(facts)
    if length == "medium":
        return f"{opening} {body}"
    if negative:
        notes = rng.choice((
            "The project calls the current options {option} and {alternative}. Several people are sharing the working document, and it still contains headings and notes from the earlier build. The names in the draft match the ones on the team calendar.",
            "The last review notes mention {option} and {alternative}. The prototype is still on the shared bench and the test group has its own copy of the measurements. This is the same work item we discussed in the previous project meeting.",
            "The workstream has two references, one for {option} and one for {alternative}. The engineering team keeps these in a shared pack along with the acceptance notes and the open questions. Nothing in the pack is marked as approved yet.",
            "There are two candidate builds on the list: {option} and {alternative}. The project group includes people who did not attend the last bench session, so they are working from the supplied notes and the relevant meeting thread.",
        )).format_map(facts)
        return f"{opening} {body} {facts['setting_detail']} {notes}"
    return f"{opening} {body} {facts['setting_detail']} {rng.choice(LONG_CONTEXT).format_map(facts)} {rng.choice(LONG_BOUNDARY)}"


def scope(plan, level, brief, facts):
    if not plan:
        if level == "hard":
            return "No technical judgment" if brief else "Do not make a technical judgment or change any measured result"
        return "No new findings" if level == "medium" else ""
    if level == "hard":
        return "Keep limits unchanged" if brief else f"Keep {facts['limit']} unchanged and distinguish observed evidence from assumptions"
    if level == "medium" and len(plan) == 1:
        return "This build only" if brief else "Limit the work to the current configuration, without widening the scope"
    return ""
