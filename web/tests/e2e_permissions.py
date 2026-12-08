"""Teste de login e da matriz de permissões da governança, como usuários reais (via API).

Uso (dentro do container):  python tests/e2e_permissions.py
Cada verificação tenta uma ação com um papel e compara com o esperado (liberado ou bloqueado).
Deixa propostas de exemplo em vários status (impressas no fim) para o teste pela interface.
Cria dados reais: ontologia de teste, propostas e contas de teste (especialista2, stakeholders temporários).
"""
import http.client
import http.cookiejar
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

import psycopg2
from werkzeug.security import generate_password_hash

BASE = "http://localhost:5000"
PWD = os.environ.get("SEED_PASSWORD", "ontocube123")
STAMP = str(int(time.time()))
IRI = f"http://example.org/perm{STAMP}"
NS = IRI + "#"


class Client:
    def __init__(self, cookie=None):
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))
        self.cookie = cookie  # cabeçalho Cookie fixo (teste de reaproveitamento de sessão)

    def call(self, method, path, body=None, csrf=True, raw=False):
        req = urllib.request.Request(BASE + path, data=json.dumps(body).encode() if body is not None else None,
                                     method=method)
        req.add_header("Content-Type", "application/json")
        if csrf:
            req.add_header("X-OntoCube", "1")
        if self.cookie:
            req.add_header("Cookie", self.cookie)
        try:
            with self.opener.open(req) as resp:
                text = resp.read().decode()
                self.last_headers = resp.headers
                return resp.status, (text if raw else json.loads(text or "null"))
        except urllib.error.HTTPError as e:
            text = e.read().decode()
            self.last_headers = e.headers
            try:
                return e.code, json.loads(text)
            except json.JSONDecodeError:
                return e.code, text

    def login(self, user, pwd=PWD):
        return self.call("POST", "/api/auth/login", {"username": user, "password": pwd})

    def session_cookie(self):
        return next((f"{c.name}={c.value}" for c in self.jar if c.name == "session"), None)


def raw_get(path, cookie=None):
    """GET sem seguir redirecionamentos: devolve (status, Location)."""
    url = urllib.parse.urlparse(BASE)
    conn = http.client.HTTPConnection(url.hostname, url.port)
    conn.request("GET", path, headers={"Cookie": cookie} if cookie else {})
    resp = conn.getresponse()
    resp.read()
    conn.close()
    return resp.status, resp.getheader("Location") or ""


results = []


def check(group, name, cond, detail=""):
    results.append((group, name, bool(cond)))
    print(("OK   " if cond else "FAIL ") + f"[{group}] {name}" + (f"  -> {detail}" if not cond and detail else ""))


def expect(group, name, status, allowed, body=None):
    """allowed=True: 2xx; allowed=False: 401/403/409 (bloqueado)."""
    ok = (200 <= status < 300) if allowed else status in (401, 403, 409)
    check(group, f"{name}: {'liberado' if allowed else 'bloqueado'} ({status})", ok, body)


def sql(query, params=()):
    with psycopg2.connect(os.environ["PG_DSN"]) as conn, conn.cursor() as cur:
        cur.execute(query, params)
        try:
            return cur.fetchall()
        except psycopg2.ProgrammingError:
            return None


def owl(body):
    return f"""<?xml version="1.0"?>
<rdf:RDF xmlns:owl="http://www.w3.org/2002/07/owl#" xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
  xmlns:rdfs="http://www.w3.org/2000/01/rdf-schema#" xmlns:dcterms="http://purl.org/dc/terms/">
  <owl:Ontology rdf:about="{IRI}"/>
{body}
</rdf:RDF>"""


BASE_CLS = (f'<owl:Class rdf:about="{NS}Pessoa"><rdfs:label>Pessoa</rdfs:label><rdfs:comment>c</rdfs:comment>'
            f'<dcterms:source>s</dcterms:source><dcterms:creator>e</dcterms:creator></owl:Class>')


def fair_class(name):
    return (f'<owl:Class rdf:about="{NS}{name}"><rdfs:subClassOf rdf:resource="{NS}Pessoa"/><rdfs:label>{name}</rdfs:label>'
            f'<rdfs:comment>Def.</rdfs:comment><dcterms:source>Fonte</dcterms:source><dcterms:creator>Esp</dcterms:creator></owl:Class>')


# ===========================================================================
# 1. LOGIN E SESSÃO
# ===========================================================================
G = "login"
anon = Client()
s, _ = anon.call("GET", "/api/auth/me")
check(G, "sem login: /me -> 401", s == 401)
s, loc = raw_get("/")
check(G, "sem login: página inicial redireciona para /login", s in (301, 302, 303) and loc.endswith("/login"), (s, loc))
s, loc = raw_get("/static/index.js")
check(G, "sem login: editor (index.js) não é entregue", s in (301, 302, 303) and loc.endswith("/login"), (s, loc))
s, loc = raw_get("/static/governance.js")
check(G, "sem login: governance.js não é entregue", s in (301, 302, 303) and loc.endswith("/login"), (s, loc))
s, _ = raw_get("/login")
check(G, "sem login: tela de login abre (200)", s == 200, s)
s, _ = raw_get("/static/index.css")
check(G, "sem login: CSS da tela de login abre (200)", s == 200, s)
s, b1 = anon.login("engenheiro", "senha-errada")
check(G, "senha errada -> 401", s == 401, b1)
s, b2 = anon.login("usuario-que-nao-existe", "qualquer")
check(G, "usuário inexistente -> 401 com a MESMA mensagem (não revela quem existe)", s == 401 and b1 == b2, (b1, b2))
s, _ = anon.login("", "")
check(G, "campos vazios -> 401", s == 401)
s, _ = anon.login("agente-llm", "")
check(G, "conta do Agente LLM não faz login", s == 401)
s, _ = anon.login("ENGENHEIRO", PWD)
check(G, "usuário é case-insensitive (ENGENHEIRO)", s == 200)
anon.call("POST", "/api/auth/logout")
s, _ = anon.call("POST", "/api/auth/login", {"username": "engenheiro", "password": PWD}, csrf=False)
check(G, "login sem cabeçalho anti-CSRF -> 403", s == 403)

users = {}
for name, role in (("engenheiro", "engenheiro"), ("especialista", "especialista"), ("stakeholder", "stakeholder")):
    c = Client()
    s, me = c.login(name)
    check(G, f"login {name} -> papel {role}", s == 200 and me["user"]["role"] == role, me)
    users[name] = c
cookie_hdr = users["engenheiro"].last_headers.get("Set-Cookie", "")
check(G, "cookie de sessão HttpOnly", "HttpOnly" in cookie_hdr, cookie_hdr)
check(G, "cookie de sessão SameSite=Lax", "SameSite=Lax" in cookie_hdr, cookie_hdr)

# Logout e reaproveitamento do cookie antigo
tmp = Client()
tmp.login("stakeholder")
old_cookie = tmp.session_cookie()
tmp.call("POST", "/api/auth/logout")
s, _ = tmp.call("GET", "/api/auth/me")
check(G, "após logout, /me -> 401", s == 401)
replay = Client(cookie=old_cookie)
s, me = replay.call("GET", "/api/auth/me")
check(G, "cookie antigo copiado ANTES do logout deixa de valer", s == 401, me)
s, loc = raw_get("/", cookie=old_cookie)
check(G, "cookie antigo não abre a página inicial", s in (301, 302, 303) and loc.endswith("/login"), (s, loc))
s, me = tmp.login("stakeholder")
check(G, "depois do logout, um novo login funciona normalmente", s == 200 and me["user"]["username"] == "stakeholder")
outro = Client()  # mesmo usuário em outro navegador
outro.login("stakeholder")
tmp.call("POST", "/api/auth/logout")
s, _ = outro.call("GET", "/api/auth/me")
check(G, "logout encerra também a sessão do mesmo usuário em outro navegador", s == 401)
s, _ = users["stakeholder"].call("GET", "/api/auth/me")
users["stakeholder"].login("stakeholder")  # a sessão usada pelos testes seguintes também foi encerrada

# Sem autocadastro: contas só pela administração (CLI create-user)
G = "cadastro"
uname = f"stk{STAMP}"
body = {"username": uname, "display_name": "Teste", "password": "senha-forte-1"}
s, _ = Client().call("POST", "/api/auth/register", body)
check(G, "sem login: autocadastro bloqueado", s in (401, 404), s)
s, _ = users["engenheiro"].call("POST", "/api/auth/register", body)
check(G, "rota de autocadastro não existe (404)", s == 404, s)
check(G, "nenhuma conta criada pela tentativa de autocadastro",
      not sql("SELECT 1 FROM users WHERE username = %s", (uname,)))

# Conta desativada perde o acesso na hora (inclusive a sessão aberta)
sql("INSERT INTO users (username, display_name, password_hash, role) VALUES (%s, %s, %s, 'stakeholder')",
    (uname, "Teste", generate_password_hash("senha-forte-1")))
reg = Client()
s, _ = reg.login(uname, "senha-forte-1")
check(G, "conta criada pela administração faz login", s == 200, s)
sql("UPDATE users SET active = FALSE WHERE username = %s", (uname,))
s, _ = reg.call("GET", "/api/auth/me")
check(G, "conta desativada: sessão aberta deixa de valer", s == 401)
s, _ = Client().login(uname, "senha-forte-1")
check(G, "conta desativada: novo login -> 401", s == 401)

# ===========================================================================
# 2. MATRIZ DE PERMISSÕES (o servidor bloqueia mesmo se a interface for burlada)
# ===========================================================================
sql("INSERT INTO users (username, display_name, password_hash, role) VALUES (%s, %s, %s, 'especialista') "
    "ON CONFLICT (username) DO NOTHING", ("especialista2", "Especialista 2 (teste)", generate_password_hash(PWD)))
esp2 = Client()
esp2.login("especialista2")
eng, esp, stk = users["engenheiro"], users["especialista"], users["stakeholder"]
visitor = Client()  # sem login

G = "sem login"
for path in ("/api/ontologies", "/api/proposals", "/api/governance/events", "/api/governance/sops"):
    s, _ = visitor.call("GET", path)
    expect(G, f"GET {path}", s, False)
s, _ = visitor.call("POST", "/api/proposals", {"ontology_id": 1, "title": "t", "description": "d", "justification": "j"})
expect(G, "abrir solicitação", s, False)

G = "cadastrar ontologia"
for who, c in (("stakeholder", stk), ("especialista", esp)):
    s, _ = c.call("POST", "/api/ontologies", {"name": "x", "iri": IRI + "x"})
    expect(G, who, s, False)
s, onto = eng.call("POST", "/api/ontologies", {"name": f"Permissões {STAMP}", "iri": IRI, "content": owl(BASE_CLS)})
expect(G, "engenheiro", s, True, onto)
oid = onto["id"]

G = "consultar"
for who, c in (("engenheiro", eng), ("especialista", esp), ("stakeholder", stk)):
    for path in (f"/api/ontologies/{oid}", "/api/proposals", f"/api/ontologies/{oid}/version-log", "/api/governance/events"):
        s, _ = c.call("GET", path)
        expect(G, f"{who} GET {path.split('?')[0]}", s, True)

G = "agente LLM"
for who, c in (("stakeholder", stk), ("especialista", esp)):
    s, _ = c.call("POST", "/api/agent/run", {"ontology_id": oid, "text": "t", "source": "s"})
    expect(G, f"{who} dispara ingestão", s, False)
s, b = eng.call("POST", "/api/agent/run", {"ontology_id": oid, "text": "t", "source": "s"})
check(G, f"engenheiro dispara ingestão: permitido (503 = sem chave de API / 202 = na fila) ({s})", s in (202, 503), b)


def new_proposal(client, title):
    s, p = client.call("POST", "/api/proposals", {"ontology_id": oid, "title": title, "description": "d",
                                                  "justification": "j"})
    return s, p


G = "solicitar"
for who, c in (("engenheiro", eng), ("especialista", esp), ("stakeholder", stk)):
    s, _ = new_proposal(c, f"Teste {who}")
    expect(G, who, s, True)

# --- Proposta A: ciclo completo ------------------------------------------------
_, A = new_proposal(stk, "Incluir Professor")
pid = A["id"]
act = lambda c, a, body=None: c.call("POST", f"/api/proposals/{pid}/actions/{a}", body or {})  # noqa: E731
save = lambda c, cls, submit=True: c.call("POST", f"/api/proposals/{pid}/working-copy",  # noqa: E731
                                          {"base_export": owl(BASE_CLS), "new_export": owl(BASE_CLS + cls), "submit": submit})

G = "iniciar análise (Pendente)"
for who, c in (("stakeholder", stk), ("engenheiro", eng)):
    s, _ = act(c, "iniciar_analise")
    expect(G, who, s, False)
s, _ = act(esp, "iniciar_analise")
expect(G, "especialista", s, True)
s, _ = act(esp2, "iniciar_analise")
expect(G, "segundo especialista (já está em análise)", s, False)

G = "salvar ajustes (Em análise)"
for who, c in (("stakeholder", stk), ("engenheiro", eng), ("especialista não responsável", esp2)):
    s, _ = save(c, fair_class("Professor"), submit=False)
    expect(G, who, s, False)
s, _ = save(esp, fair_class("Professor"), submit=False)
expect(G, "especialista responsável", s, True)

G = "submeter (Em análise)"
for who, c in (("stakeholder", stk), ("engenheiro", eng), ("especialista não responsável", esp2)):
    s, _ = act(c, "submeter")
    expect(G, who, s, False)
s, A = act(esp, "submeter")
expect(G, "especialista responsável", s, True)
check(G, "proposta ficou Em validação", A.get("status") == "em_validacao", A.get("status"))

G = "decidir (Em validação)"
for who, c in (("stakeholder", stk), ("especialista (fez os ajustes)", esp), ("especialista2", esp2)):
    for a in ("aprovar", "rejeitar", "solicitar_ajustes"):
        s, _ = act(c, a, {"reason": "x"})
        expect(G, f"{who} {a}", s, False)
s, b = act(eng, "rejeitar", {"reason": ""})
check(G, "engenheiro rejeitar sem justificativa -> 400", s == 400, b)
s, b = act(eng, "solicitar_ajustes", {"reason": ""})
check(G, "engenheiro solicitar ajustes sem justificativa -> 400", s == 400, b)

G = "corrigir triplas (Em validação)"
s, _ = save(esp, fair_class("Professor") + fair_class("Tutor"), submit=False)
expect(G, "especialista (só nas etapas de edição)", s, False)
s, _ = save(stk, fair_class("Professor") + fair_class("Tutor"), submit=False)
expect(G, "stakeholder", s, False)

G = "comentar"
for who, c in (("engenheiro", eng), ("especialista", esp), ("stakeholder", stk)):
    s, _ = c.call("POST", f"/api/proposals/{pid}/comments", {"body": f"comentário de {who}"})
    expect(G, who, s, True)
s, _ = visitor.call("POST", f"/api/proposals/{pid}/comments", {"body": "x"})
expect(G, "sem login", s, False)

G = "aprovar"
s, A = act(eng, "aprovar", {"reason": "ok"})
expect(G, "engenheiro (não pediu nem ajustou)", s, True)

G = "publicar (Aprovada)"
for who, c in (("stakeholder", stk), ("especialista", esp)):
    s, _ = act(c, "publicar")
    expect(G, who, s, False)
    s, _ = act(c, "reprocessar_preparacao")
    expect(G, f"{who} pede nova preparação", s, False)
for _ in range(90):
    _, A = eng.call("GET", f"/api/proposals/{pid}")
    if (A.get("publication_package") or {}).get("status") == "pronta":
        break
    time.sleep(1)
check(G, "agente preparou o pacote", (A.get("publication_package") or {}).get("status") == "pronta")
s, pub = act(eng, "publicar")
expect(G, "engenheiro", s, True, pub)
s, _ = act(eng, "publicar")
expect(G, "publicar de novo a mesma proposta", s, False)

# --- Separação de responsabilidades ---------------------------------------------
G = "separação de responsabilidades"
_, B = new_proposal(eng, "Pedido do próprio engenheiro")
pid = B["id"]
act(esp, "iniciar_analise")
save(esp, fair_class("Monitor"))
_, b = eng.call("GET", f"/api/proposals/{pid}")
check(G, "engenheiro pode aprovar o que ele solicitou (as triplas são do especialista)",
      b["actions"]["aprovar"]["allowed"], b["actions"]["aprovar"])
FIXTURE_VALIDACAO = pid  # fica em validação para o teste pela interface

# --- Propostas deixadas em cada status para o teste pela interface ---------------
_, C = new_proposal(stk, "UI: pendente")
FIXTURE_PENDENTE = C["id"]
_, D = new_proposal(stk, "UI: aprovada aguardando publicação")
pid = D["id"]
act(esp, "iniciar_analise")
save(esp, fair_class("Bolsista"))
act(eng, "aprovar", {"reason": "ok"})
FIXTURE_APROVADA = pid
_, E = new_proposal(stk, "UI: em validação (pedida por stakeholder)")
pid = E["id"]
act(esp, "iniciar_analise")
save(esp, fair_class("Visitante"))
FIXTURE_VALIDACAO_STK = pid

# ===========================================================================
groups = {}
for g, _, ok in results:
    groups.setdefault(g, [0, 0])
    groups[g][0 if ok else 1] += 1
print("\nResumo por grupo:")
for g, (ok, fail) in groups.items():
    print(f"  {g:38s} {ok:3d} ok  {fail:3d} falha(s)")
failed = [(g, n) for g, n, ok in results if not ok]
print(f"\n{len(results) - len(failed)}/{len(results)} verificações passaram.")
print(f"\nFIXTURES ontologia={oid} pendente={FIXTURE_PENDENTE} validacao_stk={FIXTURE_VALIDACAO_STK} "
      f"validacao_pedida_pelo_eng={FIXTURE_VALIDACAO} aprovada={FIXTURE_APROVADA}")
sys.exit(1 if failed else 0)
