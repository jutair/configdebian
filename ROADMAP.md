# ConfigDebian VPN --- Roadmap de evolução

**Documento:** `ROADMAP.md`\
**Projeto:** ConfigDebian VPN\
**Status:** Planejamento --- implementação ainda não iniciada\
**Versão:** 1.0\
**Data:** 2026-12-04

------------------------------------------------------------------------

## 1. Objetivo

Este roadmap organiza a evolução do ConfigDebian VPN em fases pequenas,
verificáveis e reversíveis.

A nova versão será desenvolvida e testada em uma VPS separada. A VPS que
atualmente presta o serviço VPN não deverá receber alterações até que os
critérios de aceitação sejam cumpridos e uma publicação seja aprovada.

O roadmap complementa `ARCHITECTURE.md`, que é a referência para a
arquitetura e os requisitos técnicos.

## 2. Prioridades do projeto

  -----------------------------------------------------------------------
  Prioridade                          Objetivo
  ----------------------------------- -----------------------------------
  P0 --- Crítica                      Auditoria, segurança, Full Tunnel,
                                      Kill Switch e IPv4/IPv6

  P0 --- Crítica                      DNS protegido e bloqueio de
                                      anúncios

  P1 --- Alta                         UDP, TCP, Connection Manager e
                                      reconexão

  P1 --- Alta                         Home Server, DDNS e diagnóstico de
                                      CGNAT

  P1 --- Alta                         Relay com WireGuard

  P1 --- Alta                         WebSocket sobre TLS

  P2 --- Futura                       P2P/NAT traversal e otimizações
                                      adicionais
  -----------------------------------------------------------------------

A prioridade máxima do AdBlock será considerada desde a arquitetura e a
fase de DNS. A implementação deverá ocorrer após a auditoria e a
definição de uma base de firewall, rotas e DNS segura, evitando
construir bloqueios sobre uma configuração de rede instável.

------------------------------------------------------------------------

## 3. Fase 0 --- Preparação e auditoria do projeto atual

**Objetivo:** compreender a implementação existente antes de reorganizar
ou substituir scripts.

### Atividades

-   [ ] Clonar o repositório em ambiente de desenvolvimento.
-   [ ] Registrar commit e estado inicial.
-   [ ] Inventariar scripts, configurações, serviços e dependências.
-   [ ] Identificar funções de OpenVPN, PKI e geração de clientes.
-   [ ] Auditar `gerencia_rede.sh`, `guardiao.sh` e os scripts de rede.
-   [ ] Auditar regras `iptables`, `ip6tables` e/ou `nftables`.
-   [ ] Auditar DNS, `dnsmasq`, bloqueios de domínio e listas atuais.
-   [ ] Identificar regras globais que possam interferir em outros
    serviços.
-   [ ] Registrar portas, interfaces, rotas, sub-redes e serviços
    utilizados.
-   [ ] Separar configurações e segredos.
-   [ ] Criar inventário de recursos que devem ser preservados.
-   [ ] Criar plano de migração e rollback.

### Entregáveis

-   Inventário técnico da versão atual.
-   Matriz de funcionalidades existentes versus arquitetura-alvo.
-   Lista de riscos e dependências.
-   Plano de migração dos scripts.
-   Backup recuperável da VPS de testes.

### Critérios de conclusão

-   Todos os scripts relevantes foram identificados.
-   As regras de rede e DNS atuais estão documentadas.
-   Os segredos foram identificados e excluídos do controle de versão.
-   Existe procedimento testado de restauração do ambiente de testes.

**Não iniciar refatoração destrutiva antes da conclusão desta fase.**

------------------------------------------------------------------------

## 4. Fase 1 --- Estrutura modular e Configuration Manager

**Objetivo:** criar uma base organizada sem alterar desnecessariamente o
comportamento da VPN existente.

### Atividades

-   [ ] Criar a estrutura de diretórios aprovada.
-   [ ] Definir convenções de nomes, logs, códigos de saída e tratamento
    de erros.
-   [ ] Implementar carregamento e validação de configurações.
-   [ ] Separar configuração pública de segredos.
-   [ ] Implementar verificação de dependências.
-   [ ] Definir interfaces entre módulos.
-   [ ] Preservar os scripts atuais por migração gradual.
-   [ ] Criar documentação de instalação e desenvolvimento.

### Entregáveis

-   Estrutura modular inicial.
-   Configuration Manager.
-   Validador de configuração.
-   Documentação de interfaces entre módulos.

### Critérios de conclusão

-   Scripts conseguem carregar configurações centralizadas.
-   Configuração inválida é rejeitada antes de alterar o sistema.
-   Segredos possuem permissões restritas e não entram no Git.
-   A versão de testes continua recuperável.

------------------------------------------------------------------------

## 5. Fase 2 --- Network Security, Full Tunnel e Kill Switch

**Objetivo:** garantir que o tráfego não escape diretamente pela conexão
física do cliente.

### Atividades

-   [ ] Definir tabelas e chains próprias do ConfigDebian em `nftables`.
-   [ ] Implementar políticas IPv4 e IPv6.
-   [ ] Definir exceções estritas para endpoints VPN.
-   [ ] Implementar Kill Switch independente do OpenVPN.
-   [ ] Garantir persistência após reboot e falha do processo.
-   [ ] Implementar Route Manager.
-   [ ] Definir política de acesso à LAN local.
-   [ ] Validar comportamento em troca de rede.
-   [ ] Implementar rollback seguro das regras.
-   [ ] Verificar interação com firewall já existente.

### Entregáveis

-   Firewall Manager.
-   Route Manager.
-   Kill Switch.
-   Network Validator.
-   Testes de Full Tunnel e queda do túnel.

### Critérios de conclusão

-   Com VPN ativa, IPv4 não sai diretamente pela interface física.
-   IPv6 é tunelado ou bloqueado de forma comprovada.
-   Ao encerrar OpenVPN, o tráfego permanece bloqueado.
-   Durante reconexão, somente endpoints VPN autorizados podem ser
    acessados.
-   Regras persistem após reinicialização.
-   O mecanismo não apaga regras não gerenciadas pelo ConfigDebian.

**Gate de segurança:** não avançar para testes de transporte com tráfego
de produção enquanto Full Tunnel e Kill Switch não estiverem validados.

------------------------------------------------------------------------

## 6. Fase 3 --- IPv4, IPv6 e DNS protegido

**Objetivo:** entregar endereçamento e resolução DNS consistentes com
Full Tunnel.

### Atividades

-   [ ] Definir pools IPv4 da VPN.
-   [ ] Definir estratégia IPv6: prefixo roteável quando disponível.
-   [ ] Implementar encaminhamento IPv6.
-   [ ] Definir comportamento quando o servidor não tiver IPv6
    funcional.
-   [ ] Configurar DNS da VPN para clientes.
-   [ ] Bloquear DNS externo fora do túnel.
-   [ ] Testar DNS IPv4 e IPv6.
-   [ ] Testar DNS alternativo configurado manualmente.
-   [ ] Documentar limites relacionados a DoH e DoT.

### Entregáveis

-   IPv4 Manager.
-   IPv6 Manager.
-   DNS Manager.
-   Testes de egress e DNS.

### Critérios de conclusão

-   IPv4 sai pelo servidor VPN.
-   IPv6 sai pelo servidor VPN ou é bloqueado.
-   DNS tradicional utiliza resolvedor autorizado.
-   A queda do túnel não permite DNS ou tráfego de Internet direto.
-   O estado de IPv6 é verificável e aparece nos diagnósticos.

------------------------------------------------------------------------

## 7. Fase 4 --- AdBlock e controles DNS

**Objetivo:** dar prioridade máxima ao bloqueio de anúncios,
rastreadores e domínios maliciosos.

### Atividades

-   [ ] Auditar e preservar regras DNS atuais.
-   [ ] Integrar listas de anúncios.
-   [ ] Integrar listas de rastreadores.
-   [ ] Avaliar listas de malware e phishing.
-   [ ] Implementar atualização automática e validação de listas.
-   [ ] Implementar whitelist e blacklist.
-   [ ] Implementar exceções por domínio.
-   [ ] Implementar cache e estatísticas.
-   [ ] Garantir que clientes utilizem DNS da VPN.
-   [ ] Avaliar contorno por DoH/DoT e políticas possíveis.
-   [ ] Criar procedimento de rollback de listas.

### Entregáveis

-   AdBlock Manager.
-   Domain Blocker.
-   Whitelist/Blacklist Manager.
-   Atualizador de blocklists.
-   Relatório de domínios bloqueados.

### Critérios de conclusão

-   Listas são atualizadas e validadas.
-   Exceções funcionam.
-   Falha na atualização não apaga a última lista válida.
-   DNS permanece acessível somente pelas redes autorizadas.
-   Bloqueios não impedem serviços essenciais de forma generalizada.
-   Os controles existentes de sites e serviços continuam disponíveis.

A primeira implementação poderá manter `dnsmasq`. A migração para
AdGuard Home ou outro backend dependerá de avaliação técnica e testes,
não será requisito para iniciar a fase.

------------------------------------------------------------------------

## 8. Fase 5 --- OpenVPN UDP e TCP

**Objetivo:** oferecer dois transportes nativos e confiáveis antes de
introduzir encapsulamentos adicionais.

### Atividades

-   [ ] Auditar configuração OpenVPN atual.
-   [ ] Definir listener UDP/1194.
-   [ ] Definir listener TCP/443.
-   [ ] Gerar perfis de cliente separados.
-   [ ] Validar certificados e revogação.
-   [ ] Testar MTU, keepalive e reconexão.
-   [ ] Validar DNS, rotas e Full Tunnel nos dois perfis.
-   [ ] Medir desempenho e estabilidade.
-   [ ] Documentar limites de TCP sobre TCP.

### Entregáveis

-   UDP Manager.
-   TCP Manager.
-   Perfis OpenVPN.
-   Testes UDP e TCP.

### Critérios de conclusão

-   UDP funciona em redes que o permitem.
-   TCP funciona em redes onde UDP é bloqueado e TCP/443 é permitido.
-   Os dois transportes mantêm a mesma política de segurança.
-   Falha de um transporte não desativa Kill Switch.

------------------------------------------------------------------------

## 9. Fase 6 --- Connection Manager e recuperação

**Objetivo:** automatizar seleção de transporte e recuperação após
mudanças de rede.

### Atividades

-   [ ] Definir máquina de estados.
-   [ ] Implementar testes de conectividade por perfil.
-   [ ] Implementar timeout por tentativa.
-   [ ] Implementar política de prioridade configurável.
-   [ ] Implementar reconexão com espera progressiva.
-   [ ] Detectar troca de interface, Wi-Fi e endereço.
-   [ ] Preservar Kill Switch durante a transição.
-   [ ] Implementar Egress Verifier.
-   [ ] Registrar motivo de falha por transporte.
-   [ ] Evitar tentativas simultâneas conflitantes.

### Entregáveis

-   Connection Manager.
-   Connectivity Monitor.
-   Egress Verifier.
-   Relatórios de tentativa e reconexão.

### Critérios de conclusão

-   O estado `CONNECTED` só ocorre após validação de túnel, rotas, DNS e
    egress.
-   A troca de transporte não cria janela de tráfego direto.
-   Mudança de rede dispara recuperação controlada.
-   Falhas são registradas e diagnosticáveis.

**Nota Android:** manter OpenVPN Connect oficial. Fornecer perfis
separados e documentar as limitações de automação. Testar Always-on VPN
e bloqueio de conexões sem VPN em dispositivos compatíveis.

------------------------------------------------------------------------

## 10. Fase 7 --- Home Server e DDNS

**Objetivo:** permitir instalação doméstica com IP público dinâmico.

### Atividades

-   [ ] Implementar Deployment Manager.
-   [ ] Detectar IPv4 e IPv6 públicos.
-   [ ] Detectar alteração de endereço.
-   [ ] Integrar provedor DDNS configurável.
-   [ ] Atualizar registros A e AAAA conforme conectividade real.
-   [ ] Detectar CGNAT com nível de confiança.
-   [ ] Comparar WAN e endereço público quando possível.
-   [ ] Testar acessibilidade de portas.
-   [ ] Implementar atualização de endpoint e reconexão.
-   [ ] Documentar requisitos de roteador e firewall.

### Entregáveis

-   DDNS Manager.
-   IP Monitor.
-   NAT/CGNAT Detector.
-   Home Connector.
-   Home Health.

### Critérios de conclusão

-   Alteração de IP atualiza o DDNS.
-   Clientes conseguem reconectar usando o nome DNS.
-   O diagnóstico não declara CGNAT sem evidência.
-   Quando não houver conectividade de entrada, o sistema recomenda
    Relay.

------------------------------------------------------------------------

## 11. Fase 8 --- Relay com WireGuard

**Objetivo:** permitir que Home Server atrás de CGNAT receba conexões de
clientes através de uma VPS intermediária.

### Atividades

-   [ ] Definir endereçamento privado do túnel WireGuard.
-   [ ] Configurar Home Server como iniciador do túnel.
-   [ ] Configurar Relay Server.
-   [ ] Implementar encaminhamento TCP.
-   [ ] Implementar encaminhamento UDP.
-   [ ] Definir encaminhamento de WSS, se aplicável.
-   [ ] Aplicar firewall restritivo no Relay.
-   [ ] Garantir OpenVPN terminando no Home Server.
-   [ ] Garantir NAT de saída no Home Server.
-   [ ] Implementar monitoramento e reconexão do túnel Relay.
-   [ ] Testar indisponibilidade do Home Server e do Relay.

### Entregáveis

-   Relay Server.
-   Relay Tunnel.
-   Relay Forwarding.
-   Relay Firewall.
-   Relay Monitor.

### Critérios de conclusão

-   Home Server estabelece túnel de saída para Relay sem port forwarding
    residencial.
-   Clientes chegam ao OpenVPN no Home Server através do Relay.
-   Relay não possui chaves privadas dos clientes.
-   Egress continua sendo a residência.
-   Falha do Home Server não causa egress pela VPS Relay.
-   UDP e TCP são testados separadamente.

------------------------------------------------------------------------

## 12. Fase 9 --- WebSocket sobre TLS

**Objetivo:** adicionar alternativa de transporte para redes que
permitem WebSocket sobre TLS, mas bloqueiam outros transportes.

### Atividades

-   [ ] Escolher adaptador cliente/servidor compatível com fluxo TCP
    OpenVPN.
-   [ ] Validar o transporte em laboratório antes de integrar.
-   [ ] Configurar endpoint WSS e certificado TLS.
-   [ ] Validar hostname e cadeia de certificados.
-   [ ] Implementar proxy/encaminhamento até OpenVPN TCP.
-   [ ] Testar WSS direto e, se necessário, WSS através do Relay.
-   [ ] Implementar timeout, keepalive e reconexão.
-   [ ] Medir overhead, latência e desempenho.
-   [ ] Testar em redes restritivas reais ou reproduzidas.

### Entregáveis

-   WebSocket Manager.
-   Configuração WSS.
-   Perfil WSS de cliente.
-   Testes de integração WSS.

### Critérios de conclusão

-   O fluxo OpenVPN atravessa WSS corretamente.
-   OpenVPN continua autenticando e criptografando ponta a ponta.
-   TLS é validado pelo cliente.
-   WSS mantém Full Tunnel e Kill Switch.
-   Falha de WSS não permite saída direta.
-   Limitações de redes com DPI e portais cativos estão documentadas.

------------------------------------------------------------------------

## 13. Fase 10 --- Monitoramento, auditoria e hardening

**Objetivo:** consolidar diagnóstico e operação segura.

### Atividades

-   [ ] Evoluir `guardiao.sh`.
-   [ ] Integrar estado de OpenVPN e WireGuard.
-   [ ] Integrar saúde dos transportes.
-   [ ] Integrar DNS e atualização de listas.
-   [ ] Integrar verificação de Full Tunnel.
-   [ ] Integrar detecção de vazamentos.
-   [ ] Integrar métricas de latência e perda.
-   [ ] Manter alertas Telegram existentes.
-   [ ] Revisar permissões, serviços e portas expostas.
-   [ ] Revisar logs para evitar exposição de segredos.
-   [ ] Documentar procedimentos de manutenção e recuperação.

### Entregáveis

-   Monitoramento integrado.
-   Security Audit.
-   Relatório de hardening.
-   Procedimentos operacionais.

### Critérios de conclusão

-   Falhas relevantes geram logs e alertas.
-   Diagnóstico identifica componente com falha.
-   Logs não expõem chaves ou credenciais.
-   Serviços e portas expostos correspondem ao deployment escolhido.

------------------------------------------------------------------------

## 14. Fase 11 --- P2P/NAT Traversal (futura)

**Objetivo:** avaliar conexão direta em cenários onde NAT traversal
possa melhorar a conectividade ou reduzir dependência de Relay.

Esta fase não faz parte do primeiro release.

### Atividades futuras

-   [ ] Avaliar viabilidade técnica e compatibilidade com OpenVPN.
-   [ ] Definir mecanismos de descoberta e coordenação.
-   [ ] Avaliar riscos de exposição de endereços.
-   [ ] Garantir que Full Tunnel continue obrigatório.
-   [ ] Definir fallback para Relay.
-   [ ] Testar diferentes tipos de NAT.

### Critério para iniciar

Somente iniciar após VPS, Home Server, Relay, WSS e mecanismos de
segurança estarem estáveis.

------------------------------------------------------------------------

## 15. Testes de regressão obrigatórios

Em cada release candidata, executar:

  Área         Teste                       Resultado obrigatório
  ------------ --------------------------- --------------------------------
  Segurança    Queda abrupta do OpenVPN    Tráfego externo bloqueado
  Segurança    IPv6 fora do túnel          Bloqueado
  Segurança    DNS externo                 Não escapa fora do túnel
  Rotas        Troca de Wi-Fi              Kill Switch permanece
  Transporte   UDP indisponível            Próximo perfil é testado
  Transporte   TCP indisponível            Próximo perfil é testado
  Transporte   WSS indisponível            Próximo perfil é testado
  Relay        Home Server desconectado    Sem egress pelo Relay
  DNS          Falha ao baixar blocklist   Última lista válida preservada
  PKI          Certificado revogado        Conexão rejeitada
  Firewall     Reinicialização             Política segura restaurada
  DDNS         Mudança de IP               Registro atualizado

Testes de regressão deverão ser repetidos após alterações de firewall,
rotas, DNS, OpenVPN, WSS ou Relay.

------------------------------------------------------------------------

## 16. Estratégia Git e publicação

Branches sugeridas: - `main`: versão estável atual. - `development`:
integração das melhorias. - Branches de tarefa: alterações isoladas por
módulo ou fase.

Fluxo:

``` text
main (produção atual)
   |
   +---- development
             |
             +---- feature/network-security
             +---- feature/dns-adblock
             +---- feature/openvpn-transports
             +---- feature/home-ddns
             +---- feature/relay
             +---- feature/websocket
```

Regras: - Não fazer experimentos diretamente em `main`. - Não enviar
segredos, certificados privados, credenciais ou logs sensíveis. - Cada
fase deverá ter commits identificáveis. - Testes deverão passar antes de
integrar à `development`. - Release candidata será validada na VPS de
testes. - Produção só será atualizada após aprovação explícita, backup e
plano de rollback.

------------------------------------------------------------------------

## 17. Critérios de release

### Release 0 --- Baseline e auditoria

-   Inventário da versão atual.
-   Ambiente de testes preparado.
-   Backup e rollback verificados.

### Release 1 --- Segurança de rede

-   Full Tunnel.
-   Kill Switch.
-   IPv4/IPv6.
-   DNS protegido.

### Release 2 --- DNS Protection

-   AdBlock.
-   Tracking Blocker.
-   Whitelist/Blacklist.
-   Atualização segura de listas.

### Release 3 --- Transportes básicos

-   OpenVPN UDP.
-   OpenVPN TCP.
-   Perfis de cliente.
-   Connection Manager inicial.

### Release 4 --- Home Server

-   DDNS.
-   Monitoramento de IP.
-   Diagnóstico de conectividade.

### Release 5 --- Relay

-   WireGuard persistente.
-   Encaminhamento TCP/UDP.
-   Egress pelo Home Server.

### Release 6 --- WSS

-   Encapsulamento WebSocket/TLS validado.
-   Perfis WSS.
-   Testes em redes restritivas.

### Release 7 --- Release estável

-   Monitoramento integrado.
-   Hardening.
-   Regressão completa.
-   Documentação final.
-   Plano de migração para produção.

P2P/NAT traversal será considerado em release posterior.

------------------------------------------------------------------------

## 18. Estado atual

No início deste roadmap, todas as fases estão **planejadas, não
implementadas e não validadas**.

  Fase                               Estado
  ---------------------------------- --------------
  0 --- Auditoria                    Não iniciada
  1 --- Estrutura modular            Não iniciada
  2 --- Full Tunnel / Kill Switch    Não iniciada
  3 --- IPv4 / IPv6 / DNS            Não iniciada
  4 --- AdBlock                      Não iniciada
  5 --- UDP / TCP                    Não iniciada
  6 --- Connection Manager           Não iniciada
  7 --- Home / DDNS                  Não iniciada
  8 --- Relay                        Não iniciada
  9 --- WSS                          Não iniciada
  10 --- Monitoramento / Hardening   Não iniciada
  11 --- P2P / NAT Traversal         Futuro

------------------------------------------------------------------------

## 19. Próxima ação

A próxima atividade é executar a **Fase 0 --- Preparação e auditoria**:

1.  Clonar o repositório em ambiente de desenvolvimento.
2.  Registrar a versão atual.
3.  Inventariar os scripts e serviços.
4.  Auditar firewall, OpenVPN, DNS e gerenciamento de clientes.
5.  Mapear o que será preservado, refatorado ou substituído.
6.  Preparar a VPS de testes sem tocar na VPS de produção.

Nenhum módulo novo deverá substituir a implementação atual antes de
existir um plano de migração, testes e rollback.
