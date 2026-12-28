"""Query understanding: intent classification, entity and constraint extraction,
follow-up resolution and query rewriting.

All of this is deterministic, for three reasons:

* Entities and constraints decide *what data is retrieved and which ranking
  is shown*. Those decisions must be reproducible and must not depend on an
  LLM that can hallucinate a locality or misread "under 20k".
* It costs well under a millisecond, while an LLM-based classifier would
  add an extra model round-trip to every request.
* It is unit-testable.

The LLM's job starts after this: it explains retrieved evidence in natural
language.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from typing import Any

from backend.app.rag.access import ACCESS_ATTRIBUTE_WORDS
from backend.app.rag.constraints import extract_bhk, extract_budget  # noqa: F401  (re-exported)
from backend.app.rag.gazetteer import Gazetteer, LocalityRef, normalize
from backend.app.services.landmarks import find_landmark

# ---------------------------------------------------------------------------
# Vocabularies
# ---------------------------------------------------------------------------

# Attributes NIVAAS has data for -> trigger words
SUPPORTED_ATTRIBUTES: dict[str, tuple[str, ...]] = {
    "rent": ("rent", "rents", "price", "prices", "cost", "costs", "expensive", "cheap",
             "cheaper", "cheapest", "affordable", "affordability", "budget", "pricey", "costly",
             "rate", "rates", "how much is", "how much are", "how much does", "how much for"),
    "availability": ("listing", "listings", "availability", "available", "inventory",
                     "options", "choices", "find a place", "vacancy", "vacancies"),
    "activity": ("crowded", "busy", "dense", "density", "quiet", "quieter", "peaceful",
                 "calm", "calmer", "lively", "activity", "active", "vibe", "noisy", "happening"),
    "score": ("score", "scores", "rating", "ratings", "overall", "rank", "ranked",
              "ranking", "rankings"),
    "rent_per_sqft": ("sqft", "sq ft", "square foot", "square feet", "per sq", "psf"),
    # "flat" and "apartment" name the home being asked about ("rent for a flat in X"),
    # not the mix of home types, so they are not triggers here.
    "home_mix": ("furnished", "furnishing", "unfurnished", "bhk", "villa", "villas", "independent house",
                 "studio", "property type", "property types", "types of homes", "home types"),
    # Accessibility attributes (OpenStreetMap, feature_store access-v1).
    **ACCESS_ATTRIBUTE_WORDS,
}
ACCESS_ATTRIBUTES = frozenset(ACCESS_ATTRIBUTE_WORDS)

# Attributes users ask about that NIVAAS has NO locality-level data for.
UNSUPPORTED_ATTRIBUTES: dict[str, tuple[str, ...]] = {
    # Accessibility to metro, buses, healthcare, schools, restaurants, parks,
    # groceries and gyms is supported (see SUPPORTED_ATTRIBUTES); these are not.
    "tree cover and lakes": ("trees", "tree cover", "nature", "lake", "lakes"),
    "markets and shopping": ("market", "markets", "shops", "shopping", "mall", "malls"),
    "walkability": ("walkability", "walkable", "walk", "walking", "pedestrian", "footpath"),
    "safety and crime": ("safety", "safe", "unsafe", "crime", "crimes", "theft", "secure", "security"),
    "cleanliness": ("cleanliness", "clean", "garbage", "dirty", "hygiene"),
    "water reliability": ("water", "water supply", "borewell", "tanker"),
    "traffic and congestion": ("traffic", "congestion", "jam", "jams"),
    "air quality and pollution": ("pollution", "polluted", "aqi", "air quality"),
    "flooding": ("flood", "flooding", "waterlogging"),
    "nightlife": ("nightlife", "pubs", "bars"),
    # The listing source (data/raw/rentals) has no deposit or maintenance column.
    "security deposit": ("deposit", "deposits", "security deposit", "advance amount"),
}

LIFESTYLES: dict[str, tuple[str, ...]] = {
    "student": ("student", "students", "college student", "studying"),
    "family": ("family", "families", "kids", "kid", "children", "child", "toddler", "baby", "school going"),
    "couple": ("couple", "couples", "partner", "spouse", "married", "wife", "husband", "newlyweds",
               "fiance", "fiancee", "girlfriend", "boyfriend"),
    "young professional": ("professional", "professionals", "working", "techie", "employee",
                           "job", "it employee", "software"),
}

# Lifestyles people state that the engine has no profile for: surfaced, never guessed.
# (Mapping "bachelor" to "young professional" would be a guess about the person.)
UNMAPPED_LIFESTYLES: dict[str, tuple[str, ...]] = {
    "bachelor": ("bachelor", "bachelors"),
    "single person": ("single person", "living alone", "live alone", "solo", "by myself"),
    "senior citizen": ("senior citizen", "senior citizens", "retired", "retiree", "elderly"),
    "pet owner": ("pet", "pets", "dog", "cat"),
}

PRIORITIES: dict[str, tuple[str, ...]] = {
    "quiet": ("quiet", "quieter", "peaceful", "calm", "calmer", "less crowded", "not crowded"),
    "active": ("lively", "active", "vibrant", "happening", "busy"),
    "choices": ("options", "choices", "more listings", "availability", "many listings"),
    "affordable": ("affordable", "cheap", "cheapest", "cheaper", "budget", "low rent",
                   "lower rent", "save money", "inexpensive"),
}

_AMENITY_AVAILABILITY_RE = re.compile(r"\b(amenit(?:y|ies)|facilit(?:y|ies))\s+availability\b")

# Comparatives ("cheaper", "cheapest") ask for a rent comparison or ranking,
# not a budget constraint, so they are deliberately not listed here.
QUALITATIVE_BUDGET = ("limited budget", "tight budget", "low budget", "small budget",
                      "budget friendly", "budget-friendly", "on a budget", "affordable",
                      "cheap", "inexpensive", "low rent")

# Umbrella words that stand for several accessibility attributes.
ATTRIBUTE_GROUPS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "public transport": (("public transport", "public transportation", "transit", "transport",
                          "transportation", "connectivity", "connected"), ("metro", "bus")),
    "amenities": (("amenity", "amenities", "facilities", "conveniences", "daily needs", "essentials"),
                  ("healthcare", "grocery", "restaurants", "parks")),
}
# "limited public transport", "fewest parks": rank from the weak end.
_WEAK_END_RE = re.compile(
    r"\b(limited|poor|poorly|lacking|lacks?|fewest|least|worst|weak|bad|far from|farthest|furthest|"
    r"without|few|little)\b")
# Questions about what NIVAAS does not know, rather than about a topic.
_COVERAGE_RE = re.compile(
    r"\b(insufficient|missing|incomplete|limited|lacking|lacks?|no|without|sparse|poor|gaps? in)\s+"
    r"(?:\w+\s+)?(data|information|coverage)\b|\bdata (coverage|gaps?|quality|completeness)\b|\bcoverage\b"
    r"|\b(?:not|don ?t|doesn ?t|n't)\b(?: \w+){0,3} (?:enough|much|any|sufficient) (?:data|information|info)\b"
    r"|\b(?:little|less|least) (?:data|information)\b"
    r"|\bwhat (?:can ?t|cannot|can not|doesn ?t|don ?t|won ?t) (?:nivaas|you|it) (?:tell|know|cover|answer|show)\b"
    r"|\b(?:nivaas|you) (?:can ?t|cannot|can not|doesn ?t|don ?t) (?:tell|know|cover) (?:me )?(?:about|anything)\b"
    r"|\b(?:no|zero|without|not have|don ?t have|doesn ?t have|missing) (?:any )?(?:rental )?listings\b")
# "give me the final comparison", "summarise": recap the conversation's localities.
_SUMMARY_RE = re.compile(
    r"\b(final comparison|overall comparison|summar(?:y|ise|ize)|recap|final verdict|wrap (?:it )?up|"
    r"bottom line|all together|everything so far|so far|side by side)\b")
# A follow-up chain this long has probably drifted; stop resolving pronouns to it.
MAX_FOLLOWUP_TURNS = 8

GREETINGS = {"hi", "hello", "hey", "hii", "namaste", "yo", "good morning", "good evening",
             "good afternoon", "thanks", "thank you"}
# A message that is only a greeting or thanks: at least one of these words ...
_GREETING_WORDS = {"hi", "hello", "hey", "hii", "heya", "namaste", "yo", "morning", "evening", "afternoon",
                   "thanks", "thank", "thx", "ty", "cheers"}
# ... and otherwise only these ("hello there", "thanks a lot, that helps").
_GREETING_FILLER = {"good", "there", "nivbot", "bot", "all", "so", "much", "a", "lot", "again", "for", "the",
                    "that", "this", "it", "helps", "helped", "helpful", "great", "ok", "okay", "cool", "awesome",
                    "perfect", "nice", "very", "really", "you", "guys", "everyone", "your", "help", "and"}


def is_greeting(normalized: str) -> bool:
    words = normalized.split()
    return (bool(words) and len(words) <= 8 and any(w in _GREETING_WORDS for w in words)
            and all(w in _GREETING_WORDS or w in _GREETING_FILLER for w in words))

# Words that point back at localities already under discussion.
PRONOUNS = re.compile(
    r"\b(they|them|their|theirs|both|it|its|this one|that one|these|those|either|neither|"
    r"the two|the first|the second|the third|which one|which of|this area|this locality|"
    r"that area|that locality|this place|here)\b"
)
FOLLOWUP_OPENERS = re.compile(r"^(what about|how about|and|also|what if|then|ok|okay|so|same)\b")
# Questions over the whole city start a fresh topic, not a follow-up.
CITYWIDE = re.compile(
    r"\b(localities|areas|neighbou?rhoods|places|locations|bangalore|bengaluru|"
    r"in the city|across the city|any locality|a locality|which locality|what locality)\b"
)
_HELP_RE = re.compile(r"\b(what can you do|help me|how do i use|what do you know|what data|who are you)\b|^help$")
# Text is normalised before matching, so "what's" arrives as "what s" and "how's" as "how s".
_METHOD_RE = re.compile(
    r"\b(how (is|are|do you|does|do|s)|what (?:exactly |really )?(?:does|is|are|s|goes into|feeds into|makes up)|"
    r"explain|walk me through|break down|breakdown|describe|tell me how|show me how)\b.*"
    r"\b(score|scores|scored|scoring|calculated|computed|ranked|rank|ranking|density|inventory|methodology|"
    r"weights?|weighting|weighted|formula|bonus|threshold|cut ?off|minimum (?:number of )?(?:listings|score)|"
    r"sample size|points|budget fit|match score|match (?:percentage|percent)|"
    r"(?:part|parts|component|components|piece) of (?:the |my |a )?match|(?:overall|nivaas|final) (?:\w+ )?(?:number|rating|score))\b"
)
_METHOD_RE = re.compile(_METHOD_RE.pattern + r"|\bhow many listings\b.*\b(?:need|needs|needed|required|before|"
                        r"qualify|count|rank|ranked)\b")
# How recommendations are made, without a score word: "what factors decide which areas you
# recommend?", "on what basis...?", "how does my office change the results?". Only used when
# the question names no locality and states no constraint of its own, so "how do you pick an
# area under 20k for a student?" stays a recommendation.
_METHOD_PROCESS_RE = re.compile(
    r"\b(?:what|which) (?:factors|criteria|inputs|signals)\b|\bon what basis\b"
    r"|\bhow do you (?:decide|choose|pick|order|sort|select)\b"
    r"|\b(?:logic|reasoning|method) (?:behind|for|of) (?:your |the |my )?(?:suggestions|recommendations|results|"
    r"ranking|matches|order)\b"
    r"|\bhow (?:does|do|would|will) (?:my |the |your )?(?:\w+ ){0,2}(?:change|affect|influence|shift) "
    r"(?:my |the |your )?(?:results|ranking|recommendations|matches|match|match score|order)\b"
    # 2026-12-16, fitted on eval/datasets/methodology_v1.jsonl (dev split only):
    # "tell me what goes into a recommendation", "what determines whether an area is recommended?",
    # "what decides the order of the suggested areas?"
    r"|\bwhat (?:goes|go|went) into\b.*\b(?:recommend\w*|suggestions?|rankings?|scores?|match\w*|results)\b"
    r"|\bwhat (?:determines|decides|drives|controls|makes)\b.*\b(?:recommend\w*|suggested|suggestions?|"
    r"rank\w*|order|scores?|match\w*)\b"
    # "how do recommendations work here?"
    r"|\bhow (?:do|does|are|is) (?:your |the |nivaas |these |my )?(?:recommendations?|rankings?|suggestions|"
    r"matches|scores?|scoring)\b (?:\w+ )?(?:work|works|made|done|generated|calculated|decided|built|"
    r"put together|worked out)\b"
    # "what role does my office location play?"
    r"|\bwhat (?:role|part|difference) (?:does|do) (?:my |the |your )?(?:\w+ ){1,3}(?:play|make)\b"
    # "is my budget used in the ranking?", "are metro stations part of the score?",
    # "does the commute matter in your recommendations?", "does my lifestyle choice change the results?"
    r"|\b(?:is|are|does|do) (?:my |the |your |a )?(?:budget|lifestyle|priority|priorities|commute|office|"
    r"work ?area|workplace|metro|metro stations?|amenities|accessibility|rent|inventory|density|listings?|bhk|"
    r"furnishing)(?: \w+){0,2} (?:part of|used|included|counted|factored|considered|matter|matters|affect|"
    r"change|influence|count|play)\b.*\b(?:scores?|scoring|rank\w*|results|recommend\w*|match\w*|order)\b")
# "How fresh is the rental data?", "when were the scores last updated?": answered from the
# database's own load timestamps (services/data_freshness.py), never from a static document.
_FRESHNESS_RE = re.compile(
    r"\b(?:fresh|freshness|up to date|out of date|outdated|stale|last (?:update|refresh|collect|scrape)\w*"
    r"|how (?:old|recent|current)|when (?:was|were|is|are|did|do)\b.*\b(?:update|refresh|collect|scrape|"
    r"compute|recalculate)\w*)")
# "What is the minimum rent in the city?": city-wide asking-rent statistics from the listings.
_CITY_RENT_RE = re.compile(
    r"\b(?:minimum|min|lowest|maximum|max|highest|average|avg|mean|median|typical|overall)\b(?: \w+){0,3} "
    r"(?:rent|rents|rental price|asking rent)s?\b.*\b(?:city|bengaluru|bangalore|citywide|city wide|overall|"
    r"across|anywhere|in general|whole)\b"
    r"|\b(?:city ?wide|bengaluru|bangalore|city s|citys)\b(?: \w+){0,2} (?:minimum|lowest|average|median|typical|"
    r"highest|maximum) (?:rent|rents)\b")
_RELIABILITY_RE = re.compile(r"\b(?:reliable|reliability|trust|trustworthy)\b.*\b(?:average|figures?|numbers?|"
                             r"listings?|rents?|sample)\b")
_PROVENANCE_RE = re.compile(
    r"\b(data|information)\b.*\b(source|sources|come from|fresh|updated|old|available|have)\b"
    # Questions about the data and method themselves, answered from the methodology documents:
    # known limitations, how much a factor weighs, and how far to trust a figure.
    r"|\b(?:known |main |any )?(?:limitations?|caveats?|shortcomings|blind spots)\b"
    r"|\bhow much (?:weight|does (?:\w+ ){1,4}(?:count|matter|weigh|contribute))\b"
    r"|\b(?:budget|rent|lifestyle|priority|commute|work area|office|listings|inventory|density)\b(?: \w+){0,2} "
    r"(?:count|counts|matter|matters|weigh|weighs)\b.*\b(?:match|score|ranking|rank|order)\b"
    r"|" + _RELIABILITY_RE.pattern)
ORDINALS = {"first": 0, "1st": 0, "second": 1, "2nd": 1, "third": 2, "3rd": 2, "fourth": 3, "4th": 3,
            "fifth": 4, "5th": 4, "last": -1, "latter": -1, "former": 0}

_TOP_N_RE = re.compile(r"\btop\s+(\d{1,2})\b")
_COUNT_WORDS = {"two": 2, "2": 2, "three": 3, "3": 3, "four": 4, "4": 4, "five": 5, "5": 5}
_COUNT_REF_RE = re.compile(r"\b(first|top|last|bottom|final)\s+(two|three|four|five|[2-5])\b")
# "the two", "those three", "both": a set of a given size, not a position in a list.
_SET_REF_RE = re.compile(r"\b(?:the|those|these|both|all)\s+(two|three|four|five|[2-5])\b|\bboth\b")
_QUAL_BUDGET_RE = re.compile(r"\b(limited|tight|low|small|modest|strict|lower)\s+(?:\w+\s+)?budget\b")
_SUPERLATIVE_RE = re.compile(
    r"\b(cheapest|lowest rent|most listings|most affordable|highest|most expensive|busiest|"
    r"quietest|fewest|least|top \d+)\b"
)
_SEEKS_PLACE_RE = re.compile(
    r"\b(locality|localities|area|areas|neighbou?rhoods?|places?|where should|where can|where to|"
    r"live|stay|move|relocate|shift|suggest|recommend|recommendation)\b"
)

# Workplace phrasing, on normalised text: "I work in Whitefield", "my office's in
# Electronic City", "job is based in X", "I commute to X", "my office moves to X".
_WORK_RE = re.compile(
    r"\b(?:work|working|office|offices|job|workplace|company|campus|commute|commuting|employer|college|"
    r"university|institute)"
    r"(?: s| is| s based| is based| based| located| is located| moves| moved| moving| will be| shifts?| shifting)?"
    r"\s+(?:in|at|near|to|out of|around)\s+([a-z0-9 ]{3,60})"
    # "I'm based at Manyata Tech Park" ("based in X" can mean home, so it is not a cue)
    r"|\b(?:i m|i am|im|we re|we are) based (?:at|out of)\s+([a-z0-9 ]{3,60})"
    # "my workplace is Ecospace": a named place with no preposition
    r"|\bmy (?:workplace|office|employer|company|college|campus|university) is\s+"
    r"(?!in\b|at\b|near\b|around\b|far\b|close\b|not\b|a\b|an\b|the same\b)([a-z0-9 ]{3,60})")
# Where a place phrase ends ("near Manyata Tech Park under 25k, for a couple").
_PHRASE_STOP = frozenset(
    "under below within for with and or where what which who suggest recommend recommendation please budget rent "
    "i i m im my so that can should could would every each daily but max upto up less than around near "
    "is are was find show me give list localities areas places area locality somewhere suitable good "
    "best cheap affordable decent having has have".split())
# Place phrases that are not landmarks ("near the metro", "near my office").
_GENERIC_PLACES = frozenset({"me", "here", "there", "it", "my office", "office", "work", "my work", "the city",
                             "city", "bangalore", "bengaluru", "town", "the centre", "the center", "home"})
# "Manyata Tech Park" is a workplace, not a parks question.
_WORKPLACE_PARK_RE = re.compile(r"\b(tech|it|business|software|industrial|technology|sez|corporate|office)\s+parks?\b")

# Exclusions: a locality right after one of these cues is excluded, as is a list
# continuing it ("except Koramangala and BTM Layout"). Matched on normalised text.
_EXCLUDE_CUE_RE = re.compile(
    r"(?:^| )(?:exclude|excluding|except|excepting|other than|apart from|but not|not in|not near|not|no|without|"
    r"skip|skipping|avoid|avoiding|rule out|ruling out|leave out|leaving out|drop|remove|minus|anything but|"
    r"aren t in|isn t in|is not in|are not in|outside|outside of|instead of|"
    r"(?:don t|do not|dont|doesn t|won t) (?:want|like|need|show|include|consider|suggest)|not interested in|"
    r"(?:any ?where|any ?place|anything|some ?where|some ?place|(?:any|some|other) (?:area|locality|neighbou?rhood)|"
    r"places|areas|localities|neighbou?rhoods) (?:but|except|other than)|"
    r"(?:rather|prefer) not (?:to )?(?:live|stay|be|move|rent|look)|"
    r"(?:not|never|don t|do not|won t|wouldn t|can t) (?:want to |like to )?(?:be )?"
    r"(?:live|living|stay|staying|move|moving|rent|renting|look|looking))"
    r"(?: (?:the|any|anything in|places in|areas in|localities in|in|at|near|around|to|like|areas like|places like))?$")
# Exclusions stated after the name ("X is a no-go", "keep X off the list"): the words
# between this locality and the next one must start with one of these.
_EXCLUDE_AFTER_RE = re.compile(
    r"^(?:(?:is|are|s|also|too|as well|a|an|just|totally|definitely|absolutely)\s)*"
    r"(?:no go|non starter|not an option|not for me|not happening|off the (?:list|table)|off my list|"
    r"out of the question|ruled out|excluded)\b")
# "keep / leave / take / cross X off (the list)", "keep X out".
_EXCLUDE_AROUND_RE = (re.compile(r"(?:^| )(?:keep|leave|take|cross|strike|knock)$"),
                      re.compile(r"^(?:off|out)\b"))
_INCLUDE_CUE_RE = re.compile(
    r"(?:^| )(?:include|re include|reinclude|add back|bring back|put back|allow|undo excluding|"
    r"stop excluding|un exclude|unexclude)(?: (?:the|back))?$")
_LIST_GLUE = frozenset({"and", "or", "nor", "also", "even", "the", "too", "either"})
_CLEAR_BHK_RE = re.compile(r"\b(any (?:bhk|size|configuration|number of (?:bed)?rooms)|"
                           r"(?:bhk|size) (?:does ?n t|doesn t|does not|don t) matter|"
                           r"(?:don t|do not) care about (?:the )?(?:bhk|size)|"
                           r"no (?:bhk|size) preference|forget the (?:bhk|size)|ignore the (?:bhk|size))\b")

# "show me something else", "any other options?", "next five": more engine results.
_MORE_RESULTS_RE = re.compile(
    r"\b(something else|anything else|other options?|more options|other (?:localities|areas|places|suggestions|"
    r"choices|ones|matches)|what else|next (?:\d+|two|three|four|five|few|ones|page|set|batch)|show (?:me )?more|"
    r"more (?:results|suggestions|localities|areas|places|matches)|different (?:ones|options|localities|areas))\b")
# "tell me more about X": a full profile, not the previous turn's topic.
_MORE_ABOUT_RE = re.compile(
    r"\b(tell me more|more about|more details|more info|details (?:on|about|of|for)|full (?:details|picture|"
    r"profile)|everything about|in detail|describe)\b")
# What NIVAAS knows or lacks about one locality.
_LOCALITY_DATA_RE = re.compile(
    r"\b(?:what|which)\b.*\b(?:data|information|info|figures|metrics|numbers|details)\b.*\b(?:have|hold|got|"
    r"missing|lack|lacking|available|exist|there|know)\b"
    r"|\bwhat (?:do|don t|dont|do not) you (?:know|have)\b"
    r"|\b(?:missing|gaps?|lacking|unavailable)\b.*\b(?:data|information|figures|metrics)\b"
    r"|\b(?:data|information|figures|metrics)\b.*\b(?:missing|gaps?|lacking|unavailable)\b"
    r"|\bwhat (?:is|s) missing\b")
# "that locality", "this one": exactly one locality is meant.
_SINGULAR_REF_RE = re.compile(r"\b(?:that|this) (?:locality|area|place|one|neighbou?rhood)\b")
# "make it a 2BHK": "it" is the search, not a locality.
_EDIT_PRONOUN_RE = re.compile(r"\b(make|change|switch|set|turn|keep|update) (it|that|this)\b")
# "near Whitefield" is a location constraint only inside a request for places to
# live ("suggest localities near Whitefield"); "is there a metro near X" is not.
# "is there good X in L", "are there any X near L", "does L have X": X is the topic asked about.
_TOPIC_QUESTION_RE = re.compile(
    r"^(?:is|are) there (?:(?:any|a|an|good|great|many|decent|nice|lots of|plenty of|enough|some) )*"
    r"(?P<t>[a-z][a-z ]{2,30}?) (?:in|near|around|at|close to) "
    r"|^(?:does|do) [a-z ]{3,40}? have (?:(?:any|a|an|good|great|many|decent|nice|some) )*(?P<t2>[a-z][a-z ]{2,30})$")
_HOUSING_WORDS = frozenset("place places area areas locality localities option options flat flats house houses home homes "
                           "room rooms rental rentals listing listings pg pgs apartment apartments property properties "
                           "data information info".split())
_NEAR_RE = re.compile(r"\b(?:near|nearby|close to|around|next to|not far from)\s+([a-z0-9 ]{3,40})")
_PLACE_REQUEST_RE = re.compile(
    r"\b(recommend|recommendation|suggest|suggestions?|looking for|find me|show me|where (?:should|can|to)|"
    r"localit(?:y|ies)|neighbou?rhoods?|places?|areas?|somewhere|find (?:a|an|some)|stay|live)\b")

# "compare it with BTM Layout", "how does it compare with X": one named
# locality, compared with the one already in context.
_COMPARE_WITH_RE = re.compile(r"\b(compare|compared|comparison|versus|vs|against|stack up|measure up)\b")
_PLURAL_PRONOUN = re.compile(r"\b(they|them|their|both|these|those|the two)\b")

# Questions with nothing to do with rental localities. Checked before any
# locality lookup, so "weather in Bengaluru" is not read as a locality question.
_OFF_TOPIC_RE = re.compile(
    r"\b(weather|forecast|temperature|humidity|will it rain|news|headlines?|cricket|football|ipl|sports?|"
    r"who won|stock market|stocks?|share price|sensex|nifty|bitcoin|crypto|recipe|movies?|films?|songs?|"
    r"jokes?|poem|elections?|politics|prime minister|chief minister|horoscope|translate|"
    r"what time is it|today s date)\b")

# "difference between the NIVAAS score and the match score", "is the match
# score the same as the NIVAAS score?".
_STORED_SCORE = r"(?:nivaas|final|stored|platform|overall|locality)\s+score"
_SCORE_DIFF_RE = re.compile(rf"\bmatch score\b.*\b{_STORED_SCORE}\b|\b{_STORED_SCORE}\b.*\bmatch score\b")
_SAME_OR_DIFFERENT_RE = re.compile(r"\b(same|different|difference|differ|differs|equal|identical)\b")

# "Which localities have an average rent under 15000?": a filter over every
# scored locality, not a recommendation.
_LIST_RE = re.compile(
    r"\b(which|what|list|show|all|any|every)\b.*\b(localities|areas|places|neighbou?rhoods)\b"
    r"|\b(localities|areas|places)\b.*\b(with|where|having|whose|that have|that has)\b")
_ADVICE_RE = re.compile(
    r"\b(recommend|recommendation|suggest|best|good|suitable|ideal|should|top|right for|fit|match|prefer)\b")
_INCLUDE_SMALL_RE = re.compile(
    r"\b(low[- ]?sample|small[- ]?sample|fewer (?:than \d+ )?listings|few listings|small ones|the rest|"
    r"all of them|every one|show all|list all|include (?:them|all|those|the others))\b")

# Values the recommendation engine understands, for state echoed by the client.
_ENGINE_LIFESTYLES = {"student": "student", "family": "family", "couple": "couple",
                      "young professional": "young professional", "professional": "young professional"}
_ENGINE_PRIORITIES = {"affordable", "choices", "active", "quiet"}
# The questionnaire's priorities (recommendation_service.MULTI_PRIORITIES) and destination ids.
_MULTI_PRIORITIES = ("affordable", "commute", "food", "parks", "essentials")
_DESTINATION_ID_RE = re.compile(r"^[a-z]{2,3}:[A-Za-z0-9/_.\-]{1,55}$")
_RANKED_SOURCES = {"engine", "ranking", "rent_filter"}
MAX_SHOWN = 50  # bound on "show me something else" paging


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------


@dataclass
class ParsedQuery:
    text: str
    normalized: str
    intent: str = "unknown"
    intent_reason: str = ""
    localities: list[LocalityRef] = field(default_factory=list)
    locality_source: str = "none"  # explicit | state | page | compare_context | none
    registry_only: list[str] = field(default_factory=list)
    attributes: list[str] = field(default_factory=list)
    unsupported: list[str] = field(default_factory=list)
    budget_min: float | None = None
    budget_max: float | None = None
    budget_qualitative: bool = False
    lifestyle: str | None = None
    priority: str | None = None
    work_area: str | None = None
    work_area_source: str | None = None  # work ("I work in X") | near ("localities near X") | state
    # From the questionnaire (via conversation state), never from free text: the two-priority
    # request and the re-resolvable destination the results page was ranked with.
    priorities: list[str] = field(default_factory=list)
    destination_id: str | None = None
    destination_text: str | None = None
    ranking_direction: str | None = None  # asc | desc
    off_topic: bool = False      # weather, news, sports...: not a rental-locality question
    score_difference: bool = False  # NIVAAS score vs match score
    freshness: bool = False          # "how fresh is the data?": load timestamps from the database
    reliability: bool = False        # "can I trust an average from two listings?"
    city_rent: bool = False          # "minimum rent in the city?": listing-level city statistics
    # Constraints stated in this turn itself, before conversation state is merged in (None: not resolved).
    stated_constraints: bool | None = None
    rent_filter: bool = False    # "which localities have an average rent under X?"
    include_small: bool = False  # rent filter: also list localities with few listings
    top_n: int = 5
    is_followup: bool = False
    weak_end: bool = False      # rank from the weak end ("limited public transport")
    summary: bool = False       # recap of the localities and topics discussed so far
    claimed_higher: str | None = None  # "why is A ranked above B" -> A (checked against the data)
    continues_ranking: bool = False  # elliptical follow-up to a city-wide ranking
    after_recommendation: bool = False  # previous turn was a recommendation (engine follow-up)
    injection_flags: list[str] = field(default_factory=list)
    # Constraints beyond budget/lifestyle/priority/work area.
    excluded: list[LocalityRef] = field(default_factory=list)  # "not Whitefield": never the subject
    bhk: int | None = None          # requested configuration; evidence only, never a ranking input
    # Constraints the user stated that NIVAAS could not map, as (kind, phrase):
    # surfaced in the answer instead of silently dropped.
    unresolved: list[tuple[str, str]] = field(default_factory=list)
    start: int = 0                  # engine results already shown ("show me something else")
    included: list[LocalityRef] = field(default_factory=list)  # "include X again": lifts an exclusion
    more_results: bool = False      # "show me something else" after a recommendation
    clarify: str | None = None      # why the question is ambiguous; answered with a question
    clarify_options: list[str] = field(default_factory=list)
    rewritten: str = ""
    # Set only by a validated query plan (rag/query_plan.py); resolve_context applies
    # them under the same state rules as the wording they stand for.
    more_results_hint: bool = False  # "show me something else"
    clear_bhk_hint: bool = False     # "any size is fine"

    def to_trace(self) -> dict[str, Any]:
        return {
            "intent": self.intent,
            "intent_reason": self.intent_reason,
            "localities": [r.name for r in self.localities],
            "locality_source": self.locality_source,
            "registry_only": self.registry_only,
            "attributes": self.attributes,
            "unsupported": self.unsupported,
            "budget_min": self.budget_min,
            "budget_max": self.budget_max,
            "budget_qualitative": self.budget_qualitative,
            "lifestyle": self.lifestyle,
            "priority": self.priority,
            "work_area": self.work_area,
            "work_area_source": self.work_area_source,
            "priorities": self.priorities,
            "destination_id": self.destination_id,
            "off_topic": self.off_topic,
            "score_difference": self.score_difference,
            "rent_filter": self.rent_filter,
            "is_followup": self.is_followup,
            "weak_end": self.weak_end,
            "summary": self.summary,
            "excluded": [r.name for r in self.excluded],
            "bhk": self.bhk,
            "unresolved": self.unresolved,
            "start": self.start,
            "clarify": self.clarify,
        }


@dataclass
class Turn:
    """Conversation state carried between turns (echoed by the client)."""

    localities: list[str] = field(default_factory=list)
    intent: str | None = None
    attributes: list[str] = field(default_factory=list)
    budget_min: float | None = None
    budget_max: float | None = None
    budget_qualitative: bool = False
    lifestyle: str | None = None
    priority: str | None = None
    # Workplace for the engine's work-area bonus; without it a follow-up
    # could not reproduce the recommendation it refers to.
    work_area: str | None = None
    # Attributes asked about while these localities were under discussion,
    # so "give me the final comparison" can cover all of them.
    discussed: list[str] = field(default_factory=list)
    # Consecutive follow-up turns on these localities (see MAX_FOLLOWUP_TURNS).
    turns: int = 0
    # The last ranked list shown (engine or ranking results). "The first one"
    # and "the top two" refer to it even after the subject narrows to one.
    ranked: list[str] = field(default_factory=list)
    # Where ``ranked`` came from: "engine" (a recommendation) or "ranking" (a
    # stored-score / feature ranking). "Why is it first?" explains that order.
    ranked_source: str | None = None
    # Engine results already shown for the current constraints.
    shown: int = 0
    excluded: list[str] = field(default_factory=list)
    bhk: int | None = None
    # The questionnaire's request (v3): up to two priorities and the destination the
    # user typed or picked. The id is re-resolved by the server, never trusted.
    priorities: list[str] = field(default_factory=list)
    destination_id: str | None = None
    destination_text: str | None = None


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _contains(text: str, phrase: str) -> bool:
    return re.search(r"(?<![a-z0-9])" + re.escape(phrase) + r"(?![a-z0-9])", text) is not None


def _matches_any(text: str, phrases: tuple[str, ...]) -> bool:
    return any(_contains(text, p) for p in phrases)


def _place_phrase(phrase: str) -> str:
    """The place name at the start of a captured phrase: "manyata tech park under 25k" -> "manyata tech park"."""
    words = []
    for w in phrase.split():
        if w in _PHRASE_STOP or any(c.isdigit() for c in w):
            break
        words.append(w)
    if words and words[0] in ("the", "a", "an"):
        words = words[1:]
    return " ".join(words[:5])


# ---------------------------------------------------------------------------
# Parser
# ---------------------------------------------------------------------------


class QueryParser:
    def __init__(self, gazetteer: Gazetteer, work_clusters: dict[str, list[str]] | None = None):
        self.gazetteer = gazetteer
        self.work_clusters = work_clusters or {}

    # ---- stage: entity + constraint extraction --------------------------
    def extract(self, text: str) -> ParsedQuery:
        norm = normalize(text)
        lowered = text.lower()
        pq = ParsedQuery(text=text, normalized=norm)

        found = self.gazetteer.find(text)
        work_ref = self._extract_work_area(norm, pq, found)
        pq.clear_bhk_hint = bool(_CLEAR_BHK_RE.search(norm))
        excluded, included = self._exclusions(norm, found)
        pq.excluded = [m.ref for m in excluded]
        pq.included = [m.ref for m in included]
        skip = {id(m) for m in excluded + included}
        pq.localities = [m.ref for m in found.scored if m.ref != work_ref and id(m) not in skip]
        if pq.localities:
            pq.locality_source = "explicit"
        pq.registry_only = found.registry_only

        # "Manyata Tech Park" names a workplace; it is not a question about parks.
        attr_text = _WORKPLACE_PARK_RE.sub(" ", norm)
        pq.attributes = [a for a, words in SUPPORTED_ATTRIBUTES.items() if _matches_any(attr_text, words)]
        # "rent per sq ft" asks for rent_per_sqft only, not every rent statistic.
        if "rent_per_sqft" in pq.attributes and "rent" in pq.attributes:
            rest = re.sub(r"\brents? per (sq ?ft|sq|square (foot|feet)|sqft)\b", " ", norm)
            if not _matches_any(rest, SUPPORTED_ATTRIBUTES["rent"]):
                pq.attributes.remove("rent")
        for words, members in ATTRIBUTE_GROUPS.values():
            if _matches_any(norm, words):
                pq.attributes += [m for m in members if m not in pq.attributes]
        # "walk me through the score" asks for an explanation, not about walkability;
        # a "security deposit" is not a safety question.
        topics = re.sub(r"\bwalk (?:me|us|you) through\b", " ", norm).replace("security deposit", "deposit")
        pq.unsupported = [a for a, words in UNSUPPORTED_ATTRIBUTES.items() if _matches_any(topics, words)]
        if not pq.unsupported and not pq.attributes and found.scored:
            # "Is there good scuba diving in Koramangala?": a topic NIVAAS has no data for is
            # said to be unavailable instead of being answered with a general profile.
            m = _TOPIC_QUESTION_RE.search(norm)
            topic = (m.group("t") or m.group("t2")).strip() if m else ""
            if topic and topic.split()[-1] not in _HOUSING_WORDS:
                pq.unsupported.append(topic)
        pq.weak_end = bool(_WEAK_END_RE.search(norm))
        pq.summary = bool(_SUMMARY_RE.search(norm))

        pq.budget_min, pq.budget_max = extract_budget(lowered)
        pq.bhk = extract_bhk(lowered)
        # "a 2BHK" is a requirement; only a question about the BHK mix asks for home_mix.
        if pq.bhk and "home_mix" in pq.attributes and not _matches_any(
                re.sub(r"\bbhk\b", " ", norm), SUPPORTED_ATTRIBUTES["home_mix"]):
            pq.attributes.remove("home_mix")
        pq.budget_qualitative = _matches_any(lowered, QUALITATIVE_BUDGET) or bool(_QUAL_BUDGET_RE.search(norm))
        if (pq.budget_max or pq.budget_qualitative) and "rent" not in pq.attributes:
            pq.attributes.insert(0, "rent")

        for name, words in LIFESTYLES.items():
            if _matches_any(norm, words):
                pq.lifestyle = name
                break
        if pq.lifestyle is None:
            life_text = re.sub(r"\bsingle (?:bed(?:room)?s?|bhk|room)\b", " ", norm)
            for name, words in UNMAPPED_LIFESTYLES.items():
                if _matches_any(life_text, words):
                    pq.unresolved.append(("lifestyle", name))
                    break
        # "amenity availability" is about amenities, not listing choices.
        priority_text = _AMENITY_AVAILABILITY_RE.sub(r"\1", norm)
        for name, words in PRIORITIES.items():
            if _matches_any(priority_text, words):
                pq.priority = name
                break
        if pq.priority is None and (pq.budget_qualitative or pq.budget_max):
            pq.priority = "affordable"

        if re.search(r"\b(cheapest|lowest|least|fewest|quietest|calmest)\b", norm):
            pq.ranking_direction = "asc"
        elif re.search(r"\b(highest|most|best|top|busiest|largest|maximum|better|more)\b", norm):
            pq.ranking_direction = "desc"
        m = _TOP_N_RE.search(norm)
        if m:
            pq.top_n = max(1, min(int(m.group(1)), 10))
        if re.search(r"\bwhy\b", norm) and len(pq.localities) >= 2:
            if re.search(r"\b(higher|above|better|ahead|over|more)\b", norm):
                pq.claimed_higher = pq.localities[0].name
            elif re.search(r"\b(lower|below|worse|behind|less)\b", norm):
                pq.claimed_higher = pq.localities[1].name

        pq.off_topic = bool(_OFF_TOPIC_RE.search(norm))
        pq.score_difference = bool(_SCORE_DIFF_RE.search(norm))
        pq.freshness = bool(_FRESHNESS_RE.search(norm))
        pq.reliability = bool(_RELIABILITY_RE.search(norm))
        pq.city_rent = bool(_CITY_RENT_RE.search(norm))
        pq.rent_filter = bool(
            "rent" in pq.attributes and (pq.budget_max or pq.budget_min) and not pq.localities
            and _LIST_RE.search(norm) and not _ADVICE_RE.search(norm)
            and not (pq.lifestyle or pq.work_area))
        pq.include_small = pq.rent_filter and bool(_INCLUDE_SMALL_RE.search(norm))
        return pq

    def _extract_work_area(self, norm: str, pq: ParsedQuery, found) -> LocalityRef | None:
        """Workplace or "near X" constraint. Returns the locality it names, which is
        then a constraint of the question rather than its subject. A phrase that
        names neither a work-area group nor a locality is recorded in
        ``pq.unresolved`` so the answer can say it was not applied."""
        source = "work"
        m = _WORK_RE.search(norm)
        if not m and _PLACE_REQUEST_RE.search(norm):
            m, source = _NEAR_RE.search(norm), "near"
        if not m:
            return None
        phrase = normalize(next(g for g in m.groups() if g))
        ref = self._resolve_work_phrase(phrase, pq, source, found)
        if ref is None and pq.work_area is None:
            place = _place_phrase(phrase)
            if place and place not in _GENERIC_PLACES and not _matches_any(
                    _WORKPLACE_PARK_RE.sub(" ", place), tuple(w for ws in SUPPORTED_ATTRIBUTES.values() for w in ws)):
                pq.unresolved.append(("work area", place))
        return ref

    def _resolve_work_phrase(self, phrase: str, pq: ParsedQuery, source: str, found) -> LocalityRef | None:
        for key, members in self.work_clusters.items():
            key_words = key.replace("_", " ")
            if phrase.startswith(key_words) or any(phrase.startswith(normalize(x)) for x in members):
                pq.work_area, pq.work_area_source = key_words, source
                break
        for match in found.scored:
            if phrase.startswith(match.surface):
                if pq.work_area is None:
                    pq.work_area, pq.work_area_source = match.ref.name, source
                return match.ref
        # A curated workplace landmark ("Manyata Tech Park"): after cluster and locality names.
        landmark = find_landmark(phrase, prefix=True) if pq.work_area is None else None
        if landmark:
            pq.work_area, pq.work_area_source = landmark.canonical, source
            # "Wipro Electronic City": the locality inside the landmark's name is part of the workplace.
            for match in found.scored:
                if any(f" {match.surface} " in f" {a} " for a in landmark.aliases):
                    return match.ref
        return None

    @staticmethod
    def _exclusions(norm: str, found) -> tuple[list, list]:
        """Matches the user excluded ("not X", "except X and Y") or re-included ("include X again")."""
        tokens = norm.split()
        excluded, included = [], []
        prev_end, prev_kind = 0, None
        scored = list(found.scored)
        for i, match in enumerate(scored):
            gap = tokens[prev_end:match.position]
            gap_text = " ".join(gap)
            end = match.position + len(match.surface.split())
            after = " ".join(tokens[end:scored[i + 1].position if i + 1 < len(scored) else len(tokens)])
            if (_EXCLUDE_CUE_RE.search(gap_text) or _EXCLUDE_AFTER_RE.search(after)
                    or (_EXCLUDE_AROUND_RE[0].search(gap_text) and _EXCLUDE_AROUND_RE[1].search(after))):
                kind = "exclude"
            elif _INCLUDE_CUE_RE.search(gap_text):
                kind = "include"
            elif prev_kind and all(t in _LIST_GLUE for t in gap):
                kind = prev_kind  # "except A and B"
            else:
                kind = None
            if kind == "exclude":
                excluded.append(match)
            elif kind == "include":
                included.append(match)
            prev_end, prev_kind = match.position + len(match.surface.split()), kind
        return excluded, included

    def _refs(self, names: list[str]) -> list[LocalityRef]:
        refs = [r for r in (self.gazetteer.resolve_name(n) for n in names) if r]
        return list(dict.fromkeys(refs))

    def trusted_state(self, state: Turn | None) -> Turn | None:
        """Client-echoed state with every constraint checked against known values.

        Lifestyle and priority must be values the engine understands, and a work
        area must be a work-area group or a known locality; anything else is
        dropped rather than passed to the engine or echoed into an answer.
        """
        if state is None:
            return None
        lifestyle = _ENGINE_LIFESTYLES.get((state.lifestyle or "").strip().lower())
        priority = (state.priority or "").strip().lower()
        work = (state.work_area or "").strip().lower().replace("_", " ")
        known_work = bool(work) and (
            work.replace(" ", "_") in self.work_clusters
            or any(work == m.lower() for members in self.work_clusters.values() for m in members)
            or find_landmark(work) is not None
            or self.gazetteer.resolve_name(work) is not None)
        bhk = state.bhk if isinstance(state.bhk, int) and 1 <= state.bhk <= 10 else None
        shown = state.shown if isinstance(state.shown, int) and 0 <= state.shown <= MAX_SHOWN else 0
        # Names are re-resolved: unknown strings never reach the engine, an answer or a planner prompt.
        priorities = list(dict.fromkeys(p for p in (state.priorities or []) if p in _MULTI_PRIORITIES))[:2]
        dest_id = state.destination_id if state.destination_id and _DESTINATION_ID_RE.match(state.destination_id) else None
        dest_text = (state.destination_text or "").strip()[:120] or None
        return replace(state, lifestyle=lifestyle, priority=priority if priority in _ENGINE_PRIORITIES else None,
                       priorities=priorities, destination_id=dest_id, destination_text=dest_text,
                       localities=[r.name for r in self._refs(state.localities or [])][:5],
                       ranked=[r.name for r in self._refs(state.ranked or [])][:5],
                       work_area=work if known_work else None,
                       excluded=[r.name for r in self._refs(state.excluded or [])][:10], bhk=bhk, shown=shown,
                       ranked_source=state.ranked_source if state.ranked_source in _RANKED_SOURCES else None)

    # ---- stage: intent classification ------------------------------------
    def classify(self, pq: ParsedQuery, n_context_localities: int = 0) -> None:
        t = pq.normalized
        n_loc = len(pq.localities) or n_context_localities
        words = set(t.split())

        def set_intent(intent: str, reason: str) -> None:
            pq.intent, pq.intent_reason = intent, reason

        if not t:
            return set_intent("unknown", "empty")
        if (words <= GREETINGS or t in GREETINGS or is_greeting(t)) and not pq.localities:
            return set_intent("greeting", "greeting words only")
        # Weather, news, sports...: answered as off-topic even when a place is named,
        # unless the question also asks about something NIVAAS has data for.
        if pq.off_topic and not (set(pq.attributes) - {"score"}) and not pq.budget_max:
            return set_intent("out_of_scope", "off-topic question")
        if pq.clarify:
            return set_intent("clarification", pq.clarify)
        if pq.score_difference:
            return set_intent("methodology", "NIVAAS score vs match score")
        if pq.localities and _LOCALITY_DATA_RE.search(t):
            return set_intent("data_coverage", "asks what data NIVAAS has for a locality")
        if pq.more_results:
            return set_intent("recommendation", "more results from the same recommendation")
        if pq.rent_filter:
            return set_intent("rent_filter", "localities filtered by average rent")
        if pq.registry_only and not pq.localities and not n_context_localities:
            return set_intent("locality_overview", "registry-only locality (no data)")
        if _HELP_RE.search(t) and not pq.localities and not re.search(r"\bcoverage\b", t):
            return set_intent("help", "capability question")
        if _COVERAGE_RE.search(t):
            return set_intent("data_coverage", "asks what data is missing")
        if pq.continues_ranking and not pq.localities:
            return set_intent("ranking", "follow-up to a ranking")
        if pq.city_rent and not pq.localities and not self._own_constraints(pq):
            return set_intent("city_rent", "city-wide rent statistic")
        if _METHOD_RE.search(t) and not re.search(r"\bwhy\b", t) and len(pq.localities) == 0:
            return set_intent("methodology", "how-is-it-computed question")
        if (_METHOD_PROCESS_RE.search(t) and not re.search(r"\bwhy\b", t) and len(pq.localities) == 0
                and not self._own_constraints(pq)):
            return set_intent("methodology", "how-recommendations-are-made question")
        if _PROVENANCE_RE.search(t) and not pq.localities:
            return set_intent("methodology", "data provenance question")
        if pq.freshness and not pq.localities and not self._own_constraints(pq):
            return set_intent("methodology", "data freshness question")
        if re.search(r"\bwhy\b", t) and re.search(r"\b(rank|ranked|ranking|higher|lower|top|first|above|below|better|"
                                                r"recommended|score|number one|no 1|1st|put|placed|winner|lead|leads)\b", t):
            return set_intent("ranking_explanation", "why + ranking words")
        if n_loc >= 2 and pq.summary:
            return set_intent("comparison", "recap of the localities discussed")
        if n_loc >= 2 and (
            re.search(r"\b(compare|comparison|vs|versus|difference|differ|between|better|which one|which of|cheaper|or)\b", t)
            or len(pq.localities) >= 2
        ):
            return set_intent("comparison", "two or more localities")
        if re.search(r"\b(compare|comparison|vs|versus)\b", t):
            return set_intent("comparison", "compare keyword")
        wants_list = _SEEKS_PLACE_RE.search(t) or _SUPERLATIVE_RE.search(t)
        if len(pq.localities) == 0 and wants_list:
            if _SUPERLATIVE_RE.search(t) and not (pq.lifestyle or pq.budget_max or pq.work_area):
                return set_intent("ranking", "superlative over one attribute")
            no_constraints = not (pq.lifestyle or pq.budget_max or pq.budget_qualitative or pq.work_area)
            if no_constraints and any(a in ACCESS_ATTRIBUTES for a in pq.attributes):
                return set_intent("ranking", "ranking on accessibility attribute")
            if pq.unsupported and no_constraints:
                return set_intent("ranking", "ranking on attribute")
            return set_intent("recommendation", "asks for suitable localities")
        if len(pq.localities) == 0 and (pq.budget_max or pq.budget_qualitative or pq.lifestyle or pq.work_area
                                        or pq.bhk or pq.excluded or pq.included or pq.unresolved):
            return set_intent("recommendation", "constraints without a locality")
        if n_loc >= 1:
            return set_intent("locality_overview", "single locality")
        if pq.unsupported:
            return set_intent("ranking", "unsupported attribute without locality")
        return set_intent("out_of_scope", "no locality, attribute or constraint recognised")

    # ---- stage: follow-up resolution + rewriting -------------------------
    def _context_free(self, pq: ParsedQuery) -> bool:
        """Questions that start a new topic and must not inherit localities."""
        t = pq.normalized
        words = set(t.split())
        if (words and words <= GREETINGS) or t in GREETINGS or is_greeting(t):
            return True
        if pq.off_topic or pq.score_difference or pq.rent_filter:
            return True
        if _LOCALITY_DATA_RE.search(t) and (pq.localities or PRONOUNS.search(t)):
            return False  # "what data do you have for this locality?" needs the locality
        if _HELP_RE.search(t) or _METHOD_RE.search(t) or _PROVENANCE_RE.search(t) or pq.freshness or pq.city_rent:
            return True
        if _METHOD_PROCESS_RE.search(t) and not self._own_constraints(pq):
            return True
        if _COVERAGE_RE.search(t) and not PRONOUNS.search(t):
            return True
        return bool(CITYWIDE.search(t)) and not PRONOUNS.search(t)

    @classmethod
    def _own_constraints(cls, pq: ParsedQuery) -> bool:
        """Constraints the user stated in this turn (inherited exclusions or BHK do not count)."""
        return cls._adds_constraints(pq) if pq.stated_constraints is None else pq.stated_constraints

    @staticmethod
    def _adds_constraints(pq: ParsedQuery) -> bool:
        return bool(pq.lifestyle or pq.budget_max or pq.budget_min or pq.budget_qualitative or pq.work_area
                    or pq.bhk or pq.excluded or pq.included or pq.unresolved or pq.clear_bhk_hint)

    @staticmethod
    def _is_elliptical(pq: ParsedQuery) -> bool:
        """Short questions that name an attribute but no subject ("and rent?")."""
        return (
            len(pq.normalized.split()) <= 6
            and not pq.localities
            and bool(pq.attributes or pq.unsupported)
        )

    def resolve_context(
        self,
        pq: ParsedQuery,
        state: Turn | None,
        page_locality: str = "",
        compare_names: list[str] | None = None,
    ) -> None:
        """Fill in localities/constraints from conversation state or page context.

        Precedence: explicit mention > conversation state > page context.
        """
        state = self.trusted_state(state)
        t = pq.normalized
        stated_priority, stated_work = pq.priority, pq.work_area
        pq.stated_constraints = self._adds_constraints(pq)
        # "make it a 2BHK": "it" is the search being edited, not a locality.
        pronoun = bool(PRONOUNS.search(_EDIT_PRONOUN_RE.sub(" ", t)))
        opener = bool(FOLLOWUP_OPENERS.search(t))
        new_exclusions = bool(pq.excluded or pq.included)
        # A new or cleared size requirement is a new search (from #1), never a page of the last one.
        bhk_changed = False
        if state:
            # Exclusions stay active until the user lifts them; BHK until changed or cleared.
            lifted = set(pq.included)
            pq.excluded = [r for r in dict.fromkeys(self._refs(state.excluded) + pq.excluded) if r not in lifted]
            clears_bhk = bool(_CLEAR_BHK_RE.search(t) or pq.clear_bhk_hint)
            bhk_changed = (pq.bhk is not None and pq.bhk != state.bhk) or bool(state.bhk and clears_bhk)
            if pq.bhk is None and state.bhk and not clears_bhk:
                pq.bhk = state.bhk

        # "Are they the same?" right after a score explanation asks about the two scores.
        if (state and state.intent in ("methodology", "ranking_explanation") and not pq.localities
                and _SAME_OR_DIFFERENT_RE.search(t) and len(t.split()) <= 8 and not pq.attributes[1:]):
            pq.score_difference, pq.is_followup = True, True
            return
        # "include the low-sample ones" after a rent filter: same filter, full list.
        if state and state.intent == "rent_filter" and not pq.localities and _INCLUDE_SMALL_RE.search(t):
            pq.rent_filter = pq.include_small = pq.is_followup = True
            if pq.budget_max is None and pq.budget_min is None:
                pq.budget_min, pq.budget_max = state.budget_min, state.budget_max
            if "rent" not in pq.attributes:
                pq.attributes.insert(0, "rent")
            return

        context_free = self._context_free(pq)
        elliptical = self._is_elliptical(pq)
        prev_recommendation = bool(state and state.intent == "recommendation")
        # The last ranked list came from the engine, even if the subject has since
        # narrowed to one of its results ("tell me more about the first one").
        engine_context = prev_recommendation or bool(state and state.ranked_source == "engine" and state.ranked)
        pq.after_recommendation = prev_recommendation
        # "what about for a family?" after a recommendation = re-run the
        # recommendation with merged constraints, not a locality follow-up.
        constraint_followup = (engine_context and (self._adds_constraints(pq) or new_exclusions)
                               and not pronoun and not pq.localities)

        expired = bool(state and state.turns >= MAX_FOLLOWUP_TURNS and not pronoun)
        state_names = state.localities if state and not expired else []
        state_refs = [r for r in (self.gazetteer.resolve_name(n) for n in state_names) if r]
        ranked_names = state.ranked if state and not expired else []
        ranked_refs = [r for r in (self.gazetteer.resolve_name(n) for n in ranked_names) if r]
        # After a city-wide ranking, "what about parks?" asks for another
        # ranking, not a comparison of the five localities just listed.
        # "How is the rent score calculated?" names an attribute too, but
        # starts a methodology question and must not continue the ranking.
        asks_method = bool(_HELP_RE.search(t) or _METHOD_RE.search(t) or _PROVENANCE_RE.search(t)
                           or _METHOD_PROCESS_RE.search(t) or pq.freshness)
        ranking_followup = bool(state and state.intent == "ranking" and elliptical and not pronoun
                                and not asks_method and not self._adds_constraints(pq))
        compare_refs = [r for r in (self.gazetteer.resolve_name(n) for n in (compare_names or [])[:5]) if r]
        page_ref = self.gazetteer.resolve_name(page_locality) if page_locality else None

        if ranking_followup:
            pq.is_followup = True
            pq.continues_ranking = True
            return
        # "show me something else": the next results of the same recommendation. Only a
        # pure request pages on; one that changes a ranking input is a new search from #1.
        if engine_context and not pq.localities and (_MORE_RESULTS_RE.search(t) or pq.more_results_hint):
            pq.more_results = True
            changes_ranking = bool(pq.budget_max or pq.budget_min or pq.budget_qualitative or pq.lifestyle
                                   or pq.work_area or new_exclusions)
            if not changes_ranking:
                # Words like "options" must not switch the priority of the search being paged or edited.
                pq.priority = state.priority
                if not bhk_changed:  # a size edit re-runs the same search from #1
                    pq.start = min(state.shown or len(state.ranked), MAX_SHOWN)
                    pq.attributes = []
            constraint_followup = True
        # "drop Whitefield" while comparing three localities: compare the rest.
        if (new_exclusions and not pq.localities and state and state.intent == "comparison"
                and not engine_context):
            rest = [r for r in state_refs if r not in pq.excluded]
            if len(rest) >= 2:
                pq.localities, pq.locality_source, pq.is_followup = rest, "state", True
        if pq.summary and state_refs and not pq.localities:
            pq.localities, pq.locality_source, pq.is_followup = state_refs, "state", True
            pq.attributes = list(dict.fromkeys(pq.attributes + [a for a in state.discussed
                                                                 if a in SUPPORTED_ATTRIBUTES]))
        # "compare it with BTM Layout" / "how does it compare with BTM Layout?":
        # one named locality, compared with the single locality in context.
        if len(pq.localities) == 1 and _COMPARE_WITH_RE.search(t) and not context_free:
            anchor, source = None, None
            if len(state_refs) == 1:
                anchor, source = state_refs[0], "state"
            elif page_ref:
                anchor, source = page_ref, "page"
            if anchor and anchor != pq.localities[0]:
                pq.localities = [anchor, pq.localities[0]]
                pq.locality_source = source
                pq.is_followup = source == "state"
        if not pq.localities and not context_free and not constraint_followup:
            # Every ordinal named, in the order the user wrote them ("the second ... above the third").
            found_ordinals = sorted((m.start(), idx) for word, idx in ORDINALS.items()
                                    for m in re.finditer(rf"\b{re.escape(word)}\b", t))
            ordinals = list(dict.fromkeys(idx for _, idx in found_ordinals))
            count_ref = _COUNT_REF_RE.search(t)
            set_ref = None if count_ref else _SET_REF_RE.search(t)
            if count_ref:
                ordinals = []  # "the last two" is a count, not the ordinal "last"
            n = _COUNT_WORDS.get(count_ref.group(2), 2) if count_ref else 1
            from_end = bool(count_ref and count_ref.group(1) in ("last", "bottom", "final"))
            need = max([n] + [i + 1 if i >= 0 else -i for i in ordinals])
            # "the latter / the former" point at the pair under discussion.
            pair_words = re.search(r"\b(latter|former)\b", t)
            # Positional references point at the last ranked list when there is one,
            # otherwise at the list that is long enough ("the top two" of the page's matches).
            pools = ([(state_refs, True)] if pair_words and len(state_refs) == 2 else []) + [
                (ranked_refs, True), (state_refs, True), (compare_refs, False)]
            pool, in_state = next(((p, s) for p, s in pools if len(p) >= need),
                                  (ranked_refs or state_refs or compare_refs, bool(ranked_refs or state_refs)))
            if set_ref:
                # "compare the two": a set of exactly that size must be in context; otherwise ask.
                size = 2 if set_ref.group(0) == "both" else _COUNT_WORDS.get(set_ref.group(1), 2)
                sized = [(p, s) for p, s in ((state_refs, True), (compare_refs, False), (ranked_refs, True))
                         if len(p) == size]
                if sized:
                    pq.localities = sized[0][0]
                    pq.locality_source = "state" if sized[0][1] else "compare_context"
                    pq.is_followup = sized[0][1]
                elif state_refs or ranked_refs or compare_refs:
                    pq.clarify = f"which {size} localities"
                    pq.clarify_options = [r.name for r in (ranked_refs or state_refs or compare_refs)]
                    pq.is_followup = True
                    return
            elif count_ref and pool:
                pq.localities = pool[-n:] if from_end else pool[:n]
                pq.locality_source = "state" if in_state else "compare_context"
                pq.is_followup = in_state
            elif ordinals and pool and need <= len(pool):
                pq.localities = [pool[i] for i in ordinals]
                pq.locality_source = "state" if in_state else "compare_context"
                pq.is_followup = in_state
            elif (compare_refs and len(compare_refs) >= 2 and len(state_refs) < 2
                  and (_PLURAL_PRONOUN.search(t) or re.search(r"\b(which of|compare)\b", t))):
                # "compare these" on a page that shows several localities
                pq.localities, pq.locality_source = compare_refs, "compare_context"
            elif len(state_refs) >= 2 and _SINGULAR_REF_RE.search(t) and not ordinals:
                # "that locality" while several are under discussion: ask rather than guess.
                pq.clarify = "which locality"
                pq.clarify_options = [r.name for r in state_refs]
                pq.is_followup = True
                return
            elif state_refs and (pronoun or elliptical or (opener and (pq.attributes or pq.unsupported))):
                pq.localities, pq.locality_source = state_refs, "state"
                pq.is_followup = True
            elif compare_refs and re.search(r"\b(these|them|both|which of|which one|compare)\b", t):
                pq.localities, pq.locality_source = compare_refs, "compare_context"
            elif page_ref and (pronoun or elliptical or bool(pq.attributes or pq.unsupported)):
                pq.localities, pq.locality_source = [page_ref], "page"

        # "Why is Mahadevapura ranked top?" right after a recommendation refers to
        # that recommendation, so it needs the same engine inputs. So does "why is it
        # first?" after a detour into one of its results ("tell me more about the first one").
        why = bool(re.search(r"\bwhy\b", t))
        ranked_names = set(state.ranked) if state else set()
        why_after_recommendation = why and (prev_recommendation or (
            engine_context and bool(pq.localities) and all(r.name in ranked_names for r in pq.localities)))
        if why_after_recommendation:
            pq.after_recommendation = True
        # Carry constraints forward on follow-ups.
        if state and not context_free and (pq.is_followup or opener or constraint_followup or elliptical
                                           or why_after_recommendation):
            pq.is_followup = True
            if pq.budget_max is None and pq.budget_min is None and not pq.budget_qualitative:
                pq.budget_min, pq.budget_max = state.budget_min, state.budget_max
                pq.budget_qualitative = state.budget_qualitative
            pq.lifestyle = pq.lifestyle or state.lifestyle
            if not pq.work_area and state.work_area:
                pq.work_area, pq.work_area_source = state.work_area, "state"
            if pq.priority is None:
                pq.priority = state.priority
            # The questionnaire's two priorities and destination hold until the user states
            # a priority or a work area of their own, which replaces them.
            if stated_priority is None and state.priorities:
                pq.priorities = list(state.priorities)
            if stated_work is None and (state.destination_id or state.destination_text):
                pq.destination_id, pq.destination_text = state.destination_id, state.destination_text
            # "tell me more about the first one" asks for the full profile, not the
            # previous turn's topic.
            if not pq.attributes and not pq.unsupported and state.attributes and not _MORE_ABOUT_RE.search(t):
                pq.attributes = [a for a in state.attributes if a in SUPPORTED_ATTRIBUTES]

    def rewrite(self, pq: ParsedQuery) -> str:
        """Build a standalone, explicit restatement of the (possibly elliptical) query."""
        parts: list[str] = [pq.intent.replace("_", " ")]
        if pq.localities:
            parts.append("localities=" + ", ".join(r.name for r in pq.localities))
        if pq.attributes:
            parts.append("about=" + ", ".join(pq.attributes))
        if pq.unsupported:
            parts.append("unsupported=" + ", ".join(pq.unsupported))
        if pq.budget_min or pq.budget_max:
            parts.append(f"budget={int(pq.budget_min or 0)}-{int(pq.budget_max) if pq.budget_max else 'any'}")
        elif pq.budget_qualitative:
            parts.append("budget=limited (no amount given)")
        if pq.lifestyle:
            parts.append(f"lifestyle={pq.lifestyle}")
        if pq.priority:
            parts.append(f"priority={pq.priority}")
        if pq.work_area:
            parts.append(f"work_area={pq.work_area}")
        if pq.bhk:
            parts.append(f"bhk={pq.bhk} (evidence only)")
        if pq.excluded:
            parts.append("excluded=" + ", ".join(r.name for r in pq.excluded))
        if pq.start:
            parts.append(f"results_after={pq.start}")
        if pq.unresolved:
            parts.append("not_applied=" + ", ".join(f"{k}:{v}" for k, v in pq.unresolved))
        pq.rewritten = "; ".join(parts)
        return pq.rewritten

    def parse(
        self,
        text: str,
        state: Turn | None = None,
        page_locality: str = "",
        compare_names: list[str] | None = None,
    ) -> ParsedQuery:
        pq = self.extract(text)
        self.resolve_context(pq, state, page_locality, compare_names)
        self.classify(pq)
        self.rewrite(pq)
        return pq

    def next_state(self, pq: ParsedQuery, previous: Turn | None) -> Turn:
        keep_prev = previous or Turn()
        localities = [r.name for r in pq.localities][:5] or keep_prev.localities
        same_subject = bool(previous) and localities == keep_prev.localities
        followed = same_subject and pq.locality_source == "state"
        discussed = list(dict.fromkeys((keep_prev.discussed if same_subject else []) + pq.attributes))
        return Turn(
            localities=localities,
            intent=pq.intent,
            attributes=(pq.attributes or keep_prev.attributes)[:12],
            budget_min=pq.budget_min,
            budget_max=pq.budget_max,
            budget_qualitative=pq.budget_qualitative,
            lifestyle=pq.lifestyle,
            priority=pq.priority,
            work_area=pq.work_area,
            discussed=discussed[:12],
            turns=keep_prev.turns + 1 if followed else 0,
            ranked=keep_prev.ranked if pq.is_followup else [],
            ranked_source=keep_prev.ranked_source if pq.is_followup else None,
            shown=keep_prev.shown if pq.is_followup else 0,
            excluded=[r.name for r in pq.excluded][:10],
            bhk=pq.bhk,
            priorities=pq.priorities[:2],
            destination_id=pq.destination_id,
            destination_text=pq.destination_text,
        )
