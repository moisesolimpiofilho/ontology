"""Ida e volta das triplas entre rdflib e o formato gravado no Neo4j (sem banco)."""
import os

import pytest

from rdflib import Graph
from rdflib.compare import isomorphic

from conftest import BASE_OWL
from services.rdf_store import graph_from_rows, graph_rows

WMS = os.path.join(os.path.dirname(__file__), "..", "..", "exemplos", "armazemV0.owl")


def _neo4j_rows(rows):
    """Simula o que a consulta de leitura devolve a partir das linhas gravadas."""
    out = [{"s": r["s"], "s_bnode": r["s"].startswith("_:"), "p": r["p"], "literal": False,
            "o": r["o"], "o_bnode": r["o"].startswith("_:"), "value": None, "lang": None, "datatype": None}
           for r in rows["links"]]
    out += [{"s": r["s"], "s_bnode": r["s"].startswith("_:"), "p": r["p"], "literal": True, "o": None,
             "o_bnode": False, "value": r["value"], "lang": r["lang"], "datatype": r["datatype"]}
            for r in rows["literals"]]
    return out


def _roundtrip(text):
    g = Graph().parse(data=text, format="xml")
    rows = graph_rows(g, "http://example.org/teste")
    back = graph_from_rows(_neo4j_rows(rows), rows["prefixes"])
    return g, back


def test_roundtrip_keeps_every_triple_including_blank_nodes():
    g, back = _roundtrip(BASE_OWL)
    assert len(back) == len(g)
    assert isomorphic(g, back)


def test_roundtrip_serializes_to_parseable_rdfxml():
    g, back = _roundtrip(BASE_OWL)
    again = Graph().parse(data=back.serialize(format="pretty-xml"), format="xml")
    assert isomorphic(g, again)


def test_wms_ontology_roundtrip():
    if not os.path.exists(WMS):
        pytest.skip("exemplos/armazemV0.owl fora do container")
    with open(WMS, encoding="utf-8") as f:
        g, back = _roundtrip(f.read())
    assert len(g) > 100
    assert isomorphic(g, back)


def test_blank_node_keys_are_scoped_by_ontology():
    g = Graph().parse(data=BASE_OWL, format="xml")
    a = graph_rows(g, "http://a")["bnodes"]
    b = graph_rows(g, "http://b")["bnodes"]
    assert a and not set(a) & set(b)
