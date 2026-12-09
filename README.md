# KM

Aplicação local para medição de contratos, relatórios PDF e acompanhamento de futuras atualizações SAP. A versão atual não executa automação SAP nem calcula medições: as regras detalhadas ainda não foram aprovadas.

## Estado implementado

- Interface Streamlit com autenticação local e perfis técnicos `admin`, `operator` e `reader`.
- Modelos SQLAlchemy e migração inicial para PostgreSQL: usuários, cargos, solicitações, eventos e evidências.
- Solicitações de atualização persistidas e histórico consultável. Nenhum worker SAP está habilitado.
- Geração em memória de um PDF por empresa/plataforma a partir de CSV UTF-8 normalizado com HH já calculadas.
- Cargos sem mapeamento aprovado aparecem como “Não informado”, com aviso.
- Medição permanece bloqueada até que as regras detalhadas sejam aprovadas.

## Preparação local

Requisitos: Python 3.14 validado nesta estação e PostgreSQL acessível. Não reutilize o `.venv` de outra cópia.

1. Configure `KM_DATABASE_URL` no ambiente local ou em `.env` (não versionado). O formato é `postgresql+psycopg://USUARIO:SENHA@HOST:PORTA/BANCO`; não coloque credenciais em comandos compartilhados, tickets ou Git.
2. Aplique o esquema: `.venv\Scripts\alembic.exe upgrade head`.
3. Crie o primeiro administrador: `.venv\Scripts\python.exe -m km.cli create-admin admin`. A senha é solicitada sem eco no terminal.
4. Inicie a interface somente no endereço local: `.venv\Scripts\streamlit.exe run app.py --server.address 127.0.0.1`.

Se o pacote não estiver instalado no ambiente virtual: `.venv\Scripts\python.exe -m pip install -e ".[dev]"`. Esta instrução não foi executada durante esta etapa.

## Relatório PDF

O CSV precisa estar em UTF-8, separado por vírgulas, com cabeçalhos `empresa,plataforma,cargo,hh`. O campo `hh` deve conter valores já calculados e aprovados, usando ponto decimal. O importador não aplica regras de medição.

Administradores mantêm cargos canônicos e mapeamentos de rótulos recebidos. O sistema não infere equivalência entre cargos.

## Runbook operacional

Consulte [`docs/operations.md`](docs/operations.md) para inicializacao, encerramento controlado, recuperação após reinício, diagnóstico e matriz de funcionalidades. `scripts/start_km.ps1` confere o serviço PostgreSQL, valida o banco e impede instâncias duplicadas; execute Streamlit somente em `127.0.0.1`.

Verifique disponibilidade local com `.\.venv\Scripts\python.exe .\scripts\check_km.py`. O monitor registra eventos sem credenciais em `logs/km.log`, com rotação de 2 MB e cinco arquivos.

Para backup cifrado e recuperação, consulte [`docs/backup-restore.md`](docs/backup-restore.md) e [`docs/key-custody-proposal.md`](docs/key-custody-proposal.md). `scripts/continuous_backup.py` prepara contêineres AES-256-GCM com certificado destinatário. Retenção continua opt-in; não há certificado operacional nem tarefas agendadas.

## Testes e qualidade

```powershell
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\ruff.exe check .
```

## Segurança, integridade e backup

Autorização é aplicada na camada de serviços e novamente refletida na interface. Os papéis válidos são `admin`, `operator` e `reader`; admin administra usuários/cargos, operator trabalha com solicitações e reader consulta somente as próprias. A migração incremental `0002_integrity_checks` acrescenta CHECK constraints sem alterar a migração inicial.

Para fazer backup e verificar a restauração, consulte [`docs/backup-restore.md`](docs/backup-restore.md). Os scripts `scripts/backup_database.py`, `scripts/verify_backup_restore.py` e `scripts/restore_database.py` usam `km_app`; restauração completa exige um banco de recuperação vazio provisionado previamente. Não restaure sobre `km`.

Os parâmetros aprovados de frequência, retenção, RPO/RTO, capacidade e destino estão em [`docs/backup-policy.md`](docs/backup-policy.md). A cada seis horas e retenção de 90 dias estão apenas preparados: nenhum agendamento ou limpeza foi ativado.

Eventos operacionais são gravados em `logs/km.log` com rotação e filtros de segredo. Esse log não é trilha de auditoria imutável. Consulte [`docs/security.md`](docs/security.md) e [`docs/operations.md`](docs/operations.md) para controles e operação local.

## Segurança e acesso remoto

A aplicação não configura HTTPS, identidade externa ou implantação pública. Mantenha-a em loopback até aprovar uma arquitetura de acesso remoto. Consulte `docs/security.md` e `docs/remote-access.md` antes de qualquer publicação.
