# OntoCube 3D — Guia de Execução, Governança e Banco de Dados

Editor e visualizador 3D de ontologias OWL/RDF com uma **camada de governança** (modelo PocGov): papéis e permissões, solicitações de alteração (issues), verificação automática com raciocinador OWL DL e metadados FAIR, validação humana, publicação com versionamento semântico em Git, Version Log com consultas temporais (CDL) e um Agente LLM de Ontology Learning.

Sobe com **Docker Compose**: aplicação Flask + serviço de agentes LLM + Neo4j + PostgreSQL + MongoDB + Redis (mensageria).
Este projeto sobe duas aplicações Flask (`governanca` e `learning`) e os serviços MongoDB, Redis e Neo4j utilizando **Docker Compose**. A aplicação recebe arquivos de ontologia (`.owl`, `.rdf`) via upload, armazena o arquivo, os dados parseados e os metadados do upload no MongoDB, e persiste os dados do grafo no Neo4j.

## 📋 Pré-requisitos
*   [Docker](https://docs.docker.com/get-docker/) com o plugin [Docker Compose](https://docs.docker.com/compose/install/) (no Ubuntu/WSL: `sudo apt install docker-compose-v2`).

## 🚀 Como iniciar o projeto

1. Na pasta raiz do projeto (onde está o `docker-compose.yml`):
   ```bash
   docker compose up -d --build
   ```
2. Confira os containers (os três bancos devem ficar `healthy`):
   ```bash
   docker compose ps
   ```
3. Acesse **[http://localhost:5000](http://localhost:5000)**.
4. Acesse a aplicação no navegador:
   *   **Governança:** [http://localhost:5000](http://localhost:5000)
   *   **Learning:** [http://localhost:5001](http://localhost:5001)

> Para parar: `docker compose down`. Para parar **e apagar todos os dados** (bancos e repositórios Git das ontologias): `docker compose down -v`.

## 👤 Login obrigatório e papéis

*   **Sem login não há acesso:** qualquer página leva à tela de login (`/login`) e a API responde `401`. Não existe modo visitante nem autocadastro.
*   **Com login:** o editor 3D abre e o painel **🏛️ Governança** libera as funções de acordo com o papel:

| Papel | Pode |
|---|---|
| Especialista de Domínio | **Faz os ajustes**: assume a solicitação, edita a cópia de trabalho e submete à verificação. |
| Engenheiro de Conhecimento | **Aprova**: valida, aprova, rejeita, solicita ajustes e corrige triplas durante a validação; publica o pacote preparado pelo agente; cadastra ontologias e dispara a ingestão do Agente LLM. |
| Stakeholder | Consultar ontologias e versões, registrar solicitações, comentar. |
| Agentes LLM (automáticos) | **agente-publicacao**: reage à aprovação e prepara a publicação. **agente-ontology-learning**: gera candidatos e abre solicitações. Nunca aprovam nem publicam. |

Contas padrão, garantidas em todo boot (inclusive em bancos que já têm usuários), todas com a senha `Sardinha123!` (configurável em `DEFAULT_USERS_PASSWORD`):

| Usuário | Papel |
|---|---|
| `pessoa.especialista` | Especialista de Domínio |
| `pessoa.engenheiro` | Engenheiro de Conhecimento |
| `pessoa.stakeholder` | Stakeholder |

Além delas, no primeiro boot (banco sem usuários) são criadas três contas de demonstração: `engenheiro`, `especialista` e `stakeholder`, todas com a senha definida em `SEED_PASSWORD` (veja `.env.example`). Novas contas só são criadas pela administração:

```bash
docker exec -it flask_app flask --app app create-user maria especialista --name "Maria Silva"
```

## 🏛️ Fluxo de governança

1. **Solicitação** (qualquer papel): fica *Pendente*.
2. **Ajustes** (Especialista de Domínio): *Em análise*; a versão oficial vira a base e a cópia de trabalho fica no branch Git `proposta/<id>`. O Especialista abre a cópia no editor 3D, ajusta e salva (cada salvamento é um commit).
3. **Verificação automática** ao submeter: raciocinador **HermiT** (OWL 2 DL, cobre SHOIN(D)), metadados **FAIR** (`rdfs:label`, `rdfs:comment`, `dcterms:source`, `dcterms:creator`) nos elementos novos/alterados e **diff semântico** com o impacto (major/minor/patch). Resultado: *Em validação* ou *Inconsistente*.
4. **Aprovação** (Engenheiro de Conhecimento): revisa no editor com o diff destacado e aprova, rejeita (com justificativa) ou solicita ajustes. Quem pediu ou fez os ajustes não aprova a própria proposta.
5. **Evento → agente LLM**: a aprovação emite `proposta.aprovada` na mensageria (Redis Streams). O **agente de publicação** consome o evento, reverifica com o raciocinador, calcula a versão e escreve as notas de versão com o Claude (sem chave de API, gera as notas a partir do diff).
6. **Publicação** (Engenheiro): revisa/edita as notas do pacote e publica: preenche `owl:versionInfo`, `owl:versionIRI`, `owl:priorVersion` e `dcterms:license`, faz merge + tag `vX.Y.Z`, registra o Version Log (inclusive as inferências materializadas), gera a documentação e atualiza Mongo e Neo4j.

A mensageria usa o padrão **outbox transacional**: o evento é gravado no Postgres na mesma transação da mudança e depois publicado no Redis; se o Redis estiver fora, ele é reenviado quando voltar. Acompanhe tudo em **🏛️ Governança → 📡 Eventos e agentes** ou com `docker logs -f agentes_llm`.

Os procedimentos operacionais (SOP-01 a 04) e as instruções de trabalho (WIN-01 a 04) estão em [`web/docs/governanca/`](web/docs/governanca/) e na aba **Procedimentos** do painel.

## ⚙️ Configuração

Copie `.env.example` para `.env` para trocar os padrões de desenvolvimento (o `.env` é ignorado pelo git).

| Variável | Para quê |
|---|---|
| `SECRET_KEY` | Assina o cookie de sessão do login. Com `FLASK_DEBUG=0` o app **não sobe** com a chave padrão do repositório nem com chave de menos de 32 caracteres (quem conhece a chave forja uma sessão sem senha). Gere uma com `python -c "import secrets; print(secrets.token_hex(32))"`. |
| `SEED_PASSWORD` | Senha das contas de demonstração criadas no primeiro boot. |
| `DEFAULT_USERS_PASSWORD` | Senha das contas padrão `pessoa.*` (padrão `Sardinha123!`; vazio desativa). |
| `ANTHROPIC_API_KEY` | Liga os agentes LLM (Claude). Vazia: a ingestão (Ontology Learning) fica desativada e o agente de publicação gera as notas sem LLM; o resto funciona. |
| `LLM_MODEL` / `LLM_EFFORT` | Modelo (padrão `claude-opus-5-5`) e esforço do agente. |
| `REASONER_TIMEOUT` | Tempo máximo do HermiT por verificação (padrão 120 s). |
| `NEO4J_PASSWORD`, `POSTGRES_PASSWORD`, `MONGO_PASSWORD` | Senhas dos bancos. |
| `FLASK_DEBUG` | `1` (padrão) liga o hot reload; o código de `web/` é montado no container. Use `0` fora do ambiente local (exige `SECRET_KEY` própria). |
| `MAX_UPLOAD_MB` | Limite das requisições (padrão 10 MB). |

Todas as portas são publicadas apenas em `127.0.0.1`.

## 🔌 API (resumo)

Todas as rotas exigem sessão de login, exceto `GET /login` e `POST /api/auth/login`. Requisições que alteram estado exigem também o cabeçalho `X-OntoCube: 1` (proteção contra CSRF).

| Rota | Descrição |
|---|---|
| `POST /api/auth/login`, `POST /api/auth/logout`, `GET /api/auth/me` | Entrar, sair e dados do usuário logado. |
| `GET/POST /api/ontologies` | Listar / cadastrar ontologia (versão inicial 1.0.0). |
| `GET /api/ontologies/<id>/versions/<v>[?format=owl]` | Versão publicada, documentação, download. |
| `GET /api/ontologies/<id>/git-log`, `/graph`, `/version-log` | Histórico Git, grafo no Neo4j, Version Log. |
| `POST /api/ontologies/<id>/cdl` | Consulta temporal CDL (`HISTORY`, `STATE ... AT`, `CHANGES ...`). |
| `GET/POST /api/proposals`, `GET /api/proposals/<id>` | Solicitações. |
| `POST /api/proposals/<id>/working-copy` | Salvar a cópia de trabalho (e opcionalmente submeter). |
| `POST /api/proposals/<id>/actions/<ação>` | `iniciar_analise`, `submeter`, `aprovar`, `rejeitar`, `solicitar_ajustes`, `reprocessar_preparacao`, `publicar` (aceita `release_notes` revisadas), `reabrir_base_atual`. |
| `POST /api/agent/run` | Enfileira uma ingestão para o agente de Ontology Learning (responde 202 com o trabalho). |
| `GET /api/agent/jobs/<id>` | Situação de um trabalho dos agentes. |
| `GET /api/governance/events` | Mensageria: stream, agentes (consumer groups), eventos recentes e trabalhos. |

## 🧪 Testes
---

## 🔐 Credenciais e Acessos aos Bancos de Dados

Abaixo estão as credenciais configuradas no `docker-compose.yml` para facilitar o acesso local.

### 1. Neo4j (Banco de Grafos)
*   **Interface Web (Neo4j Browser):** [http://localhost:7474](http://localhost:7474)
*   **URL de Conexão (Bolt):** `bolt://localhost:7687`
*   **Usuário:** `neo4j`
*   **Senha:** `senha_forte_neo4j`

### 2. MongoDB (Banco de Documentos)
*   **Host:** `localhost`
*   **Porta:** `27017`
*   **Usuário:** `admin`
*   **Senha:** `senha_forte_mongo`
*   **Banco de Dados:** `ontocube`
*   **Auth Source:** `admin`

---

## 🔍 Como visualizar os dados após o upload

Após realizar o upload de um arquivo `.owl` na interface web (http://localhost:5000), os metadados e o conteúdo ficam na coleção `ontology_snapshots` do MongoDB; os dados do grafo ficam no Neo4j.

Cada versão criada na interface também é salva na coleção `ontology_history`, incluindo o snapshot completo, a versão pai, o rótulo e a data. Ao reabrir a aplicação, a versão mais recente da ontologia é restaurada. Na aba **Versões**, a linha do tempo lista as classes adicionadas (`+`) e removidas (`−`) em cada versão; use o campo de busca para localizar uma classe. Essas versões refletem alterações feitas pela interface e não commits do Git.

### 1. Visualizando o grafo no Neo4j
Acesse a interface web do Neo4j: [http://localhost:7474](http://localhost:7474).
Use as credenciais (`neo4j` / `senha_forte_neo4j`) e execute as seguintes consultas Cypher:

```cypher
// Ver todas as classes criadas
MATCH (c:Class) RETURN c LIMIT 50;

// Ver as relações de herança (subClassOf)
MATCH (a:Class)-[:SUBCLASS_OF]->(b:Class) RETURN a, b LIMIT 50;

// Ver todos os indivíduos (instâncias)
MATCH (i:Individual) RETURN i LIMIT 50;
```

### 2. Visualizando os uploads no MongoDB
A primeira vez, envie uma ontologia pela aplicação. Depois, abra o shell do MongoDB no container:

```bash
# testes unitários (regras, diff semântico, CDL, FAIR, agente com cliente simulado, HermiT real)
docker exec flask_app sh -c "pip install -q -r requirements-dev.txt && python -m pytest tests -q"

# fluxo ponta a ponta contra a API em execução (cria dados de teste)
docker exec flask_app python tests/e2e_governance.py

# o serviço de agentes não tem hot reload: após mudar o código dele
docker compose restart agentes
```

---

## 🔐 Acesso aos bancos de dados

Credenciais padrão do `docker-compose.yml` (troque pelo `.env`).

| Banco | Acesso | Usuário / senha | Base |
|---|---|---|---|
| Neo4j | [http://localhost:7474](http://localhost:7474), `bolt://localhost:7687` | `neo4j` / `senha_forte_neo4j` | — |
| PostgreSQL | `localhost:5432` | `admin` / `senha_forte_postgres` | `meubanco` |
| MongoDB | `localhost:27017` (authSource `admin`) | `admin` / `senha_forte_mongo` | `ontocube` |

### O que fica em cada lugar

*   **PostgreSQL** (fonte da verdade): `users`, `ontologies`, `ontology_versions` (conteúdo de cada versão), `proposals`, `proposal_comments`, `proposal_events` (auditoria), `version_log`.
    ```bash
    docker exec -it postgres_db psql -U admin -d meubanco -c "SELECT id, title, status FROM proposals ORDER BY id;"
    ```
*   **Git** (fonte da verdade do conteúdo): um repositório por ontologia em `/data/repos/<slug>` (volume `ontology_repos`).
    ```bash
    docker exec -it flask_app git -C /data/repos/<slug> log --all --oneline --decorate
    ```
*   **MongoDB** (projeção): `ontology_snapshots` (cada versão publicada) e `agent_runs` (execuções do Agente LLM).
    ```bash
    docker exec -it mongo_db mongosh -u admin -p senha_forte_mongo --authenticationDatabase admin ontocube --eval "db.ontology_snapshots.find({}, {version:1, ontology_iri:1})"
    ```
*   **Neo4j** (projeção): grafo da versão publicada de cada ontologia.
    ```cypher
    MATCH (c:Class) WHERE 'http://xmlns.com/foaf/0.1/' IN c.ontologies RETURN c LIMIT 50;
    MATCH (a:Class)-[:SUBCLASS_OF]->(b:Class) RETURN a, b LIMIT 50;
    ```
docker exec -it mongo_db mongosh -u admin -p senha_forte_mongo --authenticationDatabase admin
```

No `mongosh`, selecione o banco e liste os 20 uploads mais recentes. A consulta exibe os metadados sem imprimir o XML bruto nem os dados parseados:

```javascript
use ontocube

db.ontology_snapshots.find(
  {},
  {
    filename: 1,
    base_iri: 1,
    class_count: 1,
    ind_count: 1,
    prop_count: 1,
    extras: 1,
    uploaded_at: 1
  }
).sort({ uploaded_at: -1 }).limit(20).pretty()
```

Para inspecionar também o conteúdo do arquivo e os dados parseados, execute `db.ontology_snapshots.find().sort({ uploaded_at: -1 }).limit(1).pretty()`. Para sair do `mongosh`, digite `exit`.

---
