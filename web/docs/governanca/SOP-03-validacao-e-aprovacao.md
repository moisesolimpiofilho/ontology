# SOP-03 — Ajustes, validação e aprovação

**Objetivo:** garantir consistência lógica (automática) e aprovação humana antes de qualquer publicação.

**Quem executa:** o **Especialista de Domínio** faz os ajustes e submete; o raciocinador verifica; o **Engenheiro de Conhecimento** aprova. Stakeholders participam comentando.

## Ajustes (Especialista de Domínio)

1. Na solicitação **Pendente**, clicar em **Iniciar análise**: o Especialista vira o responsável e a versão oficial vira a base.
2. **Abrir a cópia de trabalho no editor** (branch Git `proposta/<id>`) e fazer os ajustes no editor 3D, preenchendo os metadados FAIR de cada elemento novo ou alterado.
3. **Salvar rascunho** quantas vezes quiser (cada salvamento é um commit no branch da proposta).
4. **Salvar e submeter** à verificação.

## Verificação automática

O sistema executa sobre a cópia de trabalho:

- **Raciocinador HermiT** (OWL 2 DL, cobre SHOIN(D)): consistência lógica e satisfatibilidade das classes;
- **Checagem FAIR**: `rdfs:label`, `rdfs:comment`, `dcterms:source` e `dcterms:creator` em cada elemento novo/alterado;
- **Diff semântico** contra a versão base, com a classificação do impacto (major/minor/patch).

Resultado: **Em validação** (tudo certo) ou **Inconsistente** (volta ao Especialista com os problemas listados).

## Aprovação (Engenheiro de Conhecimento)

1. Abrir as propostas **Em validação** (aba Validação).
2. Ler o relatório da verificação e o diff; usar **Revisar no editor** para ver base × proposta com destaque de diferenças.
3. Decidir:
   - **Aprovar** — só se a versão atual da cópia passou na verificação;
   - **Rejeitar** — justificativa obrigatória;
   - **Solicitar ajustes** — descrição obrigatória; a proposta volta ao Especialista;
   - **Corrigir triplas** diretamente no editor e salvar — a correção passa de novo pela verificação automática.
4. Ao aprovar, o sistema emite o evento **`proposta.aprovada`** na mensageria. O **agente LLM de publicação** o consome e prepara o pacote de publicação (SOP-04).

## Regras de separação de responsabilidades

- Quem fez os ajustes nas triplas não aprova a própria alteração. Quem só abriu a solicitação pode aprovar (o Engenheiro que carregou um arquivo de evolução valida e aplica as triplas escolhidas pelo Especialista).
- Nenhuma alteração gerada automaticamente é publicada sem aprovação humana.
