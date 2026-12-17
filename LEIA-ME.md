# Vigia de passagens

Procura, de hora em hora, passagens saindo de Guarulhos (GRU) e Congonhas (CGH) para qualquer destino, nos próximos 8 meses, e manda um push no celular quando uma rota está bem abaixo do preço normal dela. Tudo de graça.

## Instalar (uns 15 minutos, no computador)

**1. App de notificação no celular.** Instale o **ntfy** (Android ou iPhone). Toque em "+" e assine um tópico com um nome difícil de adivinhar, tipo `nathan-voos-8k2q7x`. Quem souber o nome recebe os avisos, então não use algo óbvio.

**2. Chave da API de preços.** Crie conta grátis em travelpayouts.com, entre no programa **Aviasales** e copie o token em Profile > API token.

**3. GitHub.** Crie conta em github.com, depois um repositório novo **privado** chamado `vigia-passagens`. Use "uploading an existing file" e arraste todo o conteúdo desta pasta (incluindo a pasta `.github` e a `data`).

**4. Segredos.** No repositório: Settings > Secrets and variables > Actions > New repository secret. Crie dois:
- `TRAVELPAYOUTS_TOKEN` com o token do passo 2
- `NTFY_TOPIC` com o nome do tópico do passo 1

**5. Testar.** Aba Actions > "Vigia de passagens" > Run workflow, marque "Só mandar uma notificação de teste". Deve chegar um push no celular. Depois rode de novo sem marcar, pra fazer a primeira busca.

Pronto. A partir daí roda sozinho de hora em hora.

## Como ele decide o que é barato

Cada rota (ex.: GRU → Lisboa, ida e volta) ganha um histórico do menor preço de cada dia. Depois de 5 dias de histórico, ele avisa quando o preço cai **30% ou mais** abaixo da mediana. Antes disso, compara com os outros meses da mesma rota e só avisa com queda de **40%**. Não repete o mesmo aviso por 7 dias, a menos que caia mais 5%.

Nos primeiros dias pode vir pouca coisa. Fica mais esperto com o tempo.

## Ajustes (arquivo `config.json`)

- `desconto_minimo`: 0.30 = 30%. Suba pra 0.40 se vier aviso demais.
- `max_escalas`: 1. Ponha 0 pra só voo direto.
- `estadia_min_dias` / `estadia_max_dias`: duração da viagem de ida e volta.
- `meses_a_frente`: quantos meses à frente procurar.
- `destinos_ignorados`: códigos que você não quer, ex. `["POA", "REC"]`.
- `tipos`: tire `"so_ida"` se só quiser ida e volta.

## Limites honestos

- Os preços vêm do cache do Aviasales: são preços que outras pessoas viram nas últimas 48h, não uma consulta ao vivo na companhia. Erro de tarifa às vezes some antes de aparecer aqui. Sempre confira no link antes de comprar.
- O GitHub pode atrasar a execução alguns minutos em horários de pico.
- Se o repositório ficar 60 dias sem nenhuma atividade, o GitHub pausa o agendamento. Como o vigia salva o histórico toda hora, isso não deve acontecer.
