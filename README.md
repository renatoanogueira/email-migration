<div align="right">
  <a href="#english">🇺🇸 English</a> &nbsp;|&nbsp;
  <a href="#português">🇧🇷 Português</a>
</div>

---

## English

### Email Migration

Command-line tool that moves mailboxes from one mail server to another over IMAP, with an audit trail and message-by-message verification. [imapsync](https://imapsync.lamiral.info/) is the copy engine. It never deletes messages.

| Scenario | How |
|---|---|
| One to one | one line per mailbox |
| Many to one | same destination, a different `destination_folder` per line |
| One to many | same source on several lines |
| Domain change | source and destination addresses are independent |
| cPanel to cPanel | `profile = cpanel` on both sides |
| cPanel to SmarterMail | special folders are renamed, login uses `LOGIN` |
| Generic IMAP | `profile = generic` |

Providers that only accept OAuth, such as Google Workspace and Microsoft 365, are not covered.

---

#### Prerequisites

- Docker, **or** Python 3.9+ with `pipx` and [imapsync](https://imapsync.lamiral.info/#install) on `PATH`
- The destination mailboxes already created
- Network access to both IMAP servers

---

#### Installation

```bash
git clone https://github.com/renatoanogueira/email-migration.git
cd email-migration
```

**Docker** (everything included):

```bash
docker build -t email-migration .

mkdir ~/migration && cp examples/config.ini examples/accounts.csv ~/migration/
cd ~/migration && chmod 600 accounts.csv

docker run --rm --user "$(id -u):$(id -g)" -v "$PWD:/data" email-migration check
```

The folder mounted on `/data` keeps the configuration, state and logs after the container exits. Replace `check` with any other command. A server close to both mail servers is faster than a laptop and stores nothing locally.

**pipx** (uses the `imapsync` of the machine):

```bash
pipx install .
email-migration --help
```

---

#### Usage

```bash
email-migration check      # logins, passwords, quota
email-migration plan       # which folder goes where
email-migration dry-run    # simulate
email-migration run        # copy
email-migration verify     # compare message by message
```

| Command | What it does |
|---|---|
| `check` | tests both logins, quota and missing passwords |
| `plan` | shows the folder mapping |
| `dry-run` | simulates the copy |
| `run` | copies the mailboxes; an interrupted run resumes when started again |
| `verify` | compares source and destination by `Message-Id` and `Date` |
| `repair` | appends what `verify` reports as missing, such as identical copies of a message (`--dry` to preview) |
| `status` | done, pending and failed |
| `passwords generate-destination` | creates a random password for each destination mailbox |
| `passwords change-source` | changes source passwords on cPanel |
| `clean` | erases the passwords of verified accounts from `accounts.csv` |

Options: `-c config.ini`, `-a accounts.csv`, `--only USER` (repeatable), `--json`. `run` also takes `--jobs N` and `--all` (incremental pass over accounts already copied). Exit codes: `0` ok, `1` at least one account failed, `2` usage or configuration error.

---

#### Configuration

`config.ini`:

```ini
[source]
host = imap.old.example
port = 993
profile = cpanel

[destination]
host = imap.new.example
port = 993
profile = generic

[options]
jobs = 4
state_dir = state
```

| Key | Meaning |
|---|---|
| `port`, `security` | `993` with `ssl` or `143` with `starttls` |
| `profile` | `generic`, `cpanel` or `smartermail` |
| `verify_tls` | `yes` by default; `no` only for an invalid certificate you trust |
| `cpanel_user` | cPanel account, to change passwords through WHM |
| `jobs` | destination mailboxes copied in parallel (lines sharing one run in sequence) |

`accounts.csv` (mode `600`; `destination_folder` uses `/` for levels):

```csv
source_user,source_password,destination_user,destination_password,destination_folder
john@old.example,,john@new.example,,
sales@old.example,,archive@new.example,,old/sales
support@old.example,,archive@new.example,,old/support
```

---

#### Passwords

The tool needs the password of **both** mailboxes of each line.

- **Destination:** run `passwords generate-destination` before creating the mailboxes and use the generated values, or write the ones you set.
- **Source on cPanel:** `passwords change-source` sets a new password, only after the destination login works. Users lose access with the old one.
- **Any other source:** write the current password in `accounts.csv`, or change it by hand and write the new one.

```bash
export CPANEL_URL=https://server.example:2083 CPANEL_USER=account
read -rs CPANEL_TOKEN && export CPANEL_TOKEN
email-migration passwords change-source --yes
```

With Docker, add `-e CPANEL_URL -e CPANEL_USER -e CPANEL_TOKEN`. For a reseller account use `WHM_URL`, `WHM_USER`, `WHM_TOKEN` and set `cpanel_user`.

---

#### Audit and logs

| File in `state/` | Content |
|---|---|
| `state.json` | current status of each account |
| `audit.jsonl` | one line per event, with timestamp |
| `logs/` | full `imapsync` log of each account |

Status: `pending`, `running` (or interrupted), `error`, `copied`, `verified`. Passwords are never written to these files.

---

#### Security

- `accounts.csv` holds real passwords: keep it out of the repository and run `clean` when done.
- Passwords reach `imapsync` through temporary files with mode `600`, never as arguments.
- TLS certificates and host names are verified by default.
- Logs contain addresses, folder names and message headers: treat them as personal data.

---

#### Known limitations

- Passwords with non-ASCII characters are not accepted.
- Folder names containing `=` are not supported.
- Messages are identified by `Message-Id` and `Date`.
- The automated tests run against Dovecot. The `smartermail` profile comes from real migrations but is not covered by them, and the cPanel API is tested only with simulated responses.

---

#### Running with an AI agent

Paste the prompt from [PROMPT.md](PROMPT.md) into your agent. [AGENTS.md](AGENTS.md) lists the order of the commands and what needs your approval.

---

#### Tests

```bash
python3 -m unittest discover -s tests   # unit tests
bash tests/e2e/run.sh                   # end to end, two throwaway IMAP servers (Docker and openssl)
```

---

#### License

[Apache License 2.0](LICENSE). See [NOTICE](NOTICE).

---

## Português

### Email Migration

Ferramenta de linha de comando que migra caixas de e-mail de um servidor para outro por IMAP, com trilha de auditoria e conferência mensagem a mensagem. O [imapsync](https://imapsync.lamiral.info/) é o motor de cópia. Ela nunca apaga mensagens.

| Cenário | Como |
|---|---|
| Um para um | uma linha por caixa |
| Muitos para um | mesmo destino, um `destination_folder` diferente por linha |
| Um para muitos | mesma origem em várias linhas |
| Troca de domínio | os endereços de origem e destino são independentes |
| cPanel para cPanel | `profile = cpanel` nos dois lados |
| cPanel para SmarterMail | pastas especiais são renomeadas, login por `LOGIN` |
| IMAP genérico | `profile = generic` |

Provedores que só aceitam OAuth, como Google Workspace e Microsoft 365, não são atendidos.

---

#### Pré-requisitos

- Docker, **ou** Python 3.9+ com `pipx` e o [imapsync](https://imapsync.lamiral.info/#install) no `PATH`
- As caixas de destino já criadas
- Acesso de rede aos dois servidores IMAP

---

#### Instalação

```bash
git clone https://github.com/renatoanogueira/email-migration.git
cd email-migration
```

**Docker** (já vem tudo dentro):

```bash
docker build -t email-migration .

mkdir ~/migration && cp examples/config.ini examples/accounts.csv ~/migration/
cd ~/migration && chmod 600 accounts.csv

docker run --rm --user "$(id -u):$(id -g)" -v "$PWD:/data" email-migration check
```

A pasta montada em `/data` guarda a configuração, o estado e os logs depois que o container termina. Troque `check` por qualquer outro comando. Um servidor próximo dos dois servidores de e-mail é mais rápido que um notebook e não guarda nada na sua máquina.

**pipx** (usa o `imapsync` da máquina):

```bash
pipx install .
email-migration --help
```

---

#### Uso

```bash
email-migration check      # logins, senhas, cota
email-migration plan       # que pasta vai para onde
email-migration dry-run    # simula
email-migration run        # copia
email-migration verify     # compara mensagem a mensagem
```

| Comando | O que faz |
|---|---|
| `check` | testa os dois logins, a cota e as senhas que faltam |
| `plan` | mostra o mapeamento de pastas |
| `dry-run` | simula a cópia |
| `run` | copia as caixas; uma execução interrompida retoma ao rodar de novo |
| `verify` | compara origem e destino por `Message-Id` e `Date` |
| `repair` | acrescenta o que o `verify` apontou como faltando, como cópias idênticas de uma mensagem (`--dry` para prever) |
| `status` | o que foi feito, está pendente ou falhou |
| `passwords generate-destination` | cria uma senha aleatória para cada caixa de destino |
| `passwords change-source` | troca as senhas de origem no cPanel |
| `clean` | apaga do `accounts.csv` as senhas das contas conferidas |

Opções: `-c config.ini`, `-a accounts.csv`, `--only USUARIO` (repetível), `--json`. O `run` aceita ainda `--jobs N` e `--all` (passada incremental nas contas já copiadas). Códigos de saída: `0` ok, `1` alguma conta falhou, `2` erro de uso ou de configuração.

---

#### Configuração

`config.ini`:

```ini
[source]
host = imap.old.example
port = 993
profile = cpanel

[destination]
host = imap.new.example
port = 993
profile = generic

[options]
jobs = 4
state_dir = state
```

| Chave | Significado |
|---|---|
| `port`, `security` | `993` com `ssl` ou `143` com `starttls` |
| `profile` | `generic`, `cpanel` ou `smartermail` |
| `verify_tls` | `yes` por padrão; `no` só para certificado inválido em que você confia |
| `cpanel_user` | conta cPanel, para trocar senhas pelo WHM |
| `jobs` | caixas de destino copiadas em paralelo (linhas da mesma caixa rodam em sequência) |

`accounts.csv` (modo `600`; `destination_folder` usa `/` para os níveis):

```csv
source_user,source_password,destination_user,destination_password,destination_folder
john@old.example,,john@new.example,,
sales@old.example,,archive@new.example,,old/sales
support@old.example,,archive@new.example,,old/support
```

---

#### Senhas

A ferramenta precisa da senha das **duas** caixas de cada linha.

- **Destino:** rode `passwords generate-destination` antes de criar as caixas e use os valores gerados, ou escreva as senhas que você definiu.
- **Origem em cPanel:** `passwords change-source` define uma senha nova, só depois de o login no destino funcionar. O usuário perde o acesso com a antiga.
- **Outra origem:** escreva a senha atual no `accounts.csv`, ou troque à mão e escreva a nova.

```bash
export CPANEL_URL=https://server.example:2083 CPANEL_USER=account
read -rs CPANEL_TOKEN && export CPANEL_TOKEN
email-migration passwords change-source --yes
```

No Docker, acrescente `-e CPANEL_URL -e CPANEL_USER -e CPANEL_TOKEN`. Para revenda, use `WHM_URL`, `WHM_USER`, `WHM_TOKEN` e preencha `cpanel_user`.

---

#### Auditoria e logs

| Arquivo em `state/` | Conteúdo |
|---|---|
| `state.json` | situação atual de cada conta |
| `audit.jsonl` | uma linha por evento, com data e hora |
| `logs/` | log completo do `imapsync` de cada conta |

Situações: `pending`, `running` (ou interrompida), `error`, `copied`, `verified`. Senhas nunca são gravadas nesses arquivos.

---

#### Segurança

- `accounts.csv` guarda senhas reais: deixe fora do repositório e rode `clean` ao terminar.
- As senhas chegam ao `imapsync` por arquivos temporários modo `600`, nunca como argumento.
- Certificado TLS e nome do servidor são verificados por padrão.
- Os logs têm endereços, nomes de pastas e cabeçalhos: trate como dado pessoal.

---

#### Limitações conhecidas

- Senhas com caracteres fora do ASCII não são aceitas.
- Nomes de pasta com `=` não são suportados.
- As mensagens são identificadas por `Message-Id` e `Date`.
- Os testes automáticos rodam contra Dovecot. O perfil `smartermail` vem de migrações reais, mas não é coberto por eles, e a API do cPanel só é testada com respostas simuladas.

---

#### Rodando com um agente de IA

Cole no agente o prompt do [PROMPT.md](PROMPT.md). O [AGENTS.md](AGENTS.md) traz a ordem dos comandos e o que precisa da sua aprovação.

---

#### Testes

```bash
python3 -m unittest discover -s tests   # testes unitários
bash tests/e2e/run.sh                   # ponta a ponta, dois servidores IMAP descartáveis (Docker e openssl)
```

---

#### Licença

[Apache License 2.0](LICENSE). Veja o [NOTICE](NOTICE).
