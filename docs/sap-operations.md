# Operações SAP

A integração SAP não está implementada nesta etapa. O worker atual informa que não está disponível e não reivindica jobs, abre SAP GUI ou executa operações.

A automação futura depende de validação de SAP GUI instalado, versão, SAP GUI Scripting no cliente e servidor, permissões por usuário, sessão interativa, fluxo autorizado e ambiente não produtivo. Nenhuma carga real pode ser usada para validar o worker.

Critérios mínimos para uma futura execução: identificador de job, etapas e tempos, resultado SAP, referência da carga, contagem/totais reconciliados, checksum quando aplicável e verificação independente. Só evidência validada pode mover um job para `succeeded`.
