# Instructions for AI agents

Read `README.md` first: it has installation, configuration, commands and limitations.

## Operating a migration
1. Ask the operator for what is missing; never invent hosts, accounts or passwords.
2. Create `config.ini` and `accounts.csv` (`chmod 600`) from `examples/`, in a folder outside the repository.
3. Run in this order, reading the output of each step: `check`, `plan`, `dry-run`, `run`, `verify`.
4. `verify` reports missing messages: run `repair --dry`, then `repair`, then `verify` again.
5. Finish with `status` and report to the operator what is done, pending and failed.

Use `--json` to read results. Exit codes: 0 ok, 1 at least one account failed, 2 usage or configuration error.

## Ask before
- `passwords change-source --yes`: users lose access with their old password.
- `clean --yes`: erases passwords from `accounts.csv`, including generated ones.
- Changing DNS or MX records (outside the scope of this tool).

## Never
- Print, log or commit passwords, `accounts.csv`, `config.ini` or the `state/` folder.
- Add imapsync flags that delete messages.
- Set `verify_tls = no` without telling the operator.

## Changing the code
Python 3.9+, standard library only. Run `python3 -m unittest discover -s tests` and `bash tests/e2e/run.sh`.
