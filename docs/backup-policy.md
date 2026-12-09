# Política técnica de backup e recuperação do KM

## Parâmetros aprovados

| Parâmetro | Política |
| --- | --- |
| Frequência pretendida | Um backup completo a cada 6 horas, quatro por dia |
| Retenção | 90 dias, aproximadamente 360 pontos completos e válidos |
| RPO pretendido | Até 6 horas, condicionado à conclusão dos backups e disponibilidade de uma cópia válida |
| RTO pretendido | Até 4 horas para recuperação completa e validação |
| Agendamento nesta etapa | Desativado; nenhuma tarefa foi criada |
| Limpeza automática nesta etapa | Desativada; nenhuma limpeza foi executada |

Um ponto conta para retenção somente se tiver dump completo, validação `pg_restore --list`, checksum correto e manifesto íntegro marcado como sucesso. Um arquivo parcial, sem manifesto ou com checksum divergente não é ponto válido nem candidato à limpeza. A limpeza requer um novo backup verificado, mantém pelo menos esse ponto válido e só considera arquivos vencidos pela política. Falha de backup termina a execução antes de qualquer retenção. O mecanismo exige `--apply-retention`; não foi ativado.

## Formato, validação e registro

O fluxo usa PostgreSQL `pg_dump -Fc` com usuário `km_app`, sem incluir a senha em argumentos. `scripts/postgres_tools.py` usa um `.pgpass` temporário protegido por ACL e exige cliente principal 18. O ambiente medido tem `pg_dump 18.7` e `pg_restore 18.7`, compatíveis com o servidor PostgreSQL 18.7.

O backup em arquivo custom é validado com `pg_restore --list`; o SHA-256 é calculado depois da criação. Cada backup criptografado concluído recebe manifesto JSON com formato, versão dos clientes, início/fim UTC, duração, tamanho, checksum e resultado. O histórico `backup-history.jsonl` registra execuções e resultados de retenção. Eventos operacionais em `logs/km.log` usam rotação de 2 MB com cinco cópias e não incluem URLs ou segredos.

O helper preparado usa AES-256-GCM por bloco, nonce de 96 bits construído com prefixo aleatório por arquivo e contador crescente, tag de 128 bits e RSA-OAEP-SHA256 para proteger a chave de dados. O cabeçalho (chave encapsulada, prefixo e tamanho do bloco) é associado como AAD a cada bloco. `Validate` verifica somente estrutura; a autenticidade só é confirmada na descriptografia. O fluxo foi validado com dump real de teste, certificado efêmero e comparação SHA-256. Não há certificado operacional nem rotina agendada.

## Frequência, RPO e pontos de recuperação

Uma execução futura pode iniciar a cada seis horas (quatro horários diários separados por seis horas). Horários exatos, fuso, compensação de suspensão/indisponibilidade e notificações de falha devem ser definidos na ativação. A retenção é por idade de pontos válidos, não por apagar cegamente os 360 arquivos mais antigos.

O RPO de seis horas é condicional: um backup falho ou atrasado além do intervalo viola o objetivo. Cópia local sozinha não preserva esse RPO contra perda do computador. Para RPO de seis horas contra perda da máquina, cada ponto precisa chegar a uma segunda localização independente dentro do mesmo intervalo. Não há WAL/PITR contínuo preparado; a recuperação se limita ao último dump completo transferido e validado.

## Capacidade medida e estimativa

Medições em 2026-12-09, sem ler credenciais:

- Banco `km`: **9.008.831 bytes** (aprox. 8,59 MiB).
- Último dump custom completo medido: **16.720 bytes** (aprox. 16,3 KiB), com poucos registros; não representa a taxa futura de crescimento.
- Cliente `pg_dump` e `pg_restore`: **18.7**.
- Espaço disponível: `C:` fixo, **72,13 GiB**; `D:` fixo, **1,819 TiB**; `E:` removível, **não pronto**.

Para planejamento conservador usei o tamanho físico atual do banco, sem presumir a taxa de compressão do dump:

| Estimativa | Um conjunto de 360 | Dois conjuntos independentes |
| --- | ---: | ---: |
| Tamanho atual como proxy | 3,02 GiB | 6,04 GiB |
| Banco crescendo 100% | 6,04 GiB | 12,08 GiB |
| Mais 30% de margem | **7,85 GiB** | **15,71 GiB** |

Essa estimativa cobre os arquivos de dados de backup; não inclui cópias do sistema operacional, instaladores, relatórios, logs extensos nem margem para crescimento acima de 100%. O dump custom atual daria apenas 5,74 MiB para 360 pontos pelo tamanho observado, mas esse número não deve orientar compra ou capacidade operacional. Recalcular mensalmente com o tamanho real do maior backup e crescimento observado.

## Destinos e proteção disponíveis

`C:` e `D:` são volumes fixos acessíveis nesta máquina. `D:` tem espaço suficiente para a estimativa local, mas não foi possível confirmar se é outro disco físico; outra partição no mesmo computador não é cópia independente. `E:` é removível, mas estava indisponível/não pronto. Não foi encontrado destino externo pronto nem compartilhamento de rede confirmado. Nenhum serviço de nuvem foi contratado ou usado.

O estado BitLocker de `C:` e `D:` não pôde ser consultado sem direitos administrativos; a criptografia de volume está **não verificada**. Um artefato de dump de um ensaio anterior ainda existe em `AppData\Local\Temp`; não foi criado por esta etapa, não é destino operacional e permanece intacto para cumprir a restrição de não apagar backups. Não incluí-lo na política nem na estimativa de cópias válidas.

Portanto, **não existe atualmente um destino independente validado**. Não trate `D:` como proteção contra ransomware ou perda do computador. Planejar um dispositivo físico separado, criptografado e desconectado após a cópia, ou armazenamento organizacional imutável aprovado. Separar certificado privado/chave da mídia de backup. Nunca guardar novos backups operacionais em `.venv`, `.git` ou `AppData\Temp`; o repositório e o volume de sistema não são destino de backup.

## Procedimentos de recuperação

### Mesmo computador

1. Registrar incidente e manter o banco original intacto; interromper novas gravações conforme decisão operacional.
2. Validar o serviço PostgreSQL e selecionar dump/manifesto válidos; conferir checksum registrado fora da mídia.
3. Descriptografar para arquivo de trabalho protegido por ACL. Um DBA provisiona um banco vazio `km_recovery_*`, propriedade de `km_app`.
4. Restaurar com `restore_database.py`, que usa `--no-owner`, `--no-privileges` e `--single-transaction`; valida nome, identidade, propriedade e destino vazio.
5. Conferir contagens, revisão Alembic, constraints/FKs, autenticação e aplicação com `check_km.py` antes de liberar usuários.

### Outro computador

1. Provisionar Windows atualizado e disco protegido; instalar PostgreSQL 18.7 e Python suportado, sem publicar portas nem mudar `pg_hba.conf`. Instalar o código KM de uma origem confiável.
2. Um DBA conecta-se localmente ao banco de manutenção PostgreSQL e cria role/database:

   ```sql
   CREATE ROLE km_app LOGIN;
   ```

   Depois, no `psql` interativo, executar `\password km_app` para definir a senha sem colocá-la em SQL salvo, e criar `CREATE DATABASE km OWNER km_app;`. Não conceder `CREATEDB` a `km_app`.

3. Criar ambiente virtual e dependências pelo procedimento aprovado. Executar `scripts/configure_database.py`; ele solicita a senha de `km_app` localmente com entrada oculta e escreve `.env`. Não copiar `.env` antigo sem canal protegido.
4. Recuperar PFX e senha por canais separados, descriptografar o dump para diretório de trabalho persistente protegido fora de `AppData\Temp` e validar SHA-256.
5. Restaurar com `restore_database.py --target-database km --allow-empty-km-target`. O modo exige destino novo/vazio e proprietário `km_app`; no computador original, o banco operacional não está vazio e será recusado.
6. Conferir tabelas, contagens, Alembic, CHECK/FKs, autenticação e permissões. Iniciar com `scripts/start_km.ps1`, verificar saúde local e liberar usuários somente após aprovação.

O certificado PFX e sua senha devem ser recuperáveis por canais independentes e testados. Perder o PFX/senha torna os arquivos cifrados irrecuperáveis.

## Tempos reais e RTO

Ensaio com banco pequeno, em computador e ambiente já provisionados:

| Etapa medida | Duração |
| --- | ---: |
| `pg_dump` custom, SHA e validação inicial | 0,716 s |
| Extração SQL com `pg_restore` | 0,059 s |
| Restauração em schema temporário de `km_restore_test` | 0,392 s |
| Contagens, migração e integridade | 0,653 s |
| Backup até validação do schema de recuperação | **2,602 s** |
| Inicialização testada do Streamlit | aprox. 10,8 s |
| Preparar/reinstalar Windows e PostgreSQL | Não medido |
| Provisionar role/banco, recuperar chave e recriar `.env` | Não medido |
| Instalar código/dependências e validar administrador no host novo | Não medido |

Um restore completo anterior para o banco vazio `km_restore_test` foi concluído em aproximadamente 2,4 s com dump de 16,7 KiB. Os tempos são de um conjunto mínimo de dados e não incluem transferência da cópia externa nem autenticação completa no host restaurado. Eles **não comprovam RTO completo de quatro horas**. Medir novamente com volume de dados representativo e exercício em computador independente.

## Ativação futura, ainda não autorizada

Antes de qualquer agendamento, aprovar e testar: certificado/chave e procedimento de recuperação; destino local e cópia independente; capacidade dimensionada; assinatura/AEAD; horários/fuso; execução como conta Windows dedicada; ausência de sobreposição; alerta de falha; retenção; permissões e resposta a ransomware. Depois, em solicitação separada, configurar Agendador do Windows a cada seis horas, executar primeiro em modo sem limpeza, revisar manifestos e só então autorizar `--apply-retention`. **Esta política não criou nem ativou tarefa automática.**
