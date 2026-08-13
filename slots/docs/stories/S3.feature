# language: pt
Funcionalidade: Disponibilidade (S3)

  Cenário: janela sem reservas retorna a janela inteira
    Dado a sala-a sem reservas
    Quando consulto GET /availability?resource=sala-a&from=08h00&to=18h00 UTC
    Então a resposta é 200 com um único gap das 08h00 às 18h00 UTC

  Cenário: janela totalmente ocupada retorna vazio
    Dado a sala-a reservada das 08h00 às 18h00 UTC
    Quando consulto a janela das 08h00 às 18h00 UTC
    Então a resposta é 200 com gaps vazio

  Cenário: gaps entre reservas em ordem
    Dado a sala-a reservada das 09h00 às 10h00 e das 14h00 às 15h00 UTC
    Quando consulto a janela das 08h00 às 18h00 UTC
    Então os gaps são 08h00-09h00, 10h00-14h00 e 15h00-18h00 UTC, nesta ordem

  Cenário: reservas cruzando as bordas são clipadas
    Dado a sala-a reservada das 07h00 às 09h00 UTC
    Quando consulto a janela das 08h00 às 18h00 UTC
    Então o primeiro gap começa às 09h00, nunca antes das 08h00 UTC

  Cenário: reservas em sequência não criam gap de tamanho zero
    Dado a sala-a reservada das 09h00 às 10h00 e das 10h00 às 11h00 UTC
    Quando consulto a janela das 08h00 às 12h00 UTC
    Então não existe gap entre as duas reservas

  Cenário: parâmetros inválidos são rejeitados
    Quando consulto a janela com from depois de to, ou parâmetros ausentes
    Então a resposta é 422
