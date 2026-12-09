# Acesso remoto futuro

A aplicação está preparada somente para uso local em loopback. Não há HTTPS, proxy, SSO/MFA ou implantação remota configurados.

Arquitetura a avaliar: usuário remoto -> VPN corporativa ou gateway de acesso com identidade -> proxy HTTPS -> Streamlit local. O PostgreSQL e o worker devem permanecer fora da exposição pública. O worker deve aceitar apenas solicitações autenticadas no banco e operar na sessão local apropriada.

Antes de liberar acesso externo, definir provedor de identidade, MFA, autorização por função, certificados, DNS, atualização do proxy, limites de sessão, proteção contra abuso, política de logs e retenção de relatórios. Esta documentação não autoriza abrir portas nem publicar o sistema.
