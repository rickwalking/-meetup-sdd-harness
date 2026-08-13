# Slots — padrões do projeto (para agentes)

## Stack

Node 22 (ESM), Express, better-sqlite3, zod. Testes: Vitest (`pool: 'forks'` —
obrigatório para módulo nativo) + supertest. Banco: `:memory:` nos testes,
arquivo `slots.db` em runtime.

## Comandos

- `bash scripts/gates.sh` — fonte única de verdade: lint, format, test+coverage, hygiene, integrity, quality (fast lane)
- `npm test` / `npm run lint` / `npm run format:check` / `npm run coverage`
- `npm run ratchet` — única forma sancionada de subir o floor de cobertura
- `bash scripts/quality-gate.sh full` — full lane: adiciona stryker (mutation score)
- `bash scripts/scenario-gate.sh` — todo Cenário de story fora do backlog tem teste com o mesmo nome
- Ratchet de qualidade: baseline medido em `_bmad/quality-baseline.json` (jscpd, knip,
  eslint-quality, stryker). Queda de métrica, shrink de escopo, config hash mudado ou
  contrato do catálogo mudado = gate falha. Rebaseline só via hatch TTY humano-gateado.

## Regras

1. **Spec primeiro.** `docs/stories/S*.md` dirige a implementação: um AC por vez,
   nenhum escopo fora da spec. Spec ambígua → pare e pergunte.
2. Datas sempre ISO 8601 UTC (ADR-001). Intervalos semi-abertos `[start, end)` —
   reservas em sequência (fim == início) NÃO conflituam (ADR-003).
3. Artefatos (docs, stories, ADRs, board) em PT-BR; código, identificadores e
   commits em inglês (conventional commits).
4. **Nunca afrouxar gates:** sem `eslint-disable` novo, sem `.skip`/`.only`,
   floor de cobertura só sobe via `npm run ratchet`. Gate errado é finding,
   não supressão silenciosa.
5. Skills do projeto vivem em `.opencode/skills/` e `.claude/skills/` — cópias
   idênticas, sem prefixo, sincronia verificada pelo hygiene gate.

## Estrutura

```
src/{routes,domain,db,validation}   código da API
test/                               vitest + supertest
docs/{stories,decisions}            stories S1-S3, ADRs 001-003 (PT-BR)
scripts/                            gates.sh, hygiene-gate.sh, ratchet.sh
harness/                            scripts/assets/profiles vendidos
BOARD.md                            board local (WIP 1)
_bmad/harness.yaml                  snapshot do perfil (composto: _base ⊕ slots)
```
