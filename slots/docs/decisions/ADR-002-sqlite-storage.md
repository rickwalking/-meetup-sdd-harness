# ADR-002: SQLite (better-sqlite3) como armazenamento

Status: aceito
Data: 2026-08-11

## Contexto

A API precisa persistir reservas. As opções diferem em dependências, velocidade
de teste e facilidade de reset no palco.

## Decisão

`better-sqlite3`, atrás de uma interface de repository (`src/db/repository.js`
com `createDb()`). Testes usam `:memory:` (isolamento por arquivo de teste,
custo zero). Em palco, arquivo `slots.db`; reset = apagar um arquivo.

## Alternativas consideradas

- **Em memória + arquivo JSON**: zero dependências nativas, mas sem SQL real e
  sem CHECK constraints; a seção de modelo de dados do plano perde substância.
- **Postgres**: infra no palco (rede, serviço), desproporcional para a demo.

## Consequências

- Dependência nativa exige cuidados registrados no plano: versão pinada,
  `pool: 'forks'` no Vitest, `.nvmrc`, `npm ci` de cache quente antes da talk.
- Trocar de banco depois é barato: a interface do repository isola a decisão
  (decisão reversível, exemplo didático de para que serve um ADR).
