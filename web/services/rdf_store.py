"""Ontologia completa no Neo4j: todas as triplas RDF, sem perda, para o editor carregar direto do grafo.

A projeção semântica (services/database.py: :Class, SUBCLASS_OF, RELATION) é boa para navegar no
Neo4j Browser, mas não guarda restrições, metadados FAIR, atributos etc. Aqui cada tripla vira um
relacionamento, e a ontologia é remontada a partir do grafo:

    (:RdfNode:RdfResource {key: <IRI>, uri})                    recursos com IRI (compartilhados)
    (:RdfNode:RdfBNode    {key: "_:<grafo>#<id>", graph})        nós anônimos (restrições, listas)
    (:RdfLiteral          {graph, value, lang, datatype})       literais (um nó por tripla)
    (s)-[:TRIPLE {graph: <IRI da ontologia>, p: <predicado>}]->(o)
    (:OntologyGraph {iri, version, triples, prefixes, loaded_at}) metadados da carga
"""
import warnings
from datetime import datetime, timezone

from rdflib import BNode, Graph, Literal, URIRef

import extensions


class Neo4jGraphMissing(LookupError):
    """A ontologia ainda não foi carregada no Neo4j."""


def _bnode_key(graph_iri, bnode):
    return f"_:{graph_iri}#{bnode}"


def graph_rows(g, graph_iri):
    """Converte um rdflib.Graph nas linhas gravadas no Neo4j (função pura, testável sem banco)."""
    resources, bnodes, links, literals = set(), set(), [], []

    def node_key(term):
        if isinstance(term, BNode):
            key = _bnode_key(graph_iri, term)
            bnodes.add(key)
            return key
        resources.add(str(term))
        return str(term)

    for s, p, o in g:
        sk = node_key(s)
        if isinstance(o, Literal):
            literals.append({"s": sk, "p": str(p), "value": str(o), "lang": o.language,
                             "datatype": str(o.datatype) if o.datatype else None})
        else:
            links.append({"s": sk, "p": str(p), "o": node_key(o)})
    used = " ".join(resources | {r["p"] for r in links} | {r["p"] for r in literals}
                    | {r["datatype"] for r in literals if r["datatype"]})
    prefixes = sorted(f"{prefix}|{ns}" for prefix, ns in g.namespaces() if prefix and str(ns) in used)
    return {"resources": sorted(resources), "bnodes": sorted(bnodes), "links": links,
            "literals": literals, "prefixes": prefixes}


def graph_from_rows(rows, prefixes=()):
    """Remonta o rdflib.Graph a partir das triplas lidas do Neo4j (função pura)."""
    g = Graph()
    for entry in prefixes:
        prefix, _, ns = entry.partition("|")
        g.bind(prefix, ns, override=True)
    bnodes = {}

    def term(key, is_bnode):
        if is_bnode:
            return bnodes.setdefault(key, BNode())
        return URIRef(key)

    for r in rows:
        s = term(r["s"], r["s_bnode"])
        if r["literal"]:
            o = Literal(r["value"], lang=r["lang"] or None,
                        datatype=URIRef(r["datatype"]) if r["datatype"] and not r["lang"] else None)
        else:
            o = term(r["o"], r["o_bnode"])
        g.add((s, URIRef(r["p"]), o))
    return g


def ensure_schema():
    extensions.neo4j_driver.execute_query(
        "CREATE CONSTRAINT rdf_node_key IF NOT EXISTS FOR (n:RdfNode) REQUIRE n.key IS UNIQUE")
    extensions.neo4j_driver.execute_query(
        "CREATE CONSTRAINT ontology_graph_iri IF NOT EXISTS FOR (o:OntologyGraph) REQUIRE o.iri IS UNIQUE")
    extensions.neo4j_driver.execute_query(
        "CREATE INDEX rdf_triple_graph IF NOT EXISTS FOR ()-[t:TRIPLE]-() ON (t.graph)")
    extensions.neo4j_driver.execute_query(
        "CREATE INDEX rdf_literal_graph IF NOT EXISTS FOR (l:RdfLiteral) ON (l.graph)")


def _delete_graph(tx, graph_iri):
    tx.run("MATCH ()-[t:TRIPLE {graph: $g}]->() DELETE t", g=graph_iri)
    tx.run("MATCH (n:RdfBNode {graph: $g}) DETACH DELETE n", g=graph_iri)
    tx.run("MATCH (l:RdfLiteral {graph: $g}) DETACH DELETE l", g=graph_iri)
    tx.run("MATCH (r:RdfResource) WHERE NOT (r)-[:TRIPLE]-() DELETE r")
    tx.run("MATCH (o:OntologyGraph {iri: $g}) DELETE o", g=graph_iri)


def write_triples(tx, raw_content, graph_iri, version):
    """Substitui as triplas da ontologia pelo conteúdo informado (na transação recebida)."""
    g = Graph()
    g.parse(data=raw_content, format="xml")
    rows = graph_rows(g, graph_iri)
    _delete_graph(tx, graph_iri)
    tx.run("UNWIND $keys AS k MERGE (n:RdfNode:RdfResource {key: k}) SET n.uri = k", keys=rows["resources"])
    tx.run("UNWIND $keys AS k CREATE (:RdfNode:RdfBNode {key: k, graph: $g})", keys=rows["bnodes"], g=graph_iri)
    tx.run("UNWIND $rows AS r MATCH (s:RdfNode {key: r.s}) MATCH (o:RdfNode {key: r.o}) "
           "CREATE (s)-[:TRIPLE {graph: $g, p: r.p}]->(o)", rows=rows["links"], g=graph_iri)
    tx.run("UNWIND $rows AS r MATCH (s:RdfNode {key: r.s}) "
           "CREATE (s)-[:TRIPLE {graph: $g, p: r.p}]->"
           "(:RdfLiteral {graph: $g, value: r.value, lang: r.lang, datatype: r.datatype})",
           rows=rows["literals"], g=graph_iri)
    tx.run("CREATE (:OntologyGraph {iri: $g, version: $v, triples: $n, prefixes: $px, loaded_at: datetime()})",
           g=graph_iri, v=version, n=len(g), px=rows["prefixes"])
    return len(g)


def graph_info(graph_iri):
    with extensions.neo4j_driver.session() as session:
        rec = session.run("MATCH (o:OntologyGraph {iri: $g}) RETURN o.version AS version, o.triples AS triples, "
                          "o.prefixes AS prefixes, toString(o.loaded_at) AS loaded_at", g=graph_iri).single()
    return rec.data() if rec else None


def load_from_neo4j(graph_iri):
    """Lê todas as triplas da ontologia no Neo4j e devolve (RDF/XML, metadados da carga)."""
    with extensions.neo4j_driver.session() as session:
        def read(tx):
            meta = tx.run("MATCH (o:OntologyGraph {iri: $g}) RETURN o.version AS version, o.triples AS triples, "
                          "o.prefixes AS prefixes, toString(o.loaded_at) AS loaded_at", g=graph_iri).single()
            if not meta:
                return None, []
            rows = tx.run(
                "MATCH (s:RdfNode)-[t:TRIPLE {graph: $g}]->(o) "
                "RETURN s.key AS s, s:RdfBNode AS s_bnode, t.p AS p, o:RdfLiteral AS literal, "
                "o.key AS o, o:RdfBNode AS o_bnode, o.value AS value, o.lang AS lang, o.datatype AS datatype",
                g=graph_iri).data()
            return meta.data(), rows
        meta, rows = session.execute_read(read)
    if meta is None:
        raise Neo4jGraphMissing(graph_iri)
    g = graph_from_rows(rows, meta.get("prefixes") or ())
    meta = {k: v for k, v in meta.items() if k != "prefixes"}
    meta["triples_read"] = len(g)
    meta["read_at"] = datetime.now(timezone.utc).isoformat()
    with warnings.catch_warnings():
        # O pretty-xml avisa sobre listas RDF (owl:unionOf) mesmo quando as serializa sem perda (testado)
        warnings.simplefilter("ignore", UserWarning)
        return g.serialize(format="pretty-xml"), meta
