"""Notificações entre os papéis da governança.

Cada passagem de bola gera um aviso para quem precisa agir: nova solicitação (Especialista),
aguardando validação (Engenheiro), ajustes solicitados (Especialista), aprovada / rejeitada
(quem pediu e quem ajustou), pacote pronto para publicar (Engenheiro), publicada etc.

As funções `for_*` recebem o cursor da transação que muda o status: a notificação existe se,
e somente se, a mudança foi gravada. Quem executou a ação e o ator automatizado (Agente LLM)
nunca recebem a própria notificação.
"""
from services import db
from services.auth import BUILDER_ROLE, ROLES, VALIDATOR_ROLE

BODY_LIMIT = 400


def _role_users(cur, role):
    cur.execute("SELECT id FROM users WHERE role = %s AND active", (role,))
    return [r["id"] for r in cur.fetchall()]


def _proposal(cur, proposal_id):
    cur.execute(
        "SELECT p.id, p.title, p.status, p.requester_id, p.assignee_id, p.decided_by, o.name AS ontology "
        "FROM proposals p JOIN ontologies o ON o.id = p.ontology_id WHERE p.id = %s",
        (proposal_id,))
    return cur.fetchone()


def _name(cur, user_id):
    cur.execute("SELECT display_name FROM users WHERE id = %s", (user_id,))
    row = cur.fetchone()
    return row["display_name"] if row else "Alguém"


def _send(cur, recipients, kind, title, body, proposal_id=None, actor_id=None):
    ids = sorted({r for r in recipients if r and r != actor_id})
    if not ids:
        return 0
    body = (body or "").strip()
    if len(body) > BODY_LIMIT:
        body = body[:BODY_LIMIT - 1] + "…"
    cur.execute(
        "INSERT INTO notifications (user_id, proposal_id, kind, title, body, actor_id) "
        "SELECT id, %s, %s, %s, %s, %s FROM users WHERE id = ANY(%s) AND active AND role <> 'agente'",
        (proposal_id, kind, title, body, actor_id, ids))
    return cur.rowcount


def for_proposal_event(cur, proposal_id, actor_id, action, from_status, to_status, note=None):
    """Notifica quem precisa agir depois de uma ação no fluxo da proposta."""
    p = _proposal(cur, proposal_id)
    if not p:
        return 0
    ref = f"#{p['id']} — {p['title']}"
    actor = _name(cur, actor_id)
    builder, validator = ROLES[BUILDER_ROLE], ROLES[VALIDATOR_ROLE]
    involved = [p["requester_id"], p["assignee_id"]]
    detail = f": {note}" if note else "."

    def send(recipients, kind, title, body):
        return _send(cur, recipients, kind, title, body, proposal_id, actor_id)

    if action == "criada":
        return send(_role_users(cur, BUILDER_ROLE), "nova_solicitacao", f"Nova solicitação {ref}",
                    f"{actor} registrou uma solicitação em {p['ontology']}. Aguardando análise do {builder}.")
    if action == "iniciar_analise":
        return send([p["requester_id"]], "em_analise", f"Solicitação em análise {ref}",
                    f"{actor} assumiu a solicitação e está fazendo os ajustes.")
    if action == "submeter":
        if to_status == "em_validacao":
            return send(_role_users(cur, VALIDATOR_ROLE), "aguardando_validacao", f"Aguardando validação {ref}",
                        f"{actor} submeteu os ajustes e a verificação automática passou. "
                        f"Revise e aprove, rejeite ou solicite ajustes.")
        return 0  # inconsistente: quem submeteu vê o resultado na hora
    if action == "reverificacao":
        # Correção de triplas feita pelo Engenheiro durante a validação
        if to_status == "em_validacao":
            return send([p["assignee_id"]], "triplas_corrigidas", f"Triplas corrigidas {ref}",
                        f"{actor} corrigiu triplas durante a validação; a verificação automática passou.")
        return send([p["assignee_id"]], "inconsistente", f"Correção deixou a proposta inconsistente {ref}",
                    f"Depois da correção de {actor}, a verificação automática apontou problemas{detail}")
    if action == "solicitar_ajustes":
        return send([p["assignee_id"]], "ajustes_solicitados", f"Ajustes solicitados {ref}",
                    f"{actor} pediu ajustes{detail}")
    if action == "aprovar":
        return send(involved, "aprovada", f"Solicitação aprovada {ref}",
                    f"{actor} aprovou. O agente de publicação está preparando o pacote da nova versão.")
    if action == "rejeitar":
        return send(involved, "rejeitada", f"Solicitação rejeitada {ref}", f"{actor} rejeitou{detail}")
    if action == "preparacao_pronta":
        return send(_role_users(cur, VALIDATOR_ROLE), "pronta_para_publicar", f"Pronta para publicar {ref}",
                    f"{note or 'O pacote de publicação está pronto.'} Revise as notas e publique.")
    if action == "preparacao_falhou":
        return send(_role_users(cur, VALIDATOR_ROLE), "preparacao_falhou", f"Falha na preparação {ref}",
                    note or "O agente não conseguiu preparar o pacote de publicação.")
    if action == "publicar":
        return send(involved + [p["decided_by"]], "publicada", f"Nova versão publicada {ref}",
                    f"{actor} publicou{detail}")
    return 0  # salvar_copia, correcao_validador (seguida da reverificação), rebase...


def for_comment(cur, proposal_id, author_id, body):
    """Comentário: avisa os participantes da proposta e quem já comentou."""
    p = _proposal(cur, proposal_id)
    if not p:
        return 0
    cur.execute("SELECT DISTINCT author_id FROM proposal_comments WHERE proposal_id = %s", (proposal_id,))
    recipients = [p["requester_id"], p["assignee_id"], p["decided_by"]] + [r["author_id"] for r in cur.fetchall()]
    # Quem vai agir na etapa atual também acompanha a conversa
    if p["status"] == "pendente":
        recipients += _role_users(cur, BUILDER_ROLE)
    elif p["status"] in ("em_validacao", "aprovada"):
        recipients += _role_users(cur, VALIDATOR_ROLE)
    return _send(cur, recipients, "comentario", f"Novo comentário em #{p['id']} — {p['title']}",
                 f"{_name(cur, author_id)}: {body}", proposal_id, author_id)


def for_ingestion(cur, requester_id, agent_id, proposal_id=None, candidates=0, error=None):
    """Resultado da ingestão do Agente LLM para quem a disparou."""
    if error:
        return _send(cur, [requester_id], "ingestao_falhou", "Agente LLM: ingestão falhou", error,
                     None, agent_id)
    if proposal_id:
        return _send(cur, [requester_id], "candidatos_gerados", f"Agente LLM gerou a solicitação #{proposal_id}",
                     f"{candidates} tripla(s) candidata(s) aguardando a análise do {ROLES[BUILDER_ROLE]}.",
                     proposal_id, agent_id)
    return _send(cur, [requester_id], "candidatos_gerados", "Agente LLM: nenhum candidato novo",
                 "Todos os candidatos já existiam na ontologia ou foram filtrados.", None, agent_id)


# ---------------------------------------------------------------------------
# Leitura (API)
# ---------------------------------------------------------------------------
def list_for(user_id, limit=30):
    items = db.fetch_all(
        "SELECT n.id, n.proposal_id, n.kind, n.title, n.body, n.created_at, n.read_at, "
        "u.display_name AS actor_name, p.status AS proposal_status "
        "FROM notifications n LEFT JOIN users u ON u.id = n.actor_id "
        "LEFT JOIN proposals p ON p.id = n.proposal_id "
        "WHERE n.user_id = %s ORDER BY n.created_at DESC, n.id DESC LIMIT %s",
        (user_id, limit))
    unread = db.fetch_one("SELECT count(*) AS n FROM notifications WHERE user_id = %s AND read_at IS NULL",
                          (user_id,))["n"]
    return {"unread": unread, "items": items}


def mark_read(user_id, notification_id=None):
    """Marca uma notificação (ou todas, sem id) do próprio usuário como lida."""
    if notification_id is None:
        sql, params = "UPDATE notifications SET read_at = now() WHERE user_id = %s AND read_at IS NULL", (user_id,)
    else:
        sql = "UPDATE notifications SET read_at = now() WHERE user_id = %s AND id = %s AND read_at IS NULL"
        params = (user_id, notification_id)
    with db.transaction() as cur:
        cur.execute(sql, params)
        return cur.rowcount
