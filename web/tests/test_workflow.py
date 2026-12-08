from datetime import datetime, timedelta, timezone

import pytest

from services import workflow
from services.auth import BUILDER_ROLE, PERMISSIONS, VALIDATOR_ROLE, has_permission

# Papéis (orientação do prof. Frank): Especialista ajusta, Engenheiro aprova
ESP = {"id": 2, "role": "especialista"}    # constrói
ESP2 = {"id": 6, "role": "especialista"}
ENG = {"id": 1, "role": "engenheiro"}      # valida e publica
STK = {"id": 3, "role": "stakeholder"}
AGT = {"id": 4, "role": "agente"}


def proposal(**kw):
    base = {"id": 10, "status": "pendente", "requester_id": STK["id"], "assignee_id": None,
            "working_copy": None, "working_commit": None, "check_report": None, "publication_package": None}
    return {**base, **kw}


def test_role_split():
    assert BUILDER_ROLE == "especialista" and VALIDATOR_ROLE == "engenheiro"


@pytest.mark.parametrize("action,allowed", [
    ("consultar_ontologia", {"engenheiro", "especialista", "stakeholder", "agente"}),
    ("gerar_candidatos", {"agente"}),
    ("executar_agente", {"engenheiro"}),
    ("cadastrar_ontologia", {"engenheiro"}),
    ("analisar_proposta", {"especialista"}),
    ("editar_ontologia", {"especialista"}),
    ("submeter_verificacao", {"especialista"}),
    ("corrigir_triplas", {"engenheiro", "especialista"}),
    ("validar_alteracao", {"engenheiro"}),
    ("publicar_versao", {"engenheiro"}),
    ("solicitar_alteracao", {"engenheiro", "especialista", "stakeholder", "agente"}),
    ("comentar", {"engenheiro", "especialista", "stakeholder"}),
    ("consultar_historico", {"engenheiro", "especialista", "stakeholder", "agente"}),
    # Stakeholder só visualiza: não exporta nem altera nada no editor
    ("exportar_ontologia", {"engenheiro", "especialista"}),
    ("registrar_versao_editor", {"engenheiro", "especialista"}),
])
def test_permission_matrix(action, allowed):
    assert set(PERMISSIONS[action]) == allowed
    for user in (ENG, ESP, STK, AGT):
        assert has_permission(user, action) == (user["role"] in allowed)


def test_only_specialist_starts_analysis():
    p = proposal()
    assert workflow.check("iniciar_analise", ESP, p)[0]
    assert not workflow.check("iniciar_analise", ENG, p)[0]
    assert not workflow.check("iniciar_analise", STK, p)[0]


def test_only_assignee_edits_and_submits():
    p = proposal(status="em_analise", assignee_id=ESP["id"], working_copy="<x/>")
    assert workflow.check("salvar_copia", ESP, p)[0]
    assert not workflow.check("salvar_copia", ESP2, p)[0]
    assert workflow.check("submeter", ESP, p)[0]
    assert not workflow.check("submeter", ESP2, p)[0]
    assert not workflow.check("submeter", ENG, p)[0]


def test_submit_requires_working_copy():
    assert not workflow.check("submeter", ESP, proposal(status="em_analise", assignee_id=ESP["id"]))[0]


def test_engineer_corrects_only_during_validation():
    assert workflow.check("salvar_copia", ENG, proposal(status="em_validacao", assignee_id=ESP["id"]))[0]
    assert not workflow.check("salvar_copia", ENG, proposal(status="em_analise", assignee_id=ESP["id"]))[0]


def test_stakeholder_cannot_modify_or_decide():
    p = proposal(status="em_validacao", assignee_id=ESP["id"])
    for action in ("salvar_copia", "submeter", "aprovar", "rejeitar", "solicitar_ajustes", "publicar"):
        assert not workflow.check(action, STK, p)[0]
    assert workflow.check("comentar", STK, p)[0]


def test_agent_cannot_comment_approve_or_publish():
    p = proposal(status="aprovada", assignee_id=ESP["id"])
    for action in ("comentar", "aprovar", "publicar", "salvar_copia"):
        assert not workflow.check(action, AGT, p)[0]


def _validated(**kw):
    return proposal(status="em_validacao", assignee_id=ESP["id"], working_commit="abc",
                    check_report={"ok": True, "working_commit": "abc"}, **kw)


def test_engineer_approves_verified_proposal():
    assert workflow.check("aprovar", ENG, _validated())[0]
    assert not workflow.check("aprovar", ESP, _validated())[0]


def test_requester_can_approve_the_request_he_opened():
    # A separação vale para as triplas: quem só abriu a solicitação pode validar e aplicar
    assert workflow.check("aprovar", ENG, _validated(requester_id=ENG["id"]))[0]


def test_author_of_the_triples_cannot_approve_them():
    ok, reason = workflow.check("aprovar", ENG, {**_validated(), "assignee_id": ENG["id"]})
    assert not ok and "própria" in reason


def test_cannot_approve_unverified_working_copy():
    p = _validated()
    p["working_commit"] = "def"  # correção salva depois da verificação
    assert not workflow.check("aprovar", ENG, p)[0]


def _approved(pkg):
    return proposal(status="aprovada", assignee_id=ESP["id"], working_commit="abc", publication_package=pkg)


def test_publish_waits_for_agent_package():
    now = datetime.now(timezone.utc).isoformat()
    ok, reason = workflow.check("publicar", ENG, _approved({"status": "preparando", "requested_at": now}))
    assert not ok and "agente" in reason
    assert not workflow.check("publicar", ENG, _approved(None))[0]
    assert not workflow.check("publicar", ENG, _approved({"status": "erro"}))[0]
    assert workflow.check("publicar", ENG, _approved({"status": "pronta", "working_commit": "abc"}))[0]


def test_package_must_match_approved_commit():
    assert not workflow.check("publicar", ENG, _approved({"status": "pronta", "working_commit": "old"}))[0]


def test_only_engineer_publishes():
    pkg = {"status": "pronta", "working_commit": "abc"}
    assert not workflow.check("publicar", ESP, _approved(pkg))[0]
    assert not workflow.check("publicar", ENG, proposal(status="em_validacao", publication_package=pkg))[0]


def test_reprocess_preparation():
    recent = datetime.now(timezone.utc).isoformat()
    old = (datetime.now(timezone.utc) - timedelta(minutes=10)).isoformat()
    assert not workflow.check("reprocessar_preparacao", ENG, _approved({"status": "preparando", "requested_at": recent}))[0]
    assert workflow.check("reprocessar_preparacao", ENG, _approved({"status": "preparando", "requested_at": old}))[0]
    assert workflow.check("reprocessar_preparacao", ENG, _approved({"status": "erro"}))[0]
    assert not workflow.check("reprocessar_preparacao", ESP, _approved({"status": "erro"}))[0]


def test_reject_not_after_decision():
    assert workflow.check("rejeitar", ENG, proposal(status="pendente"))[0]
    for status in ("aprovada", "rejeitada", "publicada"):
        assert not workflow.check("rejeitar", ENG, proposal(status=status))[0]
