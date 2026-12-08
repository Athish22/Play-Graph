"""Forward-chaining reasoner: SPARQL CONSTRUCT rules applied until nothing new appears.

The rules in queries/rules/ are the subset of OWL 2 RL the core ontology needs
(prp-spo1, prp-inv, prp-symp, prp-trp, prp-dom, prp-rng, cax-sco) plus two
rules over the core vocabulary. The OWL rules are also what makes any knowledge
base usable: its mapping says "ex:likes rdfs:subPropertyOf core:positive", and
prp-spo1 copies every ex:likes fact into core:positive. tests/test_reasoning.py checks the result against the full
OWL-RL closure computed by the `owlrl` library, which is ~100x slower.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from rdflib import Graph
from rdflib.plugins.sparql import prepareQuery
from rdflib.plugins.sparql.sparql import Query

from .namespaces import PREFIXES

RULES_DIR = Path(__file__).parent / "queries" / "rules"


@dataclass(frozen=True)
class Rule:
    name: str
    text: str
    query: Query  # parsed once: parsing costs more than running these small rules

    @property
    def recursive(self) -> bool:
        return "prp-trp" in self.name


@dataclass
class ReasoningReport:
    rounds: int = 0
    added_by_rule: dict[str, int] = field(default_factory=dict)

    @property
    def total(self) -> int:
        return sum(self.added_by_rule.values())


def load_rules(rules_dir: Path = RULES_DIR) -> list[Rule]:
    rules = []
    for p in sorted(rules_dir.glob("*.rq")):
        text = PREFIXES + p.read_text(encoding="utf-8")
        rules.append(Rule(p.stem, text, prepareQuery(text)))
    return rules


def materialize_for_user(
    schema: Graph, user_triples: Graph, game_triples: Graph, rules: list[Rule] | None = None
) -> Graph:
    """Incremental reasoning after a user event.

    A user's derived facts depend only on the ontology axioms, the
    user's own triples and the games they engaged with. All rules are monotonic
    and events only add triples, so reasoning over that small slice and adding
    the result is equivalent to re-running everything, at a fraction of the cost.
    """
    scope = Graph()
    for g in (schema, user_triples, game_triples):
        for t in g:
            scope.add(t)
    inferred, _ = materialize(scope, rules)
    return inferred


class ReasoningLimit(RuntimeError):
    """The closure grew past the allowed size (e.g. an uploaded transitive property over a huge graph)."""


def materialize(asserted: Graph, rules: list[Rule] | None = None, max_rounds: int = 20,
                max_inferred: int | None = None) -> tuple[Graph, ReasoningReport]:
    """Return (inferred, report). `inferred` holds only triples that were not asserted."""
    rules = rules if rules is not None else load_rules()
    work = Graph()
    for t in asserted:
        work.add(t)
    inferred = Graph()
    report = ReasoningReport(added_by_rule={r.name: 0 for r in rules})

    for round_no in range(1, max_rounds + 1):
        new_this_round = 0
        for rule in rules:
            while True:
                fresh = [t for t in work.query(rule.query) if t not in work]
                for triple in fresh:
                    work.add(triple)
                    inferred.add(triple)
                report.added_by_rule[rule.name] += len(fresh)
                if max_inferred is not None and len(inferred) > max_inferred:
                    raise ReasoningLimit(f"reasoning produced more than {max_inferred:,} new facts; "
                                         "the knowledge base is too large for this server")
                new_this_round += len(fresh)
                # a recursive rule (transitivity) is saturated on the spot,
                # which saves whole extra rounds over every other rule
                if not fresh or not rule.recursive:
                    break
        report.rounds = round_no
        if new_this_round == 0:
            break
    else:
        raise RuntimeError(f"reasoning did not reach a fixpoint in {max_rounds} rounds")
    return inferred, report
