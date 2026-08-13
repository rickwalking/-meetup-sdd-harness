# ADR-003: Semântica de conflito — intervalos semi-abertos e 409 detalhado

Status: aceito
Data: 2026-08-11

## Contexto

"Conflito" parece óbvio até a primeira fronteira: uma reserva terminando às
10h00 e outra começando às 10h00 conflitam? A resposta define o algoritmo, os
testes e o contrato.

## Decisão

1. Intervalos são **semi-abertos** `[start, end)`: reservas em sequência
   (`end == start`) NÃO conflituam. Sobreposição existe se e somente se
   `a.start < b.end && b.start < a.end`.
2. Conflito retorna `409` com corpo `{error: "conflict", conflictsWith: [ids]}`
   para o consumidor saber com quais reservas colidiu.
3. Cancelamento é exclusão física (hard delete): sem soft delete.

## Alternativas consideradas

- **Intervalos fechados** (back-to-back conflitua): menos útil para agenda real
  e menos interessante como material de teste de fronteira. Rejeitado.
- **`409` genérico sem `conflictsWith`**: contrato mais simples, mas joga fora
  informação que o consumidor precisa para remediar. Rejeitado.
- **Soft delete**: estado a mais sem payoff na demo. Rejeitado.

## Consequências

- A matriz de fronteira (disjuntos, tocando, parciais, contidos, iguais) vira
  teste unitário obrigatório em S2, AC 5.
- A frase "reservas em sequência (fim == início) NÃO geram conflito" está na
  spec de S2 verbatim: é o critério que ancora o loop dev-QA da demo.
