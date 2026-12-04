# OntoCube 3D — Guia de Execução e Banco de Dados

Este projeto sobe duas aplicações Flask (`governanca` e `learning`) e os serviços MongoDB, Redis e Neo4j utilizando **Docker Compose**. A aplicação recebe arquivos de ontologia (`.owl`, `.rdf`) via upload, armazena o arquivo, os dados parseados e os metadados do upload no MongoDB, e persiste os dados do grafo no Neo4j.

## 📋 Pré-requisitos
*   [Docker](https://docs.docker.com/get-docker/) instalado.
*   [Docker Compose](https://docs.docker.com/compose/install/) instalado.

## 🚀 Como iniciar o projeto

1. Abra o terminal na pasta raiz do projeto (onde está o arquivo `docker-compose.yml`).
2. Execute o comando para construir a imagem e subir todos os containers em segundo plano:
   ```bash
   docker compose up -d --build
   ```
3. Verifique se todos os containers estão rodando corretamente:
   ```bash
   docker compose ps
   ```
4. Acesse a aplicação no navegador:
   *   **Governança:** [http://localhost:5000](http://localhost:5000)
   *   **Learning:** [http://localhost:5001](http://localhost:5001)

> **Nota:** Para parar os containers, use `docker compose down`. Para parar e apagar os dados dos bancos, use `docker compose down -v`.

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
