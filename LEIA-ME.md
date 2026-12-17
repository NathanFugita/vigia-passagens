# Vigia de passagens v2

Roda sozinho no GitHub, 24 horas por dia, e avisa no celular (app ntfy):

- **Erro de tarifa e promoção relâmpago** saindo de São Paulo, em qualquer classe. Checa a cada 10 minutos o Melhores Destinos, o Secret Flying, o Passageiro de Primeira e o Pontos pra Voar. Toca com prioridade máxima.
- **Milhas baratas** (Smiles, LATAM Pass, Azul). Faz a conta de milhas contra dinheiro e só avisa quando usar milhas compensa de verdade.
- **Bônus de transferência** da Livelo e do C6 Átomos pra Smiles, LATAM Pass ou Azul, a partir de 80%.
- **Pontos qualificáveis LATAM** em promoção.
- **Preço ao vivo no Google Flights** saindo de GRU e CGH: econômica a cada 4 horas e executiva uma vez por dia, alternando entre o mundo todo, Brasil, Europa, América do Norte, América do Sul e Ásia. Só avisa quando o preço cai 30% ou mais abaixo do normal da rota. Antes de avisar, confere a rota exata com a faixa de preço "normal" do Google e checa se tem lugar pra 2 pessoas pelo mesmo preço.

Propaganda, cartão de crédito, conta global, hotel e pacote ficam de fora.

## Instalar (no computador, uns 15 minutos)

Dá pra usar o mesmo repositório `vigia-passagens` que você já tem.

**1. Conta no SerpApi.** Crie uma conta grátis em serpapi.com e copie a "API Key" no painel (Dashboard).

**2. Repositório público.** Settings > General, lá embaixo em "Danger Zone" > Change visibility > Public. Isso é necessário porque o vigia roda a cada 10 minutos, o que dá mais de 4 mil minutos por mês, e o GitHub só libera minutos ilimitados em repositório público. Suas chaves continuam secretas: elas ficam nos Secrets, que ninguém vê.

**3. Segredos.** Settings > Secrets and variables > Actions. Você precisa de dois:
- `NTFY_TOPIC` (já existe, mantenha)
- `SERPAPI_KEY` (novo, cole a chave do passo 1)

O `TRAVELPAYOUTS_TOKEN` não é mais usado e pode apagar.

**4. Subir os arquivos.** Na página do repositório: Add file > Upload files e arraste `main.py`, `radar.py`, `google_flights.py`, `comum.py`, `config.json` e este `LEIA-ME.md`. Depois Commit changes. Pode apagar o `vigia.py` antigo, que não é mais usado.

**5. Atualizar o workflow.** A pasta `.github` costuma não subir no arrastar. Abra `.github/workflows/vigia.yml` no site, clique no lápis (Edit), apague tudo, cole o conteúdo do arquivo `vigia.yml` deste pacote e clique em Commit changes.

**6. Diagnóstico.** Aba Actions > Vigia de passagens > Run workflow > modo **diagnostico**. Em um minuto chega no celular um relatório com ✓ ou ✗ pra cada fonte e pro Google Flights. Se tudo estiver ✓, pronto: a partir daí ele roda sozinho.

## O que esperar

- **Primeira rodada:** ele só memoriza os posts que já existem, pra não te mandar promoção velha. Depois disso só chegam posts novos.
- **Google Flights:** precisa de umas 4 leituras de cada destino pra saber o preço normal, então os avisos dele começam depois de 1 ou 2 dias.
- **Fonte fora do ar:** se uma fonte ficar umas 6 horas sem responder, você recebe um aviso, e outro quando ela voltar.
- **Horário:** o GitHub às vezes atrasa as rodadas de 10 minutos em horários de pico, e elas podem virar 15 ou 20 minutos.

## Ajustes (arquivo `config.json`, editável no próprio site)

- `bonus.minimo_percentual`: 80. Bônus abaixo disso não avisa.
- `milhas.valor_milheiro`: quanto vale pra vocês cada mil milhas em cada programa (R$). É a base da conta de milhas contra dinheiro.
- `milhas.alertar_se_milheiro_vale_mais_que_ref_vezes`: 1.3. Só avisa emissão em milhas quando o milheiro rende 30% acima da sua referência.
- `milhas.max_milhas_sem_comparacao`: 5000. Quando não há preço em dinheiro pra comparar, avisa trechos até esse tanto de milhas.
- `google_flights.desconto_minimo`: 0.30 = 30%. Suba pra 0.40 se vier aviso demais.
- `google_flights.max_escalas`: 1. Ponha 0 pra só voo direto.
- `secret_flying.tudo_eh_promo`: true faz toda promoção saindo de SP no Secret Flying virar aviso (prioridade baixa). Ponha false pra receber só os erros de tarifa de lá.
- O Passagens Imperdíveis vem desligado (`"ativa": false`) porque o site bloqueia leitura automática.

## Limites honestos

- Erro de tarifa depende de alguém publicar. O radar te avisa minutos depois do post, mas não acha erro que ninguém publicou.
- Erro de tarifa pode ser cancelado pela companhia. Não reserve hotel nem nada sem reembolso até a passagem ser emitida e confirmada.
- O plano grátis do SerpApi tem 250 buscas por mês. O vigia controla a cota sozinho e guarda uma reserva pra confirmar as ofertas boas.
