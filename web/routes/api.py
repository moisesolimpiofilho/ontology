import os
from flask import Blueprint, request, jsonify, current_app
from bson import ObjectId
from services.parser import extract_ontology_data
from services.database import save_to_mongo, save_to_neo4j, save_ontology_history

import extensions

api_bp = Blueprint('api', __name__)

@api_bp.route('/upload-owl', methods=['POST'])
def upload_owl():
    if "file" not in request.files:
        return jsonify({"error": "Nenhum arquivo enviado"}), 400

    file = request.files["file"]
    if file.filename == "" or not file.filename.lower().endswith(('.owl', '.rdf', '.xml', '.rdfs')):
        return jsonify({"error": "Arquivo inválido ou formato não suportado"}), 400

    try:
        raw = file.read().decode("utf-8", errors="replace")
        
        # 1. Parse
        base_iri, parsed = extract_ontology_data(raw)

        # 2. Salvar nos Bancos
        mongo_id = save_to_mongo(
            current_app.config['MONGO_DB'], file.filename, raw, base_iri, parsed
        )
        save_to_neo4j(parsed, base_iri)

        # 3. Salvar arquivo físico (opcional)
        save_path = os.path.join(current_app.config['UPLOAD_FOLDER'], file.filename)
        with open(save_path, "w", encoding="utf-8") as f:
            f.write(raw)

        return jsonify({
            "message": "Ontologia processada e salva no MongoDB e Neo4j",
            "mongo_id": mongo_id,
            "classes": len(parsed["classes"]),
            "individuals": len(parsed["individuals"]),
            "path": save_path,
        }), 200

    except Exception as e:
        current_app.logger.exception("Erro ao processar ontologia")
        return jsonify({"error": f"Falha ao processar: {str(e)}"}), 500


@api_bp.route('/ontologies')
def list_ontologies():
    collection = extensions.mongo_client[current_app.config['MONGO_DB']]["ontology_snapshots"]
    uploads = collection.find(
        {},
        {
            "filename": 1,
            "base_iri": 1,
            "class_count": 1,
            "ind_count": 1,
            "prop_count": 1,
            "uploaded_at": 1,
            "parsed.classes": 1,
            "parsed.individuals": 1,
            "parsed.obj_props": 1,
            "parsed.data_props": 1,
        },
    ).sort("uploaded_at", -1).limit(50)
    return jsonify([
        {
            "id": str(upload["_id"]),
            "filename": upload.get("filename"),
            "base_iri": upload.get("base_iri"),
            "classes": upload.get(
                "class_count", len(upload.get("parsed", {}).get("classes", []))
            ),
            "individuals": upload.get(
                "ind_count", len(upload.get("parsed", {}).get("individuals", []))
            ),
            "properties": upload.get(
                "prop_count",
                len(upload.get("parsed", {}).get("obj_props", []))
                + len(upload.get("parsed", {}).get("data_props", [])),
            ),
            "uploaded_at": upload["uploaded_at"].isoformat() if upload.get("uploaded_at") else None,
        }
        for upload in uploads
    ])


@api_bp.route('/ontologies/history', methods=['GET', 'POST'])
def ontology_history():
    collection = extensions.mongo_client[current_app.config['MONGO_DB']]["ontology_history"]

    if request.method == 'GET':
        latest = collection.find_one(
            {},
            {"base_iri": 1},
            sort=[("created_at", -1)],
        )
        if not latest:
            return jsonify({"base_iri": None, "history": []})

        history = collection.find(
            {"base_iri": latest["base_iri"]},
            {"_id": 0, "version": 1, "parent_version": 1, "label": 1, "created_at": 1, "snapshot": 1},
        ).sort("version", 1)
        return jsonify({
            "base_iri": latest["base_iri"],
            "history": [
                {
                    **entry,
                    "created_at": entry["created_at"].isoformat(),
                }
                for entry in history
            ],
        })

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Corpo JSON inválido"}), 400

    base_iri = data.get("base_iri")
    label = data.get("label")
    snapshot = data.get("snapshot")
    parent_version = data.get("parent_version")
    if (
        not isinstance(base_iri, str)
        or not base_iri.strip()
        or not isinstance(label, str)
        or not label.strip()
        or not isinstance(snapshot, dict)
        or snapshot.get("iri") != base_iri.strip()
        or any(not isinstance(snapshot.get(key), dict) for key in ("classes", "objProps", "dataProps", "individuals"))
        or (
            parent_version is not None
            and (isinstance(parent_version, bool) or not isinstance(parent_version, int) or parent_version < 1)
        )
    ):
        return jsonify({"error": "Dados de versão inválidos"}), 400

    try:
        version, created_at = save_ontology_history(
            current_app.config['MONGO_DB'],
            base_iri.strip(),
            label.strip(),
            snapshot,
            parent_version,
        )
    except Exception:
        current_app.logger.exception("Erro ao salvar versão da ontologia")
        return jsonify({"error": "Falha ao salvar versão da ontologia"}), 500

    return jsonify({
        "version": version,
        "created_at": created_at.isoformat(),
    }), 201


@api_bp.route('/ontologies/<mongo_id>/graph')
def get_ontology_graph(mongo_id):
    if not ObjectId.is_valid(mongo_id):
        return jsonify({"error": "Ontologia não encontrada"}), 404

    collection = extensions.mongo_client[current_app.config['MONGO_DB']]["ontology_snapshots"]
    upload = collection.find_one({"_id": ObjectId(mongo_id)})
    if not upload:
        return jsonify({"error": "Ontologia não encontrada"}), 404

    base_iri = upload.get("base_iri")
    if not base_iri and upload.get("raw_owl"):
        base_iri, _ = extract_ontology_data(upload["raw_owl"])

    if not base_iri:
        return jsonify({"error": "Ontologia não encontrada"}), 404

    with extensions.neo4j_driver.session() as session:
        edges = [dict(rec) for rec in session.run("MATCH (c:Class {ontology: $iri})-[r]->(m) RETURN c.uri AS src, type(r) AS rel, m.uri AS dst LIMIT 500", iri=base_iri)]
        nodes = [dict(rec) for rec in session.run("MATCH (c:Class {ontology: $iri}) RETURN c.uri AS uri, c.label AS label", iri=base_iri)]

    return jsonify({"nodes": nodes, "edges": edges})