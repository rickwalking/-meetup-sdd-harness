# Épico: Slots — API de agendamento

## Contexto

Sistema de reservas de recursos (salas, equipamentos, quadras) via API REST.
Uma reserva ocupa um intervalo `[início, fim)` de um recurso. O sistema impede
reservas sobrepostas no mesmo recurso e expõe os intervalos livres.

## Objetivo

Entregar uma API mínima mas real, construída inteiramente pelo workflow
(spec → stories → ADRs → dev → QA → loop), demonstrando SDD e o harness.

## Stories

| Story | Título               | Tier | Depende de |
| ----- | -------------------- | ---- | ---------- |
| S1    | CRUD de reservas     | T1   | —          |
| S2    | Detecção de conflito | T2   | S1         |
| S3    | Disponibilidade      | T1   | S2         |

Ordem de execução: S1 → S2 → S3 (cadeia linear via `depends-on`).

## Não-objetivos (explicitamente fora do escopo)

- **Fusos horários e horário de verão.** Toda data é ISO 8601 em UTC.
  (ADR-001 — remover isso elimina a maior classe de risco da demo.)
- Autenticação e autorização.
- Interface de usuário (a API é o produto).
- Reservas recorrentes.
- Cancelamento lógico (soft delete): cancelar é excluir. (ADR-003.)

## Contratos (resumo)

- `POST /bookings` → `201` | `409` | `422`
- `GET /bookings/:id` → `200` | `404`
- `DELETE /bookings/:id` → `204` | `404`
- `GET /availability?resource=&from=&to=` → `200 { gaps: [...] }` | `422`

Semântica de intervalo: **semi-aberto** `[início, fim)`. Reservas em sequência
(fim == início) não conflituam. (ADR-003.)
