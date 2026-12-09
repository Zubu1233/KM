# Backup e recuperação

Os parâmetros aprovados (intervalo de 6 horas, retenção de 90 dias, RPO pretendido de 6 horas e RTO pretendido de 4 horas), estimativa de capacidade, destinos disponíveis e medições reais estão em [backup-policy.md](backup-policy.md).

## Criar backup custom

O fluxo operacional preparado é `scripts/continuous_backup.py`, depois de provisionar um certificado público e aprovar um destino persistente fora do repositório e de `AppData\Temp`:

```powershell
$BackupDir = 'D:\KM-backups'
.\.venv\Scripts\python.exe .\scripts\continuous_backup.py `
  --directory $BackupDir `
  --recipient-certificate 'D:\KM-keys\km-backup-recipient.cer' `
  --retention-days 90
```

O cliente observado foi `pg_dump 18.7`; o helper exige a versão principal 18, usa `-Fc`, verifica com `pg_restore --list`, calcula SHA-256 e cria manifesto JSON com data UTC, duração, tamanho e resultado. ACL limita os arquivos ao usuário Windows atual. A senha usa `.pgpass` temporário com ACL e não aparece em argumentos ou logs. O exemplo usa `D:` apenas como staging local; a política confirma que não é cópia fisicamente independente.

O fluxo de operação contínua cifrado é `scripts/continuous_backup.py`; requer certificado destinatário operacional, registra manifesto/checksum e histórico. Retenção é apenas prévia por padrão. A opção `--apply-retention` não deve ser usada até ativação aprovada. Nenhuma tarefa está agendada.

## Descriptografar e restaurar

Para restauração lógica no mesmo servidor, um DBA provisiona um banco vazio `km_recovery_*` como `km_app`. Descriptografe um `.dump.gcm` para uma cópia de trabalho ACL-restrita com `scripts/cms_backup.ps1 -Mode Unprotect` e então:

```powershell
.\.venv\Scripts\python.exe .\scripts\restore_database.py `
  --dump 'D:\KM-recovery\km-recovery.dump' `
  --target-database km_recovery_YYYYMMDD
```

O restore verifica `pg_restore --list`, SHA-256, identidade e proprietário `km_app`, destino vazio e clientes PostgreSQL 18; aplica `--no-owner --no-privileges --single-transaction`. Não use `km_restore_test` já preenchido nem restaure sobre o banco operacional existente.

Em outro computador, após preparar Windows, PostgreSQL 18, código e `.env` de forma segura, o DBA cria role `km_app` sem `CREATEDB` e banco vazio `km` de propriedade de `km_app`. Para restaurar nessa instalação nova, use explicitamente `--target-database km --allow-empty-km-target`. O modo só prossegue se `km` estiver vazio; no computador atual o banco `km` não está vazio e o restore será recusado.

Depois da restauração, conferir revisão Alembic, tabelas, contagens e constraints/FKs, executar `check_km.py`, autenticar com usuário autorizado e confirmar permissões antes de liberar acesso. Preserve a origem e os backups originais até aprovação do responsável. Não execute downgrade.

## Ensaios

`scripts/verify_backup_restore.py --target-database km_restore_test --work-directory 'D:\KM-recovery-validation'` cria dump temporário fora de `AppData\Temp`, restaura em schema isolado no banco de teste, compara contagens e valida constraints sem modificar schemas públicos nem o banco original. O diretório de trabalho deve existir e estar fora do repositório e de pastas temporárias; arquivos temporários criados pelo ensaio são removidos ao final. O banco de teste e seus dados públicos ficam preservados.

Não coloque a única cópia no computador do KM. Os volumes locais disponíveis, criptografia, cópia fisicamente independente, gestão da chave, proteção contra ransomware e lacunas do RPO/RTO estão descritos em [backup-policy.md](backup-policy.md). A proposta de custódia de chave está em [key-custody-proposal.md](key-custody-proposal.md).
