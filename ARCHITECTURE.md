# ConfigDebian VPN --- Architecture

**Documento:** `ARCHITECTURE.md`\
**Projeto:** ConfigDebian VPN\
**Status:** Especificação de arquitetura --- proposta para
implementação\
**Versão:** 1.0\
**Data:** 2026-12-04

------------------------------------------------------------------------

## 1. Objetivo e princípios

O ConfigDebian VPN será uma solução modular baseada em OpenVPN,
destinada a uso pessoal e familiar, com capacidade de implantação em VPS
ou em servidor doméstico.

A evolução deverá aumentar a robustez da conexão, oferecer suporte a
IPv4 e IPv6, impedir tráfego fora do túnel, manter os controles de
segurança existentes e dar prioridade máxima ao bloqueio de anúncios e
rastreadores.

O desenvolvimento ocorrerá primeiro em uma VPS de testes. A VPS que
atualmente presta o serviço VPN permanecerá inalterada até que a nova
versão seja validada e aprovada para produção.

### 1.1 Princípios obrigatórios

1.  **OpenVPN permanece como VPN Engine.** Não será desenvolvido
    protocolo criptográfico próprio.
2.  **Full Tunnel é obrigatório.** Quando a VPN estiver ativa, o tráfego
    de Internet do cliente deverá sair pelo servidor VPN selecionado.
3.  **Kill Switch independente.** A proteção não poderá depender de o
    processo OpenVPN continuar ativo.
4.  **IPv6 seguro.** IPv6 será encaminhado pelo túnel quando houver
    suporte funcional; caso contrário, será bloqueado no cliente
    enquanto a política VPN estiver ativa.
5.  **DNS protegido.** Os clientes deverão utilizar o DNS autorizado
    pela VPN. Mecanismos de DNS alternativos poderão ser controlados por
    políticas adicionais.
6.  **Transporte não altera segurança.** UDP, TCP, WSS ou Relay não
    poderão desativar Full Tunnel, Kill Switch, autenticação ou
    políticas de DNS.
7.  **Relay não é egress no modo Home + Relay.** O Relay encaminha o
    tráfego; a saída para a Internet ocorre pelo Home Server.
8.  **Compatibilidade gradual.** Recursos existentes serão auditados e
    preservados quando forem seguros e adequados.
9.  **Mudanças reversíveis.** Toda alteração de firewall, rotas, DNS ou
    serviços deverá ter validação, backup e procedimento de rollback.
10. **Segredos protegidos.** Chaves privadas, credenciais e arquivos de
    configuração sensíveis não serão armazenados no Git.

------------------------------------------------------------------------

## 2. Escopo funcional e camadas

O sistema será organizado em oito camadas funcionais e módulos de
suporte:

1.  Client Layer
2.  Server Layer
3.  Transport Layer
4.  Deployment Layer
5.  Network Security Layer
6.  DNS Protection Layer
7.  Authentication Layer
8.  Observability Layer

Configuration Manager, testes, backup e documentação serão serviços
transversais.

``` text
                    CONFIGDEBIAN VPN
                           |
       +-------------------+-------------------+
       |                   |                   |
       v                   v                   v
  CLIENT LAYER        SERVER LAYER       SECURITY LAYER
  Connection          VPN Core           PKI / Authentication
  VPN Engine          Firewall           IP / Service Blocker
  Route Manager       Routing            Access Control
  Kill Switch         NAT                Security Audit
  DNS Manager         DNS
  IPv4 / IPv6         Client Manager
       |                   |
       +-------------------+
                 |
           TRANSPORT LAYER
          UDP / TCP / WSS
                 |
          Optional RELAY
                 |
          DEPLOYMENT LAYER
       VPS / HOME / HOME+RELAY
                 |
       DNS PROTECTION / AD BLOCK
                 |
           OBSERVABILITY
```

### 2.1 Separação de responsabilidades

-   **Deployment** define onde o VPN Server está instalado e como pode
    ser alcançado.
-   **Transport** define como o cliente chega ao OpenVPN.
-   **VPN Core** autentica o cliente e termina o túnel OpenVPN.
-   **Network Security** aplica rotas, firewall, encaminhamento e NAT.
-   **DNS Protection** resolve nomes e aplica listas de bloqueio.
-   **Authentication** gerencia identidades, certificados e revogação.
-   **Observability** monitora funcionamento, desempenho e falhas.

Relay e WSS não são sinônimos: WSS é um encapsulamento de transporte;
Relay é um caminho intermediário de encaminhamento. Um perfil poderá
combinar WSS e Relay quando a implementação suportar essa composição.

------------------------------------------------------------------------

## 3. Modos de implantação

O instalador deverá oferecer:

``` text
CONFIGDEBIAN VPN - DEPLOYMENT

[1] VPS - Public IP
[2] Home Server - Dynamic Public IP
[3] Home Server - Behind CGNAT (Relay)
[4] Change Existing Deployment
[0] Exit
```

### 3.1 VPS --- Public IP

Servidor instalado em VPS com endereço público fixo ou estável.

Recursos: - OpenVPN UDP/1194. - OpenVPN TCP/443. - WSS opcional. - IPv4
e IPv6, conforme disponibilidade do provedor. - Firewall, forwarding,
routing e NAT. - DNS e AdBlock. - Full Tunnel e Kill Switch nos
clientes. - Gerenciamento de clientes e certificados.

### 3.2 Home Server --- Dynamic Public IP

Servidor instalado em uma residência com endereço público dinâmico.

Recursos: - DDNS para os registros necessários. - Monitoramento de
alterações de IPv4 e IPv6. - Atualização automática do registro DNS. -
Reconexão e atualização de endpoint nos clientes. - OpenVPN UDP/TCP e
WSS opcional. - Diagnóstico de acessibilidade externa.

DDNS resolve a mudança de endereço, mas não cria conectividade de
entrada. Para conexão direta, o servidor precisa ser alcançável, por
exemplo, por encaminhamento de portas IPv4 ou por IPv6 com firewall
adequado. Se houver CGNAT ou bloqueio de conexões de entrada, utilizar
Relay ou outro mecanismo de conectividade.

### 3.3 Home Server --- Behind CGNAT (Relay)

O Home Server inicia uma conexão de saída persistente para uma VPS
Relay. Os clientes conectam-se ao endereço público do Relay, que
encaminha o tráfego ao OpenVPN no Home Server.

``` text
CLIENTES
   |
   v
+-----------------------+
| VPS RELAY             |
| IP público            |
| Firewall              |
| TCP/UDP forwarding    |
| WSS endpoint opcional |
+-----------+-----------+
            |
            | WireGuard persistente
            | iniciado pelo Home Server
            v
+-----------------------+
| HOME SERVER           |
| OpenVPN               |
| VPN Core              |
| Firewall / Routing    |
| DNS / AdBlock         |
| NAT                   |
+-----------+-----------+
            |
            v
         INTERNET
```

Regras: - OpenVPN termina no Home Server. - O Relay não recebe as chaves
privadas dos clientes. - O Relay encaminha tráfego OpenVPN
criptografado. - O WireGuard protege o enlace entre Relay e Home
Server. - O NAT de saída e o egress da Internet permanecem no Home
Server. - Se o Home Server perder conectividade, não poderá haver
fallback silencioso para a Internet do Relay. - O Relay deverá limitar
encaminhamento aos serviços, endereços e portas autorizados.

O encaminhamento de UDP, TCP e WSS deverá ser especificado e testado
separadamente. Não se deve presumir que um proxy TCP genérico encaminhe
datagramas UDP ou quadros WebSocket corretamente.

### 3.4 Diagnóstico de implantação doméstica

Antes de recomendar conexão direta ou Relay, o instalador deverá: 1.
Detectar conectividade IPv4 e IPv6. 2. Consultar o endereço público
observado externamente. 3. Comparar com o endereço WAN do roteador,
quando disponível. 4. Verificar acessibilidade das portas necessárias.
5. Verificar se há DDNS configurado. 6. Identificar CGNAT quando houver
evidência suficiente.

Se não houver acesso ao endereço WAN do roteador, o sistema deverá
indicar **diagnóstico inconclusivo**, em vez de afirmar que existe ou
não CGNAT.

------------------------------------------------------------------------

## 4. Transport Layer

A camada de transporte será independente do VPN Core.

  ---------------------------------------------------------------------------
  Transporte/perfil            Porta típica Uso              Observações
  ------------------- --------------------- ---------------- ----------------
  OpenVPN UDP                          1194 Transporte       Menor overhead e
                                            padrão           normalmente
                                                             melhor
                                                             desempenho

  OpenVPN TCP                           443 Alternativa      TCP sobre TCP
                                            quando UDP falha pode reduzir
                                                             desempenho

  OpenVPN sobre                         443 Redes que        Requer
  WSS/TLS                                   permitem         adaptadores
                                            WebSocket sobre  compatíveis nos
                                            TLS              dois lados

  OpenVPN via Relay         Conforme perfil Acesso indireto, Relay encaminha;
                                            CGNAT ou         não termina
                                            ausência de      OpenVPN
                                            entrada direta   

  P2P/NAT traversal                Variável Possível         Fora do escopo
                                            otimização       inicial
                                            futura           
  ---------------------------------------------------------------------------

A prioridade padrão será UDP → TCP → WSS → Relay, mas deverá ser
configurável. O Connection Manager poderá escolher perfis diferentes com
base em testes, histórico e política do administrador.

### 4.1 OpenVPN sobre WebSocket/TLS (WSS)

WSS será uma modalidade de encapsulamento de um fluxo TCP do OpenVPN:

``` text
OPENVPN CLIENT
     |
     | fluxo TCP OpenVPN
     v
WSS CLIENT / ADAPTER
     |
     | WebSocket sobre TLS (TCP/443)
     v
WSS ENDPOINT / PROXY
     |
     | fluxo TCP encaminhado
     v
OPENVPN SERVER (TCP)
     |
     v
VPN CORE
```

Requisitos: - Cliente e servidor/adaptador compatíveis com transporte
WebSocket. - TLS válido, verificação de certificado e hostname. -
Caminho/endpoint WebSocket configurável. - Limites de tamanho, timeout,
keepalive e reconexão. - Proteção contra acesso não autorizado ao
endpoint. - OpenVPN mantém autenticação e criptografia ponta a ponta. -
O proxy WSS não poderá substituir a autenticação OpenVPN.

WSS não torna o tráfego invisível nem garante funcionamento em toda rede
restritiva. Redes com inspeção profunda, bloqueios por destino ou
políticas específicas ainda poderão impedir a conexão. Portais cativos
devem ser autenticados antes de tentar estabelecer a VPN.

WSS encapsulando OpenVPN TCP adiciona camadas TCP e poderá sofrer
efeitos de TCP-over-TCP. Será uma alternativa de compatibilidade, não o
transporte padrão.

### 4.2 Connection Manager

Responsabilidades: - Testar disponibilidade de cada perfil. - Aplicar
timeout por tentativa. - Selecionar transporte conforme política e
histórico. - Reconectar após perda de rede. - Detectar mudança de
interface ou endereço. - Manter Kill Switch ativo durante toda a
transição. - Registrar causa e resultado das tentativas. - Evitar loops
de reconexão e tentativas excessivas.

O Connection Manager não poderá declarar `CONNECTED` apenas porque houve
handshake OpenVPN. Será necessária verificação de rotas, DNS e egress.

**Android:** o cliente continuará sendo o OpenVPN Connect oficial. A
alternância automática de perfis poderá ser limitada; serão fornecidos
perfis separados e serão usadas as proteções disponíveis no Android,
como VPN sempre ativa e bloqueio de conexões sem VPN, quando suportadas.

------------------------------------------------------------------------

## 5. Client Layer

``` text
VPN CLIENT
|
+-- Connection Manager
+-- VPN Engine (OpenVPN)
+-- Route Manager
+-- Firewall / Kill Switch
+-- DNS Manager
+-- IPv4 Manager
+-- IPv6 Manager
+-- Connectivity Monitor
+-- Egress Verifier
```

### 5.1 Full Tunnel

Quando a proteção VPN estiver ativa: - Todo IPv4 de Internet deverá
passar pelo túnel. - Todo IPv6 deverá passar pelo túnel se houver rota e
egress IPv6 funcionais; caso contrário, deverá ser bloqueado. - DNS
deverá utilizar os resolvedores autorizados pela VPN. - A única saída
física permitida será o tráfego estritamente necessário para alcançar os
endpoints VPN autorizados e manter a conexão. - A política para acesso à
LAN local deverá ser explícita e configurável; o padrão de segurança
deverá ser não permitir bypass de Internet pela LAN.

O tráfego de aplicações que usam DNS-over-HTTPS ou DNS-over-TLS ainda
poderá passar pelo túnel, mas contornar as listas do DNS da VPN. Poderão
existir políticas adicionais para restringir resolvedores conhecidos,
sem prometer bloqueio universal de todo DoH.

### 5.2 Kill Switch

O Kill Switch deverá: - Ser independente do processo OpenVPN. -
Persistir após falha ou encerramento do OpenVPN. - Bloquear tráfego IPv4
e IPv6 fora do túnel. - Permitir apenas endpoints e protocolos
necessários à conexão VPN. - Permanecer ativo durante troca de rede e
troca de transporte. - Ser ativado antes de liberar rotas e DNS. -
Possuir procedimento de recuperação e desativação administrativa.

### 5.3 Egress Verifier

Antes de declarar conexão completa, verificar: - Interface e rotas
esperadas. - IPv4 público observado. - IPv6 público ou bloqueio
efetivo. - DNS utilizado. - Acesso ao servidor de verificação. -
Ausência de saída direta fora do túnel.

------------------------------------------------------------------------

## 6. Server Layer

``` text
VPN SERVER
|
+-- VPN Engine (OpenVPN)
+-- Firewall
+-- Forwarding
+-- Routing
+-- NAT IPv4
+-- IPv4 / IPv6
+-- DNS
+-- Client Manager
+-- Connection Support
```

Requisitos: - Gerenciar múltiplas conexões. - Endereçamento VPN IPv4 e,
quando disponível, IPv6. - Encaminhamento de pacotes. - NAT IPv4. -
Roteamento IPv6 com prefixo roteável quando disponível. - Regras por
cliente. - Limites e controles de acesso. - Registro de sessões e
desconexões.

IPv6 não deverá depender de NAT tradicional. A preferência é roteamento
de prefixo IPv6. Se não houver conectividade IPv6 de saída funcional, os
clientes deverão bloquear IPv6 enquanto a VPN estiver ativa.

------------------------------------------------------------------------

## 7. Network Security Layer

Módulos previstos:

``` text
network/
+-- routing_manager.sh
+-- firewall_manager.sh
+-- ipv4_manager.sh
+-- ipv6_manager.sh
+-- nat_manager.sh
+-- kill_switch.sh
+-- network_validator.sh
```

### 7.1 Firewall

A nova implementação utilizará `nftables`, com tabelas e chains próprias
do ConfigDebian. Não deverá limpar globalmente chains de outros serviços
nem substituir regras não gerenciadas pelo projeto.

Requisitos: - Políticas IPv4 e IPv6. - Controle INPUT, OUTPUT e
FORWARD. - Regras de endpoint VPN. - Encaminhamento e NAT. -
Persistência após reboot. - Aplicação transacional ou com rollback. -
Validação antes e depois de aplicar regras. - Compatibilidade
documentada com firewall já existente.

### 7.2 Controles existentes

Preservar e evoluir: - Bloqueio e liberação de IP. - Whitelist e
blacklist. - Bloqueio de sites/domínios. - Bloqueio de serviços e
portas. - Fail2Ban e controles atuais de segurança, quando presentes. -
Regras específicas por cliente, se suportadas pela implementação atual.

A auditoria deverá identificar a implementação existente antes de migrar
regras.

------------------------------------------------------------------------

## 8. DNS Protection Layer --- prioridade máxima

``` text
DNS PROTECTION
|
+-- DNS Manager
+-- AdBlock Manager
+-- Domain Blocker
+-- Tracking Blocker
+-- Malware / Phishing Blocker
+-- DNS Cache
+-- Whitelist Manager
+-- Blacklist Manager
+-- Blocklists
```

### 8.1 Funcionalidades

-   Bloqueio de anúncios.
-   Bloqueio de rastreadores.
-   Listas de malware e phishing.
-   Listas personalizadas.
-   Whitelist e blacklist.
-   Atualização automática e verificável.
-   Cache DNS.
-   Estatísticas de consultas e bloqueios.
-   Exceções por domínio.
-   Proteção contra DNS externo fora do túnel.

### 8.2 Tecnologia

Manter `dnsmasq` inicialmente para aproveitar o trabalho existente.
Avaliar AdGuard Home ou outro resolvedor especializado após testes de
requisitos, consumo de recursos, integração e manutenção.

Bloqueio DNS não elimina anúncios servidos pelo mesmo domínio do
conteúdo e poderá bloquear funcionalidades se as listas forem
excessivamente agressivas. Listas deverão ser atualizadas de forma
segura, com validação e possibilidade de rollback.

------------------------------------------------------------------------

## 9. Authentication Layer

``` text
authentication/
+-- pki_manager.sh
+-- certificate_manager.sh
+-- client_auth.sh
+-- revocation_manager.sh
+-- profile_generator.sh
+-- access_control.sh
```

Responsabilidades: - Gerar e revogar certificados. - Renovar
certificados conforme política. - Gerenciar identidade individual por
cliente. - Gerar perfis UDP, TCP e WSS. - Aplicar controle de acesso. -
Registrar eventos de autenticação. - Impedir novas conexões com
certificados revogados. - Proteger chaves privadas e arquivos de
credenciais.

Os perfis de cliente deverão ser distribuídos por canal seguro. Arquivos
contendo chaves ou credenciais não poderão ser versionados no Git.

------------------------------------------------------------------------

## 10. Home Server Layer

``` text
home/
+-- ddns_manager.sh
+-- ip_monitor.sh
+-- home_connector.sh
+-- nat_detector.sh
+-- connectivity_detector.sh
+-- home_health.sh
```

Responsabilidades: - Detectar e monitorar IP público. - Atualizar
DDNS. - Detectar alterações IPv4/IPv6. - Diagnosticar CGNAT quando
houver dados suficientes. - Verificar acessibilidade externa. - Iniciar
e manter conexão com Relay quando necessário. - Monitorar túnel
persistente. - Recuperar conexão após alteração de IP.

O diagnóstico deverá distinguir entre **confirmado**, **provável** e
**inconclusivo**.

------------------------------------------------------------------------

## 11. Relay Layer

``` text
relay/
+-- relay_server.sh
+-- relay_tunnel.sh
+-- relay_forwarding.sh
+-- relay_firewall.sh
+-- relay_monitor.sh
```

Responsabilidades: - Receber conexões externas nos endpoints
configurados. - Manter túnel WireGuard com Home Server. - Encaminhar os
transportes suportados. - Aplicar firewall restritivo. - Monitorar
disponibilidade e capacidade. - Não terminar o OpenVPN nem possuir
chaves privadas dos clientes. - Não realizar NAT de saída dos clientes
no modo Home + Relay.

O comportamento de falha deverá ser fail-closed: se o Home Server ou o
túnel Relay ficar indisponível, não deverá haver saída alternativa pela
VPS Relay.

------------------------------------------------------------------------

## 12. Observability Layer

``` text
monitoring/
+-- guardiao.sh
+-- connection_monitor.sh
+-- transport_health.sh
+-- leak_detector.sh
+-- health_check.sh
+-- performance_monitor.sh
+-- alert_manager.sh
```

Monitorar: - OpenVPN e sessões. - WireGuard e túnel Relay. -
Disponibilidade UDP, TCP e WSS. - DNS e atualização de blocklists. - IP
público e DDNS. - CPU, RAM e tráfego. - Latência e perda de pacotes. -
Estado de Full Tunnel e Kill Switch. - Falhas e tentativas de conexão.

Manter integração Telegram existente, se presente, para alertas de
falha, indisponibilidade, mudança de IP e problemas de DNS ou
transporte.

Logs deverão evitar registrar credenciais, chaves privadas ou conteúdo
sensível do tráfego.

------------------------------------------------------------------------

## 13. Configuration Manager

Configurações centralizadas:

``` text
config/
+-- deployment.conf
+-- server.conf
+-- client.conf
+-- network.conf
+-- ipv4.conf
+-- ipv6.conf
+-- dns.conf
+-- transport.conf
+-- relay.conf
+-- security.conf
```

Requisitos: - Valores padrão documentados. - Validação de tipos,
endereços, portas e dependências. - Separação entre configuração e
segredos. - Permissões restritas. - Backup antes de alteração. - Não
aplicar configuração inválida. - Registrar versão de configuração
aplicada.

------------------------------------------------------------------------

## 14. Estrutura de diretórios proposta

``` text
/opt/configvpn/
|
+-- setup/
|   +-- setup_vps.sh
|   +-- deployment_manager.sh
|   +-- dependency_manager.sh
|
+-- core/
|   +-- vpn_core.sh
|   +-- openvpn_manager.sh
|   +-- client_manager.sh
|   +-- server_manager.sh
|
+-- transport/
|   +-- connection_manager.sh
|   +-- udp_manager.sh
|   +-- tcp_manager.sh
|   +-- websocket_manager.sh
|   +-- https_manager.sh
|   +-- relay_manager.sh
|   +-- transport_health.sh
|
+-- network/
|   +-- routing_manager.sh
|   +-- firewall_manager.sh
|   +-- ipv4_manager.sh
|   +-- ipv6_manager.sh
|   +-- nat_manager.sh
|   +-- kill_switch.sh
|   +-- network_validator.sh
|
+-- dns/
|   +-- dns_manager.sh
|   +-- adblock_manager.sh
|   +-- domain_blocker.sh
|   +-- dns_cache.sh
|   +-- dns_security.sh
|   +-- whitelist_manager.sh
|   +-- blacklist_manager.sh
|   +-- blocklists/
|
+-- authentication/
|   +-- pki_manager.sh
|   +-- certificate_manager.sh
|   +-- client_auth.sh
|   +-- revocation_manager.sh
|   +-- profile_generator.sh
|   +-- access_control.sh
|
+-- home/
|   +-- ddns_manager.sh
|   +-- ip_monitor.sh
|   +-- home_connector.sh
|   +-- nat_detector.sh
|   +-- connectivity_detector.sh
|   +-- home_health.sh
|
+-- relay/
|   +-- relay_server.sh
|   +-- relay_tunnel.sh
|   +-- relay_forwarding.sh
|   +-- relay_firewall.sh
|   +-- relay_monitor.sh
|
+-- security/
|   +-- gerencia_rede.sh
|   +-- ip_blocker.sh
|   +-- service_blocker.sh
|   +-- security_audit.sh
|
+-- monitoring/
|   +-- guardiao.sh
|   +-- connection_monitor.sh
|   +-- transport_health.sh
|   +-- leak_detector.sh
|   +-- health_check.sh
|   +-- performance_monitor.sh
|   +-- alert_manager.sh
|
+-- config/
+-- tests/
+-- backup/
+-- logs/
+-- menu.sh
+-- README.md
+-- ARCHITECTURE.md
+-- ROADMAP.md
```

Esta é a estrutura-alvo, não uma exigência de criar todos os arquivos de
uma vez. A auditoria poderá ajustar nomes, consolidar módulos ou manter
scripts existentes quando isso reduzir risco.

------------------------------------------------------------------------

## 15. Máquina de estados do cliente

``` text
OFF
 |
 v
CONNECTING
 |
 v
AUTHENTICATING
 |
 v
TUNNEL_ESTABLISHED
 |
 v
ROUTES_CONFIGURED
 |
 v
FIREWALL_ACTIVE
 |
 v
DNS_ACTIVE
 |
 v
EGRESS_VERIFIED
 |
 v
CONNECTED
```

Em caso de falha:

``` text
CONNECTED
   |
   v
CONNECTION_LOST
   |
   v
KILL SWITCH ACTIVE
   |
   v
CONNECTION MANAGER
   |
   +--> UDP
   +--> TCP
   +--> WSS
   +--> RELAY
   |
   v
RECONNECT
```

A ordem exata de ativação deverá garantir que o firewall esteja em
estado seguro antes de qualquer liberação de tráfego. `CONNECTED` só
será declarado após verificação de egress.

------------------------------------------------------------------------

## 16. Testes e critérios de aceitação

Testes previstos:

``` text
tests/
+-- test_ipv4.sh
+-- test_ipv6.sh
+-- test_dns.sh
+-- test_full_tunnel.sh
+-- test_kill_switch.sh
+-- test_udp.sh
+-- test_tcp.sh
+-- test_websocket.sh
+-- test_relay.sh
+-- test_ddns.sh
+-- test_security.sh
```

  Teste         Resultado esperado
  ------------- ---------------------------------------------------------
  IPv4          Egress pelo servidor VPN
  IPv6          Egress pelo túnel ou bloqueio comprovado
  DNS           Uso do DNS autorizado
  Full Tunnel   Nenhuma saída direta não autorizada
  Kill Switch   Tráfego bloqueado após queda
  UDP           Conexão e tráfego funcionais
  TCP           Conexão e tráfego funcionais
  WSS           Encapsulamento funcional ponta a ponta
  Relay         Encaminhamento até o Home Server
  DDNS          Registro atualizado após mudança de IP
  NAT           Egress no servidor correto
  Firewall      Regras persistentes e sem interferir em regras externas
  PKI           Certificado revogado rejeitado

Testes de falha: - Reinicialização inesperada. - Perda de conexão. -
Troca de Wi-Fi. - Alteração de IP público. - UDP bloqueado. - TCP/443
bloqueado. - WSS bloqueado. - Relay indisponível. - DNS alternativo
configurado no cliente. - IPv6 ativo na rede local. - Reinicialização do
servidor.

Testes de porta aberta não comprovam funcionamento em redes com portal
cativo ou inspeção de tráfego. Os transportes deverão ser testados em
redes reais ou em ambientes controlados que reproduzam essas restrições.

------------------------------------------------------------------------

## 17. Ambientes e publicação

-   `main`: versão estável e atual.
-   `development`: integração das melhorias.
-   VPS de testes: ambiente de validação.
-   VPS de produção atual: permanece inalterada até aprovação.

Fluxo:

``` text
GITHUB
  |
  +--> main ------------------> VPS PRODUÇÃO
  |
  +--> development -----------> VPS TESTES
                                  |
                                  v
                              VALIDAÇÃO
                                  |
                                  v
                            RELEASE ESTÁVEL
                                  |
                                  v
                              PRODUÇÃO
```

Cada mudança deverá possuir: - Backup. - Testes. - Logs. -
Documentação. - Procedimento de rollback.

------------------------------------------------------------------------

## 18. Critérios gerais de conclusão

A nova versão será considerada pronta quando: 1. Instalar em VPS. 2.
Instalar em Home Server com conectividade direta. 3. Funcionar atrás de
CGNAT usando Relay. 4. Suportar IPv4 e IPv6 sem vazamento. 5. Manter
Full Tunnel e Kill Switch. 6. Oferecer UDP, TCP e WSS. 7. Reconectar
após mudanças de rede. 8. Gerenciar certificados e clientes. 9. Bloquear
anúncios, rastreadores e domínios personalizados. 10. Preservar
controles de IP, sites e serviços. 11. Monitorar a infraestrutura. 12.
Passar pelos testes automatizados e testes reais de conectividade.

------------------------------------------------------------------------

## 19. Decisões técnicas em aberto

As decisões abaixo deverão ser fechadas durante a fase de auditoria e
prototipagem, antes de implementação em produção:

-   Versões de Debian suportadas.
-   Implementação concreta dos adaptadores WSS cliente/servidor.
-   Encaminhamento de UDP, TCP e WSS no Relay.
-   Provedor e protocolo de DDNS.
-   Estratégia de endereçamento e prefixo IPv6.
-   Política de acesso à LAN do cliente.
-   Backend DNS futuro, caso `dnsmasq` não atenda aos requisitos.
-   Política de atualização e seleção de blocklists.
-   Estratégia de gerenciamento de perfis no Android.
