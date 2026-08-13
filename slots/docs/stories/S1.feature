# language: pt
Funcionalidade: CRUD de reservas (S1)

  Cenário: criação de reserva válida persiste
    Dado um payload válido para a sala-a das 09h00 às 10h00 UTC
    Quando envio POST /bookings
    Então a resposta é 201 com um id
    E um GET /bookings/:id subsequente retorna 200 com os mesmos dados

  Cenário: fim antes do início é rejeitado
    Dado um payload com start depois de end
    Quando envio POST /bookings
    Então a resposta é 422 com erro de validação

  Cenário: payload malformado é rejeitado
    Dado um payload com campo ausente, data malformada ou offset não-UTC
    Quando envio POST /bookings
    Então a resposta é 422 com erro de validação

  Cenário: consulta de reserva inexistente
    Quando envio GET /bookings/:id com um id desconhecido
    Então a resposta é 404

  Cenário: cancelamento remove a reserva
    Dado uma reserva existente
    Quando envio DELETE /bookings/:id
    Então a resposta é 204
    E um GET subsequente ao mesmo id retorna 404

  Cenário: cancelamento de reserva inexistente
    Quando envio DELETE /bookings/:id com um id desconhecido
    Então a resposta é 404

  Cenário: sobreposição ainda é permitida na S1
    Dado a sala-a reservada das 09h00 às 10h00 UTC
    Quando envio POST /bookings das 09h30 às 10h30 UTC
    Então a resposta é 201
    # Detecção de conflito chega na S2 — este cenário é substituído lá.
