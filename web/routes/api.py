"""Histórico de alterações do editor 3D (linha do tempo de versões), guardado no MongoDB.

O upload e a listagem de ontologias ficam na camada de governança (routes/governance.py); aqui só
a linha do tempo que o editor grava a cada alteração e restaura ao abrir.
"""
from flask import Blueprint, current_app, jsonify, request

import extensions
from services.auth import require_permission
from services.database import save_ontology_history

api_bp = Blueprint('api', __name__, url_prefix='/api')

SNAPSHOT_SECTIONS = ("classes", "objProps", "dataProps", "individuals")


@api_bp.get('/ontologies/history')
def get_ontology_history():
    collection = extensions.mongo_client[current_app.config['MONGO_DB']]["ontology_history"]
    latest = collection.find_one({}, {"base_iri": 1}, sort=[("created_at", -1)])
    if not latest:
        return jsonify({"base_iri": None, "history": []})

    history = collection.find(
        {"base_iri": latest["base_iri"]},
        {"_id": 0, "version": 1, "parent_version": 1, "label": 1, "created_at": 1, "snapshot": 1},
    ).sort("version", 1)
    return jsonify({
        "base_iri": latest["base_iri"],
        "history": [{**entry, "created_at": entry["created_at"].isoformat()} for entry in history],
    })


@api_bp.post('/ontologies/history')
@require_permission("registrar_versao_editor")
def add_ontology_history():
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
        or any(not isinstance(snapshot.get(key), dict) for key in SNAPSHOT_SECTIONS)
        or (
            parent_version is not None
            and (isinstance(parent_version, bool) or not isinstance(parent_version, int) or parent_version < 1)
        )
    ):
        return jsonify({"error": "Dados de versão inválidos"}), 400

    try:
        version, created_at = save_ontology_history(
            current_app.config['MONGO_DB'], base_iri.strip(), label.strip(), snapshot, parent_version,
        )
    except Exception:
        current_app.logger.exception("Erro ao salvar versão da ontologia")
        return jsonify({"error": "Falha ao salvar versão da ontologia"}), 500

    return jsonify({"version": version, "created_at": created_at.isoformat()}), 201
