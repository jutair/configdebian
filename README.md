ConfigDebian

Sistema completo para automação, monitoramento e gerenciamento de servidores Debian/Linux.

O ConfigDebian transforma uma instalação padrão do Debian em uma plataforma interativa de administração de VPS, oferecendo um painel centralizado para gerenciamento de usuários, OpenVPN, segurança, monitoramento, backup e manutenção do servidor.

Após a instalação, o painel administrativo é iniciado automaticamente sempre que um usuário acessa o servidor via SSH.

🌐 Requisitos de Rede

Caso o ConfigDebian seja instalado em um computador ou servidor localizado em sua residência, será necessário configurar o roteador para encaminhar as portas utilizadas pelo sistema.

As seguintes portas devem estar encaminhadas para o servidor:

22/TCP → SSH (acesso remoto);

1194/UDP → OpenVPN (VPN padrão).

Sem o encaminhamento dessas portas:

O acesso SSH pela Internet não funcionará;

Clientes externos não conseguirão conectar-se à VPN.

Exemplo:

Internet
    ↓
Roteador Residencial
    ├── Porta 22/TCP   → Servidor Debian
    └── Porta 1194/UDP → Servidor Debian

VPS em Nuvem

Em provedores como:

DigitalOcean

AWS

Microsoft Azure

normalmente não é necessário configurar Port Forwarding, pois a VPS já possui um endereço IP público.

Entretanto, é necessário liberar as portas no firewall do provedor (Security Groups, Firewall ou Network Security Groups).

🚀 Recursos

Instalação automatizada da VPS;

Painel administrativo interativo em modo texto;

Inicialização automática do painel após login SSH;

Dashboard em tempo real;

Gerenciamento completo do OpenVPN;

Administração de usuários Linux e Samba;

Gerenciamento avançado de rede e segurança;

Sistema de backup e restauração;

Atualização centralizada dos scripts;

Monitoramento contínuo do servidor;

Integração com Telegram para alertas;

Modo manutenção protegido;

Proteção contra acessos não autorizados.

🖥️ Sistemas Operacionais Suportados

Debian 11

Debian 12

Distribuições derivadas podem funcionar, porém não são oficialmente suportadas.

📦 Instalação

Instalação rápida

wget https://raw.githubusercontent.com/jutair/configdebian/main/setup_vps.sh

chmod +x setup_vps.sh

sudo ./setup_vps.sh

Ou:

curl -O https://raw.githubusercontent.com/jutair/configdebian/main/setup_vps.sh

chmod +x setup_vps.sh

sudo ./setup_vps.sh

⚙️ Processo de Instalação

Durante a execução do setup_vps.sh, o sistema realiza automaticamente:

Verificação de privilégios administrativos;

Cadastro do Administrador e Operador;

Configuração opcional do Telegram;

Criação da estrutura de diretórios;

Instalação das dependências do sistema;

Configuração automática do fuso horário;

Download dos módulos diretamente do GitHub;

Criação dos usuários Linux;

Configuração do SSH;

Configuração da inicialização automática do painel;

Aplicação das políticas de segurança;

Inicialização do sistema Guardião.

Estrutura criada

/opt/configdebian
/etc/vps_protecao

Arquivos de configuração

/etc/vps_protecao/admin.conf
/etc/vps_protecao/telegram.conf

🔄 Fluxo de Funcionamento

Instalação
     ↓
Configuração Automática
     ↓
Login SSH
     ↓
Inicialização do Menu
     ↓
Administração da VPS

🖥️ Painel Administrativo (menu.sh)

O menu.sh é o núcleo do ConfigDebian.

Sempre que um usuário acessar a VPS via SSH, o painel será iniciado automaticamente.

Menu Principal

[1] Dashboard em Tempo Real
[2] Gerenciar OpenVPN
[3] Rede & Segurança
[4] Gerenciar Usuários
[5] Atualizar Sistema / Painel
[6] Backup e Restauração
[8] Manutenção (Admin)
[0] Sair

📊 Dashboard

Exibe informações em tempo real:

Sistema

Data e hora;

Endereço IP público;

Uptime.

Recursos

Utilização da CPU;

Consumo de memória RAM;

Espaço em disco.

Rede

Tráfego da interface principal;

Tráfego da VPN.

Conexões

Clientes OpenVPN conectados;

Sessões SSH ativas.

Segurança

Quantidade de banimentos;

Eventos registrados pelo Guardião.

🔐 Gerenciamento OpenVPN (open_vpn_conf.sh)

Módulo responsável pela instalação e administração completa da infraestrutura OpenVPN.

Funcionalidades

Instalação

Instalação automática do servidor OpenVPN;

Configuração de portas e protocolos;

Configuração de NAT e roteamento;

Definição de DNS para clientes.

Clientes VPN

Criar clientes;

Revogar clientes;

Excluir clientes;

Gerar arquivos .ovpn;

Consultar clientes cadastrados.

Monitoramento

Clientes conectados;

IP remoto;

IP VPN atribuído;

Tempo de conexão;

Estatísticas de tráfego.

Serviço OpenVPN

Iniciar serviço;

Parar serviço;

Reiniciar serviço;

Consultar status.

PKI

Gerenciamento da CA;

Certificados;

Chaves privadas;

Lista de certificados revogados (CRL).

🌐 Rede e Segurança (gerencia_rede.sh)

Menu Principal

[1] Logs do Sistema
[2] Firewall e Segurança
[3] Testar Velocidade
[4] SSH Config (Admin)
[5] VnStat (Consumo)
[6] Alerta Telegram (Admin)
[7] Restaurar Segurança Padrão
[0] Voltar

📄 Logs do Sistema

Permite visualizar:

Logs de autenticação;

Logs do sistema;

Logs SSH;

Eventos de segurança.

🛡️ Firewall e Segurança

Permite:

Banir IP manualmente;

Desbanir IP;

Consultar IPs bloqueados;

Monitorar Fail2Ban;

Gerenciar whitelist;

Diagnosticar ataques SSH.

Arquivo da whitelist:

/etc/vps_protecao/whitelist.conf

⚡ Teste de Velocidade

Executa testes utilizando:

speedtest-cli

Exibindo:

Download;

Upload;

Latência.

🔐 SSH Config (Admin)

Disponível apenas para o Administrador principal.

Arquivo gerenciado:

/etc/ssh/sshd_config

Funcionalidades

Alterar Porta SSH

Modifica a porta do serviço SSH;

Atualiza automaticamente o firewall;

Reinicia o serviço SSH.

Permitir/Bloquear Login Root

Permite configurar:

PermitRootLogin yes
PermitRootLogin no
PermitRootLogin prohibit-password

Ativar/Desativar Autenticação por Senha

Permite configurar:

PasswordAuthentication yes
PasswordAuthentication no

Desconectar Usuários Ativos

Permite:

Listar sessões SSH;

Visualizar IPs conectados;

Encerrar sessões específicas.

Visualizar Sessões SSH

Exibe:

Usuário;

Endereço IP;

Horário do login;

Terminal utilizado.

Reiniciar Serviço SSH

Executa:

systemctl restart ssh

Verificar Configuração Atual

Exibe:

Porta atual;

Status do login root;

Status da autenticação por senha.

📈 Monitoramento de Consumo

Utiliza:

vnstat

Exibe:

Consumo diário;

Consumo mensal;

Tráfego recebido;

Tráfego transmitido.

📨 Configuração do Telegram

Permite configurar:

Token do Bot Telegram;

Chat ID.

Arquivo:

/etc/vps_protecao/telegram.conf

🔄 Restaurar Segurança Padrão

Executa automaticamente:

Reset do UFW;

Reconfiguração do SSH;

Reaplicação das regras de firewall;

Reinicialização do Guardião;

Reconfiguração do NTP.

👥 Gerenciamento de Usuários (usuarios.sh)

Permite:

Criar usuários Linux;

Excluir usuários;

Alterar senhas;

Gerenciar grupos;

Configurar acesso SSH;

Gerenciar usuários Samba;

Auditoria de usuários.

🔄 Atualização do Sistema (update_sistema.sh)

Responsável por:

Atualizar scripts;

Sincronizar arquivos com o GitHub;

Aplicar correções e melhorias.

Atualização manual:

sudo /opt/configdebian/update_sistema.sh

💾 Backup e Restauração (backup.sh)

Permite:

Criar backups;

Restaurar backups;

Preservar configurações críticas;

Facilitar migração entre servidores.

🛠️ Modo Manutenção

Disponível através da opção:

[8] Manutenção

Características:

Acesso direto ao shell Linux;

Restrito ao Administrador principal;

Acesso irrestrito para root;

Registro de eventos;

Integração com Telegram.

Tentativas de acesso não autorizadas podem:

Ser registradas;

Gerar alertas via Telegram;

Encerrar automaticamente sessões SSH.

🔒 Segurança

O ConfigDebian implementa diversas medidas de proteção:

Controle de acesso administrativo;

Firewall centralizado;

Proteção contra Fork Bomb;

Monitoramento contínuo;

Registro de eventos;

Proteção contra esgotamento de memória;

Encerramento automático de acessos não autorizados.

📁 Estrutura do Projeto

O repositório mantém os scripts Bash originais e os componentes Python introduzidos durante a modularização.

configdebian/
├── config/
│   ├── deployment.conf
│   ├── network.conf
│   ├── ipv4.conf
│   ├── ipv6.conf
│   ├── transport.conf
│   ├── relay.conf
│   ├── security.conf
│   ├── dns/
│   │   ├── default.conf
│   │   ├── instance_01.conf
│   │   └── instance_02.conf
│   └── server/
│       ├── instance_01.conf
│       └── instance_02.conf
│
├── core/
│   ├── configuration_loader.py
│   ├── configuration_manager.py
│   ├── configuration_schema.py
│   ├── configuration_validator.py
│   ├── database.py
│   ├── execution_context.py
│   ├── execution_manager.py
│   ├── lock_manager.py
│   ├── operation_manager.py
│   └── process_identity.py
│
├── migrations/
│   ├── 001_initial_schema.sql
│   ├── 002_migration_tracking.sql
│   ├── 003_operation_relationships.sql
│   ├── 004_operation_history_protection.sql
│   ├── 005_operation_state_machine.sql
│   ├── 006_operation_executions.sql
│   └── 007_execution_lease_precision.sql
│
├── tests/
│   ├── test_configuration_loader.py
│   ├── test_configuration_manager.py
│   ├── test_configuration_schema.py
│   ├── test_configuration_validator.py
│   ├── test_database.py
│   ├── test_execution_context.py
│   ├── test_execution_manager.py
│   ├── test_lock_manager.py
│   ├── test_operation_manager.py
│   └── test_process_identity.py
│
├── docs/
│   └── CORE_INTERFACES.md
│
├── ARCHITECTURE.md
├── DATABASE_SCHEMA.md
├── ROADMAP.md
├── README.md
├── requirements-dev.txt
│
├── setup_vps.sh
├── menu.sh
├── usuarios.sh
├── gerencia_rede.sh
├── open_vpn_conf.sh
├── update_sistema.sh
├── backup.sh
├── guardiao.sh
├── client-connect.sh
├── client-disconnect.sh
├── configura_sistema.sh
├── cpu_openvpn_monitor.sh
├── login.sh
├── swap_allocate.sh
└── ipv6.txt

A estrutura representa os componentes existentes no repositório. Os módulos planejados para fases futuras serão adicionados gradualmente, conforme sua implementação.

📋 Requisitos

Debian 11 ou superior;

Acesso root ou sudo;

Conexão com a Internet.

🧑‍💻 Desenvolvimento

Ambiente de desenvolvimento

Ambiente de referência utilizado durante o desenvolvimento:

Debian 13;

Python 3.13;

Ambiente virtual Python (venv);

pytest 9.2.

Preparação do ambiente

Clone o repositório:

git clone https://github.com/jutair/configdebian.git
cd configdebian

Crie o ambiente virtual:

python3 -m venv .venv

Ative o ambiente:

source .venv/bin/activate

Instale as dependências de desenvolvimento:

pip install -r requirements-dev.txt

Execução dos testes

Para executar toda a suíte:

.venv/bin/python -m pytest -v

Para executar os testes de um componente específico:

.venv/bin/python -m pytest tests/test_configuration_manager.py -v

Os testes estão organizados em arquivos separados por componente dentro do diretório tests/.

Documentação técnica

Os documentos técnicos do projeto estão organizados em:

Arquivo

Descrição

ARCHITECTURE.md

Arquitetura geral e decisões de projeto.

ROADMAP.md

Planejamento e fases de desenvolvimento.

DATABASE_SCHEMA.md

Estrutura do banco de dados e migrações.

docs/CORE_INTERFACES.md

Interfaces e dependências dos componentes Python.

Gerenciamento de configurações

Os arquivos de configuração estão organizados no diretório config/.

O carregamento e a validação são realizados pelos seguintes componentes:

configuration_manager.py: carregamento e disponibilização das configurações;

configuration_schema.py: definição do esquema esperado;

configuration_validator.py: validação estrutural e dos valores;

configuration_loader.py: integração entre carregamento e validação.

Configurações inválidas devem ser rejeitadas antes de sua aplicação.

Segurança e credenciais

Segredos e credenciais não devem ser armazenados no repositório.

Arquivos de credenciais devem permanecer separados das configurações públicas e possuir permissões restritas no sistema de arquivos.

As regras correspondentes estão definidas no .gitignore.

🤝 Contribuições

Contribuições são bem-vindas.

Faça um Fork do projeto;

Crie uma branch:

git checkout -b minha-feature

Faça suas alterações;

Realize commit das modificações;

Envie um Pull Request.

📄 Licença

Este projeto está licenciado sob a licença MIT.

Consulte o arquivo LICENSE para mais informações.
