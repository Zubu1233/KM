# Arquitetura do KM

## Componentes

- Streamlit oferece telas e chama serviços de aplicação.
- PostgreSQL é a fonte persistente para usuários, cargos, solicitações, eventos e evidências.
- O worker será processo independente, separado da sessão web. Nesta versão ele não reivindica nem executa jobs.
- O domínio de medição não depende da interface, do banco ou de SAP GUI.
- O gerador PDF recebe linhas de HH previamente calculadas; não calcula elegibilidade nem horas medidas.

## Concorrência

A tabela `jobs` mantém fila e histórico. O serviço preparado usa `SELECT ... FOR UPDATE SKIP LOCKED` para reivindicar jobs e um índice único parcial impede mais de um job do mesmo tipo em estado `running`. O worker ainda não executa o fluxo SAP. Transações de reivindicação devem ser curtas; operações GUI longas não podem manter locks de linha abertos.

## Estados

`queued -> running -> succeeded | failed | cancelled | reconciliation_required`.
`queued -> cancelled` também é permitido. Sucesso exige pelo menos uma evidência marcada como verificada. A evidência e o critério de verificação ainda devem ser definidos pelo processo de carga.

## Estação local e SAP

O requisito atual assume desenvolvimento e execução na mesma estação Windows, mas não confirma que SAP GUI, conta, sessão ou scripting estejam disponíveis. Automação GUI depende de sessão interativa. A implantação não deve tratar a automação SAP como serviço Windows sem prova de viabilidade; serviços Windows normalmente não interagem com a área de trabalho do usuário. Não há conexão entre máquinas implementada.

## Decisões pendentes

- Fonte, layout e direção dos dados SAP/PostgreSQL.
- Topologia e administração do PostgreSQL.
- Permissões e autenticação externa.
- Política de lease, heartbeat, retomada e idempotência de jobs.
- Especificação detalhada de medição.
