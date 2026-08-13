# language: pt
Funcionalidade: Detecção de conflito (S2)

  # Intervalos semi-abertos [start, end) — ADR-003.

  Cenário: reservas em sequência não conflituam
    Dado a sala-a reservada das 09h00 às 10h00 UTC
    Quando tento reservar a sala-a das 10h00 às 11h00 UTC
    Então a resposta é 201, não 409

  Cenário: sobreposição parcial no início conflitua
    Dado a sala-a reservada das 09h00 às 10h00 UTC
    Quando tento reservar a sala-a das 08h30 às 09h30 UTC
    Então a resposta é 409 com conflictsWith contendo a reserva existente

  Cenário: sobreposição parcial no fim conflitua
    Dado a sala-a reservada das 09h00 às 10h00 UTC
    Quando tento reservar a sala-a das 09h30 às 10h30 UTC
    Então a resposta é 409 com conflictsWith contendo a reserva existente

  Cenário: reserva contida conflitua
    Dado a sala-a reservada das 09h00 às 10h00 UTC
    Quando tento reservar a sala-a das 09h15 às 09h45 UTC
    Então a resposta é 409

  Cenário: reserva que contém conflitua
    Dado a sala-a reservada das 09h00 às 10h00 UTC
    Quando tento reservar a sala-a das 08h00 às 11h00 UTC
    Então a resposta é 409

  Cenário: sobreposição em recurso diferente não conflitua
    Dado a sala-a reservada das 09h00 às 10h00 UTC
    Quando tento reservar a sala-b das 09h30 às 10h30 UTC
    Então a resposta é 201

  Cenário: conflito não deixa rastro
    Dado a sala-a reservada das 09h00 às 10h00 UTC
    Quando uma tentativa de reserva sobreposta retorna 409
    Então um GET /bookings da sala-a lista apenas a reserva original
