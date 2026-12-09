# Operação contínua local do KM no Windows

## Dependências e limites atuais

- PostgreSQL 18 deve estar em execução como serviço `postgresql-x64-18`; KM usa `km_app` no banco `km`.
- Alembic deve estar na revisão aprovada antes da inicialização.
- `.env` precisa existir na raiz. Não mostre o conteúdo, URL, senha ou outras credenciais.
- Streamlit fica limitado a `127.0.0.1:8501`. Nenhuma configuração de acesso remoto foi alterada.
- O worker é inativo. Nenhuma operação SAP está habilitada.
- Não há tarefa agendada. A inicialização automática pelo Agendador do Windows aguarda aprovação de política operacional.

## Inicializar

Abra PowerShell no projeto. A rotina confere o serviço PostgreSQL, `.env`, identidade/revisão do banco e evita uma segunda instância. Ela fica em primeiro plano para que o encerramento possa ser feito com `Ctrl+C`:

```powershell
Set-Location 'C:\Users\thete\Desktop\KM'
.\scripts\start_km.ps1
```

O servidor só escuta loopback. Acesse `http://127.0.0.1:8501`. Se a janela do terminal for fechada, o processo também termina. Não inicie Streamlit por outro comando enquanto essa rotina estiver em execução.

## Encerrar e recuperar após reinício

Na janela de `start_km.ps1`, pressione `Ctrl+C` e aguarde o retorno do prompt. Confirme a parada com:

```powershell
try { (Invoke-WebRequest -UseBasicParsing 'http://127.0.0.1:8501/_stcore/health' -TimeoutSec 3).StatusCode } catch { 'KM parado' }
```

Após reinício do Windows, confirme `Get-Service postgresql-x64-18`. Se o serviço estiver parado, siga o procedimento de serviço autorizado; não altere firewall ou `pg_hba.conf`. Execute novamente `start_km.ps1`. O script não inicia o PostgreSQL automaticamente nem altera seu tipo de inicialização.

## Monitoramento e diagnóstico

Verificação manual de banco e endpoint:

```powershell
.\.venv\Scripts\python.exe .\scripts\check_km.py
```

Pré-verificação de banco sem exigir Streamlit já iniciado:

```powershell
.\.venv\Scripts\python.exe .\scripts\check_km.py --database-only
```

As verificações registram eventos genéricos em `logs/km.log`, com rotação de 2 MB e até cinco arquivos. Consulte serviço PostgreSQL, revisão Alembic, saúde HTTP e eventos locais. O terminal do Streamlit contém detalhes de execução; não copie saída bruta para tickets sem revisão/redação. Os logs operacionais omitem exceções e não registram credenciais.

## Backup e recuperação

Consulte [backup-policy.md](backup-policy.md) e [backup-restore.md](backup-restore.md) para a política aprovada, capacidade, cópias externas e recuperação. A rotina de seis horas ainda não foi agendada e retenção não foi ativada. O fluxo cifrado requer provisionar certificado e reforçar autenticidade do conteúdo. `km_restore_test` é o destino de ensaios; preserve seus dados.

## Funcionalidades e controles

| Área | Situação | Limite |
| --- | --- | --- |
| Login e papéis | Aplicados também nos serviços | Sem MFA, bloqueio de tentativas ou expiração por inatividade |
| Solicitações | Persistidas e protegidas por papel | Nenhum worker executa SAP |
| Medição | Tela demonstrativa e bloqueada | Não calcular até regras de negócio serem aprovadas |
| Relatórios | PDF/ZIP de CSV normalizado com HH fornecidas | Não calcula dados SAP |
| Importação Excel | Módulo preparatório | Sem fluxo operacional |

Manter o acesso remoto inalterado e a aplicação em loopback. Nenhuma porta externa foi aberta.
