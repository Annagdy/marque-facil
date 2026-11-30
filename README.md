# Marque Fácil

Aplicação de agendamento dividida em três microserviços de negócio, implantados como aplicações Python gerenciadas (sem containers):

| Serviço | Responsabilidade | Banco independente |
|---|---|---|
| **Pacientes** | Cadastro, autenticação e dados de pacientes | PostgreSQL gerenciado |
| **Médicos** | Cadastro, autenticação, busca e especialidades | PostgreSQL gerenciado |
| **Agenda/Calendário** | Disponibilidade, consultas, marcação e cancelamento | PostgreSQL gerenciado |

O frontend Vue é publicado separadamente como site estático. Ele chama cada API diretamente; não há gateway ou proxy obrigatório. Os serviços compartilham uma chave JWT e usam `INTERNAL_SERVICE_TOKEN` nas chamadas servidor-a-servidor. Os bancos não compartilham tabelas; a agenda guarda IDs e nomes de referência.

Stack: Vue 3 + Vite · FastAPI · SQLAlchemy · PostgreSQL gerenciado.

## Exemplo de implantação multicloud sem containers

Uma distribuição possível para o trabalho:

| Componente | Provedor/plataforma | Forma de execução |
|---|---|---|
| Pacientes | AWS Elastic Beanstalk, plataforma Python gerenciada | Código Python + `Procfile` |
| Médicos | Azure App Service, runtime Python | Código Python + comando de inicialização |
| Agenda/Calendário | Azure App Service, runtime Python | Código Python + comando de inicialização |
| Frontend | AWS Amplify Hosting | Build Vue publicado como arquivos estáticos |
| Bancos | Amazon RDS e Azure Database for PostgreSQL | Serviços de banco gerenciados |

Use as plataformas **de código/runtime Python**, não opções de imagem Docker, container ou container app.

### Publicar as APIs

Publique o conteúdo da pasta `backend/` como código-fonte em cada aplicação. `requirements.txt` instala as dependências Python; não é necessário construir imagem. Cada instância da API precisa de sua própria configuração e banco:

1. **Pacientes / AWS Elastic Beanstalk:** configure `SERVICE=pacientes`, `PORT=8000` e `DATABASE_URL` do banco de pacientes. O `Procfile` inicia o módulo indicado por `SERVICE`.
2. **Médicos / Azure App Service:** use runtime Python 3.12, configure a instalação de dependências pelo `requirements.txt`, e comando de inicialização `uvicorn services.medicos.main:app --host 0.0.0.0 --port 8000`.
3. **Agenda / Azure App Service:** mesma configuração de runtime, com comando `uvicorn services.agenda.main:app --host 0.0.0.0 --port 8000`.

No Azure, configure o diretório de origem como `backend/` e use o build de código Python da plataforma. Não selecione implantação de container.

Crie um PostgreSQL gerenciado independente para cada serviço e configure `DATABASE_URL` no respectivo ambiente. As tabelas são criadas pelo serviço na inicialização. Use URLs com TLS conforme exigido pelo provedor, por exemplo `?sslmode=require`.

### Configurar comunicação entre provedores

Defina as variáveis no painel de cada aplicação:

| Variável | Configuração |
|---|---|
| `SECRET_KEY` | Mesmo valor aleatório nos três serviços; assina e valida os JWTs |
| `INTERNAL_SERVICE_TOKEN` | Mesmo token aleatório e distinto da chave JWT; protege as rotas internas |
| `DOCTORS_URL` | URL HTTPS da API de médicos |
| `CALENDAR_URL` | URL HTTPS da API de agenda |
| `CORS_ORIGINS` | Origem HTTPS do frontend; liste origens adicionais separadas por vírgula |
| `TZ_CLINICA` | Fuso da clínica, padrão `America/Sao_Paulo` |
| `SEED` | `0` em produção; `1` somente para demonstração |

As rotas `/internal/...` exigem o cabeçalho `X-Internal-Token`; não as exponha sem esse segredo. Configure health checks nas rotas `/api/pacientes/health`, `/api/medicos/health` e `/api/agenda/health`.

### Publicar o frontend estático

Configure o AWS Amplify para executar na pasta `frontend/`:

```bash
npm install
npm run build
```

Antes do build, configure estas variáveis no ambiente de build do frontend com as URLs base HTTPS (sem `/api` no final):

```text
VITE_PACIENTES_API_URL=https://<host-pacientes>
VITE_MEDICOS_API_URL=https://<host-medicos>
VITE_AGENDA_API_URL=https://<host-agenda>
```

Adicione a URL final do site a `CORS_ORIGINS` nos três serviços. Como as URLs são embutidas durante o build, gere novamente o frontend se os endereços das APIs mudarem. O arquivo [.env.example](<./.env.example>) lista as variáveis esperadas.

## Desenvolvimento local sem containers

Instale PostgreSQL localmente e crie três databases (`pacientes`, `medicos` e `agenda`). Instale as dependências em `backend/` (`pip install -r requirements-dev.txt`) e `frontend/` (`npm install`). Inicie cada serviço em um terminal PowerShell separado, a partir da pasta `backend/`. Use os mesmos valores de `SECRET_KEY`, `INTERNAL_SERVICE_TOKEN` e `CORS_ORIGINS` nos três terminais e ajuste usuário/senha nas URLs conforme sua instalação.

**Pacientes (porta 8001):**

```powershell
$env:DATABASE_URL="postgresql://postgres:SENHA@localhost:5432/pacientes"; $env:SECRET_KEY="chave-local-para-desenvolvimento"; $env:INTERNAL_SERVICE_TOKEN="token-interno-local"; $env:CORS_ORIGINS="http://localhost:5173"; $env:SEED="1"; uvicorn services.pacientes.main:app --reload --port 8001
```

**Médicos (porta 8002):**

```powershell
$env:DATABASE_URL="postgresql://postgres:SENHA@localhost:5432/medicos"; $env:SECRET_KEY="chave-local-para-desenvolvimento"; $env:INTERNAL_SERVICE_TOKEN="token-interno-local"; $env:CORS_ORIGINS="http://localhost:5173"; $env:CALENDAR_URL="http://localhost:8003"; $env:SEED="1"; uvicorn services.medicos.main:app --reload --port 8002
```

**Agenda (porta 8003):**

```powershell
$env:DATABASE_URL="postgresql://postgres:SENHA@localhost:5432/agenda"; $env:SECRET_KEY="chave-local-para-desenvolvimento"; $env:INTERNAL_SERVICE_TOKEN="token-interno-local"; $env:CORS_ORIGINS="http://localhost:5173"; $env:DOCTORS_URL="http://localhost:8002"; $env:SEED="1"; uvicorn services.agenda.main:app --reload --port 8003
```

Em outro terminal:

```powershell
cd frontend
npm run dev
```

Abra http://localhost:5173. O Vite encaminha cada prefixo `/api` diretamente à porta do respectivo serviço.

## API e documentação

Cada aplicação serve sua própria documentação Swagger:

- Pacientes: `/api/pacientes/docs`
- Médicos: `/api/medicos/docs`
- Agenda: `/api/agenda/docs`

O login tenta autenticar primeiro no serviço de pacientes e depois no de médicos. Os serviços validam o JWT usando `SECRET_KEY`; o calendário persiste nomes de referência junto às consultas para não depender de consultas distribuídas ao exibir cada registro.

Cada serviço verifica a unicidade do e-mail apenas no próprio banco. Como pacientes e médicos usam bancos independentes, o mesmo e-mail pode ser cadastrado uma vez em cada serviço. Os dados da versão monolítica não são migrados automaticamente; preserve o banco antigo até definir a migração.

## Testes

```powershell
cd backend
pip install -r requirements-dev.txt
pytest
```

Os testes criam um SQLite temporário e isolado para não depender de um PostgreSQL em execução; o SQLite não é usado como banco dos serviços.

## Estrutura

```text
backend/
  services/
    pacientes/     API e modelo do domínio de pacientes
    medicos/       API e modelo do domínio médico
    agenda/        API, calendário e modelo de horários/consultas
  shared/          JWT, configuração, sessão SQLAlchemy e schemas comuns
  Procfile         inicialização Python genérica para Elastic Beanstalk
  slots_logic.py   geração de horários
  tests/           testes
frontend/          Vue 3 + Vite; build estático para hosting
```
