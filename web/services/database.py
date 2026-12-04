from datetime import datetime, timezone

from rdflib import OWL
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

import extensions


def save_to_mongo(mongo_db_name, filename, raw_content, base_iri, parsed):
    db = extensions.mongo_client[mongo_db_name]
    coll = db["ontology_snapshots"]
    result = coll.insert_one({
        "filename": filename,
        "base_iri": base_iri,
        "class_count": len(parsed["classes"]),
        "ind_count": len(parsed["individuals"]),
        "prop_count": len(parsed["obj_props"]) + len(parsed["data_props"]),
        "extras": {
            "obj_props": len(parsed["obj_props"]),
            "data_props": len(parsed["data_props"]),
        },
        "uploaded_at": datetime.now(timezone.utc),
        "raw_owl": raw_content,
        "parsed": parsed,
    })
    return str(result.inserted_id)


def save_ontology_history(mongo_db_name, base_iri, label, snapshot, parent_version=None):
    db = extensions.mongo_client[mongo_db_name]
    counters = db["ontology_history_counters"]

    try:
        counter = counters.find_one_and_update(
            {"_id": base_iri},
            {"$inc": {"version": 1}},
            upsert=True,
            return_document=ReturnDocument.AFTER,
        )
    except DuplicateKeyError:
        counter = counters.find_one_and_update(
            {"_id": base_iri},
            {"$inc": {"version": 1}},
            return_document=ReturnDocument.AFTER,
        )

    created_at = datetime.now(timezone.utc)
    version = counter["version"]
    db["ontology_history"].insert_one({
        "base_iri": base_iri,
        "version": version,
        "parent_version": parent_version,
        "label": label,
        "created_at": created_at,
        "snapshot": snapshot,
    })
    return version, created_at


def save_to_neo4j(parsed, base_iri):
    with extensions.neo4j_driver.session() as session:
        # Classes
        session.run(
            "UNWIND $rows AS row MERGE (c:Class {uri: row.uri}) SET c.label = row.label, c.comment = row.comment, c.ontology = $iri",
            rows=parsed["classes"], iri=base_iri
        )
        # Subclasses
        subclass_rows = [{"child": c["uri"], "parent": p} for c in parsed["classes"] for p in c["parents"]]
        session.run(
            "UNWIND $rows AS row MATCH (child:Class {uri: row.child}) MERGE (parent:Class {uri: row.parent}) MERGE (child)-[:SUBCLASS_OF]->(parent)",
            rows=subclass_rows
        )
        # Object Properties
        for op in parsed["obj_props"]:
            if op["domain"] and op["range"]:
                session.run(
                    "MATCH (d:Class {uri: $domain}) MATCH (r:Class {uri: $range}) MERGE (d)-[rel:RELATION {name: $name}]->(r) SET rel.label = $label",
                    domain=op["domain"], range=op["range"],
                    name=op["uri"].split("#")[-1].split("/")[-1], label=op["label"]
                )
        # Indivíduos
        session.run(
            "UNWIND $rows AS row MERGE (i:Individual {uri: row.uri}) SET i.label = row.label, i.ontology = $iri",
            rows=parsed["individuals"], iri=base_iri
        )
        # Tipos
        type_rows = [{"ind": ind["uri"], "type": t} for ind in parsed["individuals"] for t in ind["types"] if t != str(OWL.NamedIndividual)]
        if type_rows:
            session.run(
                "UNWIND $rows AS row MATCH (i:Individual {uri: row.ind}) MERGE (t:Class {uri: row.type}) MERGE (i)-[:TYPE_OF]->(t)",
                rows=type_rows
            )