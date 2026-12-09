# Seguranca

## Autenticacao e senhas

- As senhas sao armazenadas como PBKDF2-HMAC-SHA256 com salt aleatorio de 16 bytes e 600.000 iteracoes. A comparacao do hash usa tempo constante; a senha minima e de 12 caracteres.
- O primeiro administrador e criado somente pelo bootstrap local `km-admin create-admin`. Os servicos normais nao permitem criar outros admins.
- O login guarda apenas o UUID do usuario na sessao Streamlit. A conta ativa e recarregada do PostgreSQL em cada execucao da tela; logout remove o UUID da sessao.
- Senhas nunca sao incluidas nos eventos operacionais. Falhas de login sao registradas sem nome de usuario ou senha.

## Autorizacao de servicos

Os servicos recebem o UUID do ator, consultam novamente o registro no banco e verificam conta ativa e papel. O papel informado pela interface nao e usado como prova de autorizacao.

| Papel | Operacoes autorizadas nos servicos |
| --- | --- |
| `admin` | Criar/desativar usuarios `operator` e `reader`; manter cargos/aliases; consultar e solicitar jobs; transicionar jobs |
| `operator` | Consultar jobs e solicitar jobs; sem administracao de usuarios ou cargos |
| `reader` | Consultar somente os proprios jobs; sem escrita |

A criacao do primeiro admin e uma excecao de bootstrap: so e aceita enquanto nao existe nenhum admin. A tela pode esconder funcoes por papel, mas as regras equivalentes tambem estao nos servicos.

Os servicos sao internos a esta aplicacao, nao um API de identidade. A futura identidade de worker ainda nao existe; o worker permanece desabilitado.

## Integridade do banco

A migracao incremental `0002_integrity_checks` protege com `CHECK`:

- papeis de usuario: `admin`, `operator`, `reader`;
- estados de job: `queued`, `running`, `succeeded`, `failed`, `cancelled`, `reconciliation_required`;
- tipo de job atual: `sap_update`;
- tipos de evento: `requested` e os estados de job;
- niveis de log: `DEBUG`, `INFO`, `WARNING`, `ERROR`.

Chaves estrangeiras, chaves primarias, unicidade e indices complementam essas regras. A migracao inicial ja aplicada nao foi alterada. Nao use downgrade em dados operacionais.

## Segredos, dados e logs

- `KM_DATABASE_URL` e lida do ambiente ou do `.env` local. `.env` e ignorado pelo Git. Nao imprima o arquivo, URLs de conexao nem variaveis que contenham credenciais.
- Os logs operacionais ficam em `logs/km.log`, com rotacao de 2 MB e ate cinco arquivos anteriores. O filtro redige atribuicoes de senha/token, bearer tokens e URLs PostgreSQL, remove stack traces e registra eventos fixos sem campos de usuario.
- Os logs sao operacionais, nao uma trilha de auditoria imutavel: nao incluem identidade individual de quem realizou a acao. Definir controles de ACL, retencao e auditoria formal antes de uso regulado.
- O backup usa arquivo temporario de senha com ACL restrita ao usuario Windows atual; o arquivo e removido ao final. Dumps e manifestos ficam fora do repositorio, com ACL restrita e checksum SHA-256.
- O helper de teste usa AES-256-GCM em blocos autenticados e protege a chave simetrica por RSA-OAEP-SHA256. O helper ainda nao e um fluxo operacional: nao existe certificado operacional, tarefa agendada ou limpeza automatica. Consulte [custodia de chaves](key-custody-proposal.md) antes de aprovar uso real.
- A politica aprovada preve 6 horas/90 dias, mas nao existe tarefa agendada nem limpeza ativada. `--apply-retention` e opt-in e so considera pares completos cujo manifesto/checksum passam; manter ao menos um ponto valido.
- A unica copia local nao protege contra ransomware ou perda fisica. Guardar uma segunda copia cifrada em meio/servico fisicamente independente, imutavel ou offline, com chave separada. Nenhum destino independente foi validado ate 2026-12-09.

## Limites e risco restante

Ainda nao ha MFA, SSO, limite de tentativas, bloqueio progressivo, expiracao por inatividade, recuperacao de conta ou administracao de outro admin pela interface. Uma sessao inativa nao expira automaticamente. Definir politica de senha/sessao e resposta a abuso antes de ampliar o grupo de usuarios.

Mantenha o Streamlit em loopback. Nenhuma porta do PostgreSQL, worker ou Streamlit deve ser publicada. O acesso remoto documentado continua apenas uma proposta que requer identidade forte, MFA, HTTPS, gateway/VPN, revisao e aprovacao separadas.
