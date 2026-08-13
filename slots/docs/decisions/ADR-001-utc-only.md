# ADR-001: Datas sempre em UTC; fusos horários fora do escopo

Status: aceito
Data: 2026-08-11

## Contexto

Agendamento é um domínio onde bugs de fuso horário e horário de verão são a
classe de erro mais comum e mais difícil de depurar ao vivo. A demo roda em
palco, com tempo limitado e sem margem para depuração surpresa.

## Decisão

Toda data é ISO 8601 em UTC (`2026-08-11T14:00:00Z`), de ponta a ponta: payload,
domínio, banco (TEXT), respostas. Suporte a fusos horários, horário de verão e
datas locais é um **não-objetivo** registrado no épico.

## Alternativas consideradas

- **Suporte completo a TZ (luxon/date-fns-tz)**: domínio mais rico, mas é
  exatamente a armadilha de demo ao vivo. Rejeitado.
- **Apenas datas de dia inteiro (sem horas)**: elimina DST fisicamente, mas
  trivializa a detecção de conflito, que é o coração da demo. Rejeitado.

## Consequências

- A lógica de intervalo é pura comparação de instantes: simples e testável.
- A audiência vê um não-objetivo explícito na spec, o que é em si um ponto
  didático de SDD: a spec também delimita o que o agente NÃO deve construir.
- Se TZ virar escopo um dia, é uma mudança de contrato (novo ADR).
