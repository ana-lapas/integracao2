"""Integração Eskolare → Conta Azul (CA). Detalhes técnicos em SPEC_CONTA_AZUL.md.

REGRAS DE NEGÓCIO
=================
Fonte única. No código, cada ponto que aplica uma regra cita o número (ex.: "RN-02").
Mudou a regra? Altere aqui, procure o número no projeto e ajuste os testes.

RN-01  O que pode ser enviado
    Pedidos faturados ou entregues (`invoiced`, `delivered`), criados a partir da data de corte
    (CONTA_AZUL_DATA_CORTE). O envio pela tela respeita a mesma regra.

RN-02  Entrada em aberto ao enviar; baixa SÓ quando o dinheiro cai na conta da escola
    O envio de pedidos/pagamentos só cria as entradas: à vista = 1; cartão parcelado = 1 por mês.
    A baixa é feita depois, pelo worker (services/baixas), parcela a parcela, quando a Eskolare
    SACA aquela parcela (status withdrawn/completed; nunca available, que ainda está na conta
    da Eskolare). Valores: valor_bruto = valor da parcela no CA e taxa = comissão + custo de
    antecipação; o CA calcula o líquido e a parcela fica QUITADA (com "líquido e taxa 0" ela
    ficaria "Recebido parcial"). Data = data do saque. Baixa feita à mão no CA é respeitada.

RN-03  Uma receita por pagamento autorizado
    Pedido com 2 pagamentos gera 2 receitas, cada uma com as suas parcelas e o valor bruto do
    pagamento. O pedido só fica ENVIADO quando todos os pagamentos não ignorados têm entrada.
    Vários pagamentos: ver RN-13.

RN-04  Pedido sem pagamento autorizado (cancelado ou reembolsado)
    Cria 1 entrada em aberto com o total do pedido. Um pagamento autorizado depois já está
    coberto por ela. Pagamento estornado depois do envio não gera nova entrada.

RN-05  Parcelas
    A soma é sempre igual ao valor do pagamento: a última absorve a diferença de centavos.
    Vencimento = data em que a Eskolare liquida cada parcela (transações), quando já existem para
    todas; senão, 1º na data da autorização e os demais mês a mês (dia 31 → último dia do mês).

RN-06  Categoria (rateio)
    O valor inteiro vai para a categoria do ITEM MAIS CARO do pedido, conforme a tela Produtos.
    Produto sem mapeamento usa a categoria padrão de Configurações.

RN-07  Identidade: o sistema sugere, o usuário decide
    Cadastros da Eskolare e do Sophia só são unidos com confirmação na tela Identidades. CPF
    igual vem pré-marcado, mas ainda precisa de confirmação. CPFs diferentes exigem escolher
    qual usar, um a um (nunca em lote). Todos os e-mails são guardados; o nome é escolhido por
    pessoa (padrão configurável). Pedido sem identidade confirmada NÃO é enviado.

RN-08  Um só contato por pessoa no Conta Azul
    Usa o contato escolhido ou o de CPF idêntico. Havendo outro parecido, para e pede revisão.
    Contato existente só recebe o que falta (e-mails novos, CPF vazio): nada é apagado ou trocado.

RN-09  Ignorar
    Pagamento IGNORADO nunca é enviado, e dá para restaurar. Só vale antes de existir entrada.
    Pedido com todos os pagamentos ignorados não gera entrada (não confundir com a RN-04).

RN-10  Nunca duplicar
    Uma criação sem resposta clara do CA não é repetida às cegas: a próxima tentativa consulta
    antes. Enviar de novo não cria nada que já exista.

RN-11  Teste e produção não se misturam
    Cada conta do CA tem credencial, configuração, contatos e mapeamentos próprios. Os pedidos são
    únicos: com envios feitos numa conta, o envio para a outra fica travado até rodar
    migrations/virada_producao.sql.

RN-12  Novo download da Eskolare preserva o trabalho feito
    Sincronizar de novo atualiza os dados, sem tocar em status de envio, ids do CA ou mapeamentos.

RN-13  Mais de um pagamento autorizado: o usuário escolhe
    Pedido com 2+ pagamentos autorizados não ignorados, algum ainda sem entrada, fica fora do
    envio geral (Dashboard). O usuário decide, por pagamento: criar a entrada, não criar (vira
    IGNORADO, RN-09) ou decidir depois. Vale também para o pagamento que chega após o envio do
    pedido. Exceção: pedido já enviado pelo total (RN-04), que cobre qualquer pagamento.

RN-14  Transações da Eskolare (fonte do dinheiro)
    O batch da Eskolare é o pagamento inteiro; a unidade de baixa é batch + parcela
    (`installment`). Status da parcela: REVERTED > WITHDRAWN > COMPLETED > AVAILABLE > PENDING,
    sempre pelo `status` (nunca `cleared`). Cartão, conta bancária e comprovante do saque
    nunca são gravados.

RN-15  Estorno e chargeback
    Estornada antes da baixa: ignorada. Chargeback, ou estorno depois da baixa: nada é feito no
    CA automaticamente; a parcela fica "Verificar no CA" e o Dashboard avisa.

RN-16  Baixa manual (tela Conciliação)
    [Dar baixa] só antecipa a automática: mesma regra (parcela sacada, sem chargeback), mesmo
    valor (bruto + taxa) e mesmo caminho (job do outbox → worker). [Reenviar] confere o CA antes:
    se a baixa já existe, só grava o id.

RN-17  Recriar entrada
    Só quando TODAS as parcelas do pagamento sumiram do CA (GET da parcela 404 e ausente da lista
    do evento). Esquece a entrada antiga no banco (nada é apagado no CA) e o envio normal cria outra.
"""
