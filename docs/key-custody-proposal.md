# Proposta de custodia das chaves de backup

## Estado atual

O helper `scripts/cms_backup.ps1` foi testado com certificado descartavel. Nenhum certificado operacional ou chave de recuperacao foi criado. Os testes nao ativaram backups periodicos nem retencao. `D:\KM_BACKUPS` e um destino local no mesmo computador e nao conta como copia externa.

## Distribuicao proposta

1. Manter somente o certificado publico destinatario (`.cer`) no computador KM, em pasta de configuracao acessivel apenas a conta de backup e administradores autorizados. O certificado publico nao contem a chave privada.
2. Guardar o PFX privado em uma midia removivel criptografada, desconectada quando nao estiver em uso. A midia deve ficar em local fisico separado do computador KM.
3. Manter uma segunda copia de recuperacao do PFX em cofre ou local seguro independente, com acesso controlado. As duas copias nao devem ficar junto aos dumps nem depender do mesmo computador.
4. Guardar a senha do PFX em gestor de segredos ou envelope lacrado separado das midias. Nao incluir a senha em scripts, `.env`, linha de comando, logs ou manifesto.
5. Inventariar para cada certificado um identificador, fingerprint SHA-256, datas de validade, custodiante autorizado e localizacao das copias. O manifesto operacional deve referenciar o fingerprint usado, sem incluir dados privados.

## Recuperacao em outra maquina

1. Preparar Windows, PostgreSQL e codigo KM confiavel na maquina de recuperacao; criar role `km_app` sem `CREATEDB` e provisionar um banco vazio como administrador local.
2. Obter o dump cifrado e o PFX por canais independentes. Obter a senha por um terceiro canal.
3. Conferir o manifesto e SHA-256 antes da descriptografia. Usar o certificado privado correto com entrada oculta da senha.
4. Descriptografar para pasta temporaria com ACL restrita, validar a integridade GCM de todos os blocos e comparar o SHA-256 do dump quando houver referencia confiavel.
5. Restaurar no banco temporario vazio como `km_app`; comparar tabelas, contagens, revisao Alembic e constraints antes de qualquer troca operacional.
6. Remover somente os arquivos temporarios criados pelo ensaio depois da aprovacao da recuperacao. Preservar o backup original e as copias de chave.

## Rotacao sem perder backups antigos

Cada backup usa uma nova chave AES aleatoria, encapsulada para o certificado destinatario daquele arquivo. Para rotacionar, provisionar um novo certificado e usar seu certificado publico somente em novos backups. Manter o PFX antigo e sua senha recuperaveis ate que todos os backups cifrados com ele tenham expirado e uma margem de recuperacao aprovada tenha passado. Nao substituir nem recriptografar os backups antigos durante a rotacao.

Antes de retirar uma chave antiga, localizar os backups associados ao fingerprint, restaurar pelo menos um exemplar em ambiente isolado e confirmar a autenticidade de todos os blocos. A retirada exige uma segunda copia da chave validada e registro formal da aprovacao.

## Pendencias antes da operacao

- Escolher e preparar midia externa e local independente para a chave privada e sua copia de recuperacao.
- Definir custodiante, acesso de emergencia, inventario de fingerprints e processo de rotacao.
- Validar ACLs e recuperacao das chaves em outro computador.
- Integrar a referencia do certificado ao manifesto e testar retencao somente apos aprovar a custodia.
- Aprovar separadamente a ativacao de backups periodicos e limpeza. Nenhuma rotina esta agendada ou habilitada por esta proposta.
