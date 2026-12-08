"""Ciclo de vida das propostas de alteração (PocGov seções 3 e 4.4).

Divisão de papéis (orientação do prof. Frank): o Especialista de Domínio faz os ajustes
(constrói a cópia de trabalho) e o Engenheiro de Conhecimento aprova. A aprovação gera o
evento `proposta.aprovada`, consumido pelo agente LLM que prepara a publicação; depois disso
o Engenheiro publica.

Funções puras: recebem o usuário (dict com id/role) e a proposta (dict) e dizem se a ação
é permitida e por quê. As rotas só executam o que `check` libera.
"""
from datetime import datetime, timedelta, timezone

from services.auth import BUILDER_ROLE, ROLES, VALIDATOR_ROLE, has_permission

STATUSES = {
    "pendente": "Pendente",
    "em_analise": "Em análise",
    "inconsistente": "Inconsistente",
    "em_validacao": "Em validação",
    "aguardando_ajustes": "Aguardando ajustes",
    "aprovada": "Aprovada",
    "rejeitada": "Rejeitada",
    "publicada": "Publicada",
}
FINAL_STATUSES = {"rejeitada", "publicada"}
BUILDER_EDIT_STATUSES = {"em_analise", "inconsistente", "aguardando_ajustes"}

BUILDER_LABEL = ROLES[BUILDER_ROLE]
VALIDATOR_LABEL = ROLES[VALIDATOR_ROLE]

ACTIONS = {
    "iniciar_analise": "Iniciar análise",
    "salvar_copia": "Salvar cópia de trabalho",
    "submeter": "Submeter à verificação automática",
    "solicitar_ajustes": "Solicitar ajustes",
    "aprovar": "Aprovar",
    "rejeitar": "Rejeitar",
    "reprocessar_preparacao": "Pedir nova preparação ao agente",
    "publicar": "Publicar nova versão",
    "comentar": "Comentar",
}

_ACTION_PERMISSION = {
    "iniciar_analise": "analisar_proposta",
    "salvar_copia": "corrigir_triplas",
    "submeter": "submeter_verificacao",
    "solicitar_ajustes": "validar_alteracao",
    "aprovar": "validar_alteracao",
    "rejeitar": "validar_alteracao",
    "reprocessar_preparacao": "publicar_versao",
    "publicar": "publicar_versao",
    "comentar": "comentar",
}


STALE_PREPARATION = timedelta(minutes=5)


def _is_assignee(user, p):
    return p.get("assignee_id") == user["id"]


def _stale(requested_at):
    """Preparação parada há muito tempo (ex.: serviço de agentes caiu no meio do trabalho)."""
    try:
        started = datetime.fromisoformat(requested_at)
    except (TypeError, ValueError):
        return True
    return datetime.now(timezone.utc) - started > STALE_PREPARATION


def package_ready(p):
    """O pacote preparado pelo agente vale para a cópia aprovada (mesmo commit)?"""
    pkg = p.get("publication_package") or {}
    return pkg.get("status") == "pronta" and pkg.get("working_commit") == p.get("working_commit")


def check(action, user, p):
    """Retorna (permitido: bool, motivo: str)."""
    if not user:
        return False, "Faça login."
    status = p["status"]
    perm = _ACTION_PERMISSION.get(action)
    if perm is None:
        return False, "Ação desconhecida."
    if not has_permission(user, perm):
        return False, "Seu papel não permite esta ação."

    if action == "comentar":
        return True, ""

    if action == "iniciar_analise":
        if status != "pendente":
            return False, "Só solicitações pendentes podem entrar em análise."
        return True, ""

    if action == "salvar_copia":
        if user["role"] == BUILDER_ROLE:
            if not _is_assignee(user, p):
                return False, f"Só o {BUILDER_LABEL} responsável pela análise edita a cópia de trabalho."
            if status not in BUILDER_EDIT_STATUSES:
                return False, "A cópia de trabalho só pode ser editada em análise, inconsistente ou aguardando ajustes."
            return True, ""
        if user["role"] == VALIDATOR_ROLE:
            if status != "em_validacao":
                return False, f"O {VALIDATOR_LABEL} corrige triplas apenas durante a validação."
            return True, ""
        return False, "Seu papel não permite editar a cópia de trabalho."

    if action == "submeter":
        if not _is_assignee(user, p):
            return False, f"Só o {BUILDER_LABEL} responsável submete a proposta."
        if status not in BUILDER_EDIT_STATUSES:
            return False, "A proposta não está em uma etapa de edição."
        if not p.get("working_copy"):
            return False, "Salve a cópia de trabalho antes de submeter."
        return True, ""

    if action == "solicitar_ajustes":
        if status != "em_validacao":
            return False, "Só propostas em validação podem ser devolvidas para ajustes."
        return True, ""

    if action == "aprovar":
        if status != "em_validacao":
            return False, "Só propostas em validação podem ser aprovadas."
        # Separação de responsabilidades: quem escreveu as triplas (o responsável pelos ajustes) não as aprova.
        # Quem só abriu a solicitação pode aprovar: o Engenheiro que carregou a evolução valida e aplica.
        if user["id"] == p.get("assignee_id"):
            return False, "Quem fez os ajustes nas triplas não aprova a própria alteração."
        report = p.get("check_report") or {}
        if not report.get("ok") or report.get("working_commit") != p.get("working_commit"):
            return False, "A versão atual da cópia de trabalho não passou pela verificação automática."
        return True, ""

    if action == "rejeitar":
        if status in FINAL_STATUSES or status == "aprovada":
            return False, "Esta proposta já foi decidida."
        return True, ""

    if action == "reprocessar_preparacao":
        if status != "aprovada":
            return False, "Só propostas aprovadas são preparadas para publicação."
        pkg = p.get("publication_package") or {}
        if pkg.get("status") == "preparando" and not _stale(pkg.get("requested_at")):
            return False, "O agente já está preparando a publicação."
        return True, ""

    if action == "publicar":
        if status != "aprovada":
            return False, "A publicação só é permitida para alterações com status Aprovada."
        if not package_ready(p):
            pkg_status = (p.get("publication_package") or {}).get("status")
            if pkg_status == "preparando":
                return False, "Aguardando o agente LLM preparar o pacote de publicação."
            if pkg_status in ("erro", "bloqueada"):
                return False, "A preparação do agente não foi concluída; veja o pacote de publicação."
            return False, "O pacote de publicação ainda não foi preparado pelo agente."
        return True, ""

    return False, "Ação desconhecida."


def available_actions(user, p):
    return [a for a in ACTIONS if check(a, user, p)[0]]
