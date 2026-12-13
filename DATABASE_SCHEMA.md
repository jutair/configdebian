# ConfigDebian — Database Schema

**Status:** versão revisada para auditoria  
**Schema version:** 1  
**Banco:** SQLite 3  
**Migração:** `migrations/001_initial_schema.sql`

> Estes arquivos descrevem o esquema proposto. A migração ainda não foi aplicada a nenhuma VPS. O primeiro uso deverá ocorrer exclusivamente no ambiente isolado de desenvolvimento em Frankfurt. A VPN de produção no Brasil permanece intocada.

## 1. Objetivos e limites

O banco mantém metadados administrativos, inventário da PKI, perfis, alocações de IP, sessões, amostras brutas de tráfego, operações multi-etapas e auditoria.

O SQLite não substitui:
- Easy-RSA/PKI como fonte criptográfica de emissão, validade e revogação.
- OpenVPN como fonte operacional do estado das sessões.
- O sistema de arquivos protegido como armazenamento de certificados, chaves e perfis exportados.

**Nunca armazenar no banco:** chaves privadas, senhas, tokens, conteúdo de arquivos `.ovpn` ou outros segredos. Referências externas a material sensível devem ser tratadas como metadados protegidos, nunca como o próprio segredo.

## 2. Decisões de modelagem

### 2.1 Identificadores
- Chaves primárias usam UUID v4 em texto canônico.
- UUIDs são gerados e validados pela aplicação. O SQL verifica o comprimento básico, não a versão/variantes completas.
- UUID identifica permanentemente a entidade; renomear usuário ou dispositivo não altera seu UUID.
- UUID não é credencial de autenticação.

### 2.2 Datas
- Datas em UTC, formato ISO 8601, preferencialmente `YYYY-MM-DDTHH:MM:SS.SSSZ`.
- A aplicação valida e normaliza datas.
- Para medições, a aplicação define intervalos de início inclusivo e fim exclusivo.

### 2.3 Exclusão e histórico
- Entidades históricas usam `ON DELETE RESTRICT`.
- Usuários e dispositivos são bloqueados, desativados ou aposentados; não são removidos fisicamente por operações administrativas normais.
- Certificados revogados/expirados permanecem registrados.
- `audit_log` é append-only, protegido contra UPDATE e DELETE.
- Não há expurgo automático nesta versão.

### 2.4 Usuários e dispositivos
- `users.username` é único sem distinção entre maiúsculas e minúsculas.
- Um usuário pode possuir vários dispositivos.
- Cada dispositivo possui UUID e `common_name` estável, derivado do UUID, por exemplo `dev-<uuid>`.
- O nome amigável do dispositivo pode mudar sem alterar seu UUID/CN.
- Estados de usuário: `active`, `blocked`, `disabled`.
- Estados de dispositivo: `active`, `blocked`, `disabled`, `retired`. Revogação criptográfica pertence ao certificado, não ao estado do dispositivo.

Bloquear um usuário deve impedir novas autenticações de todos os seus dispositivos e iniciar a política de encerramento das sessões existentes. O banco, isoladamente, não encerra sessões.

### 2.5 PKI
- `certificate_authorities` registra cada CA.
- `certificates` registra cada certificado emitido e a CA correspondente.
- Número de série é único dentro de uma CA; fingerprint SHA-256 é globalmente único.
- O CN do certificado deve corresponder ao CN do dispositivo.
- Chaves privadas nunca são armazenadas no SQLite. `private_key_ref` é apenas uma referência opcional a armazenamento externo protegido.
- O estado criptográfico real deve ser reconciliado com a PKI/Easy-RSA e a CRL.

Estados de certificado: `pending`, `active`, `revocation_pending`, `revoked`, `expired`, `failed`.  
Estados de CA: `active`, `disabled`, `retired`.  
Estados de CRL: `generated`, `validated`, `installed`, `superseded`, `failed`.

Somente uma CRL por CA pode estar marcada como `installed` ao mesmo tempo. Ao instalar uma nova, a aplicação deve atualizar a anterior para `superseded` na mesma operação lógica.

SQLite + PKI + CRL não formam uma transação atômica. `operations` e `operation_events` registram as etapas, falhas e recuperação.

### 2.6 Perfis
Na primeira versão, cada dispositivo pode ter **no máximo um perfil ativo**. `device_profiles` preserva o histórico de atribuições. Para trocar o perfil, a aplicação encerra a atribuição anterior (`revoked_at`) e cria outra.

Uma atribuição de perfil guarda a relação histórica entre dispositivo e perfil. `connections.device_profile_id` referencia essa atribuição específica, preservando qual associação estava em vigor na sessão. A aplicação só pode criar nova atribuição para perfil ativo e deve tratar desativação de perfil com encerramento controlado das atribuições.

### 2.7 Endereços IP
- `address` é texto IPv4/IPv6 normalizado pela aplicação.
- `address_family` aceita 4 ou 6.
- Um índice parcial impede que o mesmo endereço esteja em duas alocações ativas.
- A aplicação valida que o endereço realmente corresponde à família declarada e pertence ao pool correto.
- O histórico de alocações é preservado após liberação.

### 2.8 Conexões
- Uma sessão referencia o dispositivo e, quando conhecido, o certificado efetivamente utilizado.
- Chaves estrangeiras compostas impedem associar à sessão certificado ou atribuição de perfil pertencente a outro dispositivo.
- `server_instance` identifica a instância OpenVPN; não presumir `tun0`.
- `transport` descreve o transporte OpenVPN: `udp`, `tcp` ou `wss`.
- `connection_path` descreve o caminho: `direct` ou `relay`. Relay é topologia/caminho, não protocolo de transporte.
- `remote_ip` é a origem observada pelo servidor; `virtual_ip` é o endereço VPN.
- Uma conexão `connected` não tem `disconnected_at`; estados terminais exigem horário de encerramento.
- A reconciliação compara registros com o status operacional do servidor e finaliza sessões órfãs.

### 2.9 Tráfego
`traffic_samples` preserva leituras brutas e absolutas dos contadores:
- OpenVPN: amostra associada a dispositivo, conexão e instância.
- Interface: amostra associada a uma interface.
- `counter_epoch` identifica uma sequência contínua de contadores. Reset/reinicialização inicia novo epoch.
- `sample_key` é gerada pelo coletor e garante idempotência: a mesma amostra não pode ser inserida duas vezes.
- Colunas `bytes_rx_total` e `bytes_tx_total` representam a perspectiva da fonte, não upload/download universais.
- Para OpenVPN observado no servidor, bytes recebidos pelo servidor correspondem ao upload do cliente; bytes enviados pelo servidor correspondem ao download do cliente.
- Para interfaces, RX/TX são observados pela perspectiva da própria interface do servidor.
- Deltas e relatórios são calculados pela aplicação entre amostras válidas do mesmo epoch. Contador menor não gera delta negativo; deve ser tratado como reset/anomalia.
- Medição individual e medição de interface são dimensões diferentes e não devem ser somadas como se fossem categorias independentes.

### 2.10 Operações e auditoria
- `operations` guarda o estado atual de uma operação multi-etapas.
- `operation_events` guarda cada transição/etapa em ordem temporal.
- `audit_log` registra ator, ação, entidade, resultado e data; é append-only.
- `actor_type` permite `user`, `admin` ou `system`. O nome do ator é preservado como snapshot; a FK opcional é apenas uma referência adicional.
- Nunca registrar senhas, tokens, chaves privadas ou conteúdo de perfis `.ovpn`.

## 3. Modelo relacional

```text
users 1 ─── N devices
devices 1 ─── N certificates
certificate_authorities 1 ─── N certificates
certificate_authorities 1 ─── N certificate_revocation_lists
devices 1 ─── N device_profiles N ─── 1 profiles
devices 1 ─── N ip_allocations
devices 1 ─── N connections
devices 1 ─── N traffic_samples (OpenVPN)
connections 1 ─── N traffic_samples (OpenVPN)
operations 1 ─── N operation_events
audit_log (append-only)
settings (configurações não secretas)
```

## 4. Catálogo de tabelas

| Tabela | Responsabilidade |
|---|---|
| `users` | Identidade administrativa do usuário VPN |
| `devices` | Equipamentos pertencentes a um usuário |
| `certificate_authorities` | Inventário das autoridades certificadoras |
| `certificates` | Histórico de certificados emitidos |
| `certificate_revocation_lists` | Histórico de CRLs geradas e instaladas |
| `profiles` | Perfis e políticas não secretas |
| `device_profiles` | Histórico de associação dispositivo/perfil |
| `ip_allocations` | Histórico de endereços IPv4/IPv6 |
| `connections` | Sessões observadas pelo OpenVPN |
| `traffic_samples` | Leituras originais de contadores |
| `operations` | Estado atual de operações multi-etapas |
| `operation_events` | Histórico das etapas das operações |
| `audit_log` | Histórico administrativo imutável |
| `settings` | Configurações não secretas |

## 5. Integridade e responsabilidades da aplicação

A migração aplica chaves estrangeiras, restrições `CHECK`, índices e triggers. Algumas validações dependem da aplicação porque SQLite não possui validação IP nativa:
- UUID v4 completo.
- Endereço IPv4/IPv6 e pertencimento ao pool.
- Fingerprint e serial em formato esperado.
- Datas ISO 8601 e ordenação temporal.
- Caminhos confinados aos diretórios permitidos.
- `sample_key` determinística/idempotente.
- Política de autorização para criar atribuições e conexões.

A aplicação deve:
- Ativar `PRAGMA foreign_keys=ON` em cada conexão.
- Configurar `PRAGMA busy_timeout`.
- Usar transações curtas.
- Configurar `journal_mode=WAL` durante inicialização controlada.
- Configurar `synchronous=FULL` em cada conexão que precise dessa garantia.
- Tratar `SQLITE_BUSY` com retry limitado.
- Não manter transações abertas durante comandos externos demorados (Easy-RSA, OpenVPN, filesystem).
- Não confiar exclusivamente nos estados do SQLite para autorizar certificados ou considerar sessões ativas.

## 6. Configuração e backup SQLite

Por conexão:
- `PRAGMA foreign_keys = ON;`
- `PRAGMA busy_timeout = 5000;`
- `PRAGMA synchronous = FULL;`

Na inicialização controlada do banco:
- `PRAGMA journal_mode = WAL;`

Backups devem usar a API de backup do SQLite ou procedimento que considere WAL. Não copiar somente o `.db` enquanto o banco estiver ativo. Testar restauração regularmente.

## 7. Migrações

- `PRAGMA user_version` identifica a versão do esquema.
- `migrations/001_initial_schema.sql` cria a versão 1.
- O migration runner verifica a versão e não reaplica migração já executada.
- O runner deve ativar foreign keys antes de iniciar a transação do arquivo.
- O arquivo SQL controla sua própria transação; o runner não deve abrir uma transação externa concorrente.
- Fazer backup prévio e verificação posterior.
- Executar `PRAGMA foreign_key_check` e `PRAGMA integrity_check` nos testes.

## 8. Fora do escopo da primeira migração

- Gestão de segredos e armazenamento de chaves privadas.
- Implementação do serviço PKI/Easy-RSA.
- Geração e distribuição efetiva da CRL.
- Firewall, DNS e roteamento.
- Coletores OpenVPN/vnStat.
- Expurgo automático.
- Multi-servidor distribuído/sincronização entre bancos.
- Migração de dados da VPN de produção.

## 9. Critérios de aceite

1. Revisão das tabelas, estados e relacionamentos.
2. Testes de integridade referencial.
3. Testes de unicidade de UUID, CN, serial por CA e fingerprint.
4. Teste de apenas um perfil ativo por dispositivo.
5. Teste de não reutilizar IP ainda alocado.
6. Teste de associação certificado/dispositivo.
7. Teste de associação conexão/dispositivo/perfil.
8. Teste de idempotência das amostras.
9. Teste de imutabilidade do audit log e da retenção de usuários.
10. Teste de estados temporais das conexões.
11. Testes de rollback e recuperação de operações.
12. `PRAGMA foreign_key_check` sem resultados.
13. `PRAGMA integrity_check` retornando `ok`.

## 10. Segurança do ambiente

O primeiro uso será exclusivamente na VPS DigitalOcean de desenvolvimento em Frankfurt. A VPS de produção no Brasil não será consultada, modificada ou usada para importar chaves, certificados ou dados. A PKI do laboratório será independente.
