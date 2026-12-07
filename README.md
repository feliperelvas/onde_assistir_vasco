# Onde assistir o Vasco

Bot de Telegram que avisa **onde assistir os jogos do time profissional do Vasco** no Campeonato
Brasileiro, na Copa do Brasil, na Copa Sul-Americana e no Campeonato Carioca. Roda sozinho e de
graça no GitHub Actions: sem servidor e sem banco de dados.

Os jogos da Sul-Americana trazem data, horário, fase e estádio, mas ainda sem a transmissão
("Não informado"). O Carioca vem da tabela oficial da FERJ. Enquanto ela é preliminar, o jogo
aparece com os dois dias possíveis ("13 ou 14/01, horário a definir"), e o bot avisa quando a
data, o horário e a transmissão forem definidos.

## O que o bot faz

**Avisa mudanças no calendário** — rodada nova, jogo remarcado, troca de transmissão ou de
estádio:

```
🔔 Calendário do Vasco atualizado

🔔 Botafogo x Vasco
🏆 Brasileirão · Série A — rodada 29
• horário: 20:30 → 21:30
• transmissão: Amazon Prime → Amazon Prime, Globo
🕐 07/10 (qua) 21:30
```

**Lembra no dia do jogo**, pela manhã:

```
📅 Hoje tem Vasco!

⚽ Botafogo x Vasco
🏆 Brasileirão · Série A — rodada 29
🕐 20:30 (horário de Brasília)
🏟 Nilton Santos — Rio de Janeiro, RJ
📺 Amazon Prime
```

**Toda segunda, manda os jogos da semana** (de segunda a domingo):

```
🗓 Semana do Vasco (16/11 a 22/11) — 2 jogos

⚽ Vasco x Internacional
🏆 Brasileirão · Série A — rodada 35
🕐 19/11 (qui) 19:30
🏟 São Januário — Rio de Janeiro, RJ
📺 Premiere, Sportv

⚽ Red Bull Bragantino x Vasco
...
```

No resto do tempo, fica calado. Só entram jogos do time profissional masculino.

## Como usar o seu

1. **Faça um fork** deste repositório.
2. **Crie o bot.** No Telegram, fale com [@BotFather](https://t.me/BotFather) e mande `/newbot`.
   Ele devolve um token no formato `123456789:AAE...`.
3. **Mande qualquer mensagem para o seu bot** (ele não pode escrever para você antes disso).
4. **Descubra o `chat_id`.** Abra `https://api.telegram.org/bot<TOKEN>/getUpdates` no navegador,
   trocando `<TOKEN>` pelo seu, e copie o número em `"chat":{"id":...}`.
5. **Cadastre os secrets** em **Settings → Secrets and variables → Actions → New repository
   secret**:

   | Secret | Valor |
   |---|---|
   | `TELEGRAM_BOT_TOKEN` | o token do passo 2 |
   | `TELEGRAM_CHAT_ID` | o id do passo 4 |
   | `APININJAS_KEY` | chave grátis da [API Ninjas](https://api-ninjas.com), para a Sul-Americana |

6. **Teste**: em **Actions → Onde assistir o Vasco → Run workflow**, escolha `testar` e desmarque
   `dry_run`. Deve chegar uma mensagem de confirmação no Telegram.

A partir daí o bot roda sozinho duas vezes por dia, mais o lembrete de manhã (e, na segunda,
o resumo da semana).

## Rodando localmente

```bash
pip install -r requirements-dev.txt
export PYTHONPATH=src            # no PowerShell: $env:PYTHONPATH = "src"

python -m vascotv sync --dry-run       # busca o calendário e mostra as mudanças
python -m vascotv lembrete --dry-run   # mostra o lembrete de hoje, se houver jogo
python -m vascotv semana --dry-run     # mostra os jogos desta semana
pytest
```

Com `--dry-run` nada é enviado nem gravado. Para incluir a Sul-Americana, exporte `APININJAS_KEY`.
Para enviar de verdade, exporte também `TELEGRAM_BOT_TOKEN` e `TELEGRAM_CHAT_ID` e rode sem a flag.

## Privacidade

O token do bot e o `chat_id` ficam só nos secrets do GitHub: não estão em nenhum arquivo nem no
histórico, e o bot nunca os escreve no log. A pasta `data/` guarda apenas o calendário público
dos jogos.
