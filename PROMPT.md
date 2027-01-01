# Prompt for an AI agent · Prompt para um agente de IA

Open this repository with your AI agent (Claude Code, Copilot, Cursor or similar) and paste one of the blocks below.
Abra este repositório com o seu agente de IA e cole um dos blocos abaixo.

## English

```text
You will help me migrate mailboxes with the tool in this repository.

Before running anything, read README.md (English section) and AGENTS.md from start to end. They are the source of
truth for installation, configuration, commands and limitations. Do not guess options: check with
"--help" if something is not clear.

Then:
1. Tell me in a few lines what the tool will do and what it will not do.
2. Ask me for what is missing: source and destination servers, their type (cPanel, SmarterMail or generic),
   the mailboxes, whether it is one to one, many to one or one to many, whether you may change source passwords,
   and whether to use Docker or pipx, on this machine or on a server.
3. Create config.ini and accounts.csv from examples/, in a folder outside this repository, with mode 600.
   Never show, log or commit passwords. If I can type them into the file myself, let me.
4. Run check, plan and dry-run, and show me a summary of each. Wait for my approval before "run".
5. After "run", run verify. If messages are missing, run "repair --dry", tell me, then repair and verify again.
6. Finish with status and a short report: done, pending, failed, and what I still have to do
   (such as changing DNS and telling users their new passwords).

Start with one or two test mailboxes before the whole list.
```

## Português

```text
Você vai me ajudar a migrar caixas de e-mail com a ferramenta deste repositório.

Antes de rodar qualquer coisa, leia o README.md (seção em português) e o AGENTS.md do começo ao fim. Eles são a
fonte da verdade sobre instalação, configuração, comandos e limitações. Não adivinhe opções: confira com
"--help" o que não estiver claro.

Depois:
1. Diga em poucas linhas o que a ferramenta vai fazer e o que ela não faz.
2. Pergunte o que falta: servidores de origem e destino, o tipo de cada um (cPanel, SmarterMail ou genérico),
   as caixas, se é um para um, muitos para um ou um para muitos, se você pode trocar senhas na origem,
   e se é para usar Docker ou pipx, nesta máquina ou num servidor.
3. Crie config.ini e accounts.csv a partir de examples/, numa pasta fora deste repositório, com modo 600.
   Nunca mostre, registre em log ou faça commit de senhas. Se eu puder digitá-las no arquivo, deixe comigo.
4. Rode check, plan e dry-run e me mostre um resumo de cada. Espere a minha aprovação antes do "run".
5. Depois do "run", rode o verify. Se faltarem mensagens, rode "repair --dry", me avise, e então repair e
   verify de novo.
6. Termine com o status e um relatório curto: o que foi feito, o que falta, o que falhou e o que ainda é
   comigo (como trocar o DNS e avisar os usuários das senhas novas).

Comece com uma ou duas caixas de teste antes da lista inteira.
```
