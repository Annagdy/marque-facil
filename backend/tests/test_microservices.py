import os
import tempfile
from datetime import timedelta

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("sqlalchemy")
pytest.importorskip("httpx")

# SQLite is only used as an isolated test database; deployed services use PostgreSQL.
_tmp = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp}/microservices.db"
os.environ["SECRET_KEY"] = "chave-de-teste-" + "m" * 40
os.environ["INTERNAL_SERVICE_TOKEN"] = "token-interno-de-teste"
os.environ["CORS_ORIGINS"] = "http://localhost:5173"
os.environ["SEED"] = "0"

from fastapi.testclient import TestClient  # noqa: E402

from services.agenda import main as agenda_main  # noqa: E402
from services.medicos import main as medicos_main  # noqa: E402
from services.pacientes import main as pacientes_main  # noqa: E402
from shared.tempo import agora  # noqa: E402


@pytest.fixture
def servicos(monkeypatch):
    monkeypatch.setattr(medicos_main, "horarios_livres", lambda _: 0)
    monkeypatch.setattr(agenda_main, "validar_medico", lambda medico_id: {"id": medico_id})
    with (
        TestClient(pacientes_main.app) as pacientes,
        TestClient(medicos_main.app) as medicos,
        TestClient(agenda_main.app) as agenda,
    ):
        yield pacientes, medicos, agenda


def cadastrar(client, path, nome, email, papel, especialidade=None):
    response = client.post(
        path,
        json={
            "nome": nome,
            "email": email,
            "senha": "segredo1",
            "papel": papel,
            "especialidade": especialidade,
        },
    )
    assert response.status_code == 201, response.text
    data = response.json()
    return data["usuario"], {"Authorization": f"Bearer {data['access_token']}"}


def test_fluxo_independente_de_paciente_medico_e_agenda(servicos):
    pacientes, medicos, agenda = servicos
    paciente, h_paciente = cadastrar(
        pacientes,
        "/api/pacientes/auth/cadastro",
        "Paciente de Teste",
        "paciente@micro.example",
        "paciente",
    )
    medico, h_medico = cadastrar(
        medicos,
        "/api/medicos/auth/cadastro",
        "Dra. Micro",
        "paciente@micro.example",
        "medico",
        "Clínica",
    )
    token_interno = {"X-Internal-Token": "token-interno-de-teste"}
    assert pacientes.get(f"/internal/pacientes/{paciente['id']}").status_code == 403
    assert pacientes.get(
        f"/internal/pacientes/{paciente['id']}", headers=token_interno
    ).status_code == 200
    assert medicos.get(f"/internal/medicos/{medico['id']}").status_code == 403
    assert medicos.get(
        f"/internal/medicos/{medico['id']}", headers=token_interno
    ).status_code == 200
    preflight = pacientes.options(
        "/api/pacientes/auth/login",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "POST",
        },
    )
    assert preflight.headers["access-control-allow-origin"] == "http://localhost:5173"

    dia = (agora() + timedelta(days=1)).date()
    criado = agenda.post(
        "/api/agenda/slots/gerar",
        headers=h_medico,
        json={
            "data_inicio": dia.isoformat(),
            "data_fim": dia.isoformat(),
            "dias_semana": list(range(7)),
            "faixas": [{"inicio": "08:00", "fim": "10:00"}],
            "duracao_min": 60,
        },
    )
    assert criado.status_code == 200 and criado.json()["criados"] == 2

    slots_response = agenda.get(
        f"/api/agenda/medicos/{medico['id']}/slots",
        headers=h_paciente,
        params={"inicio": dia.isoformat(), "fim": dia.isoformat()},
    )
    assert slots_response.status_code == 200
    slot = slots_response.json()[0]
    assert slot["livre"] is True
    assert agenda.post(
        f"/api/agenda/slots/{slot['id']}/marcar", headers=h_paciente
    ).status_code == 200

    paciente_view = agenda.get(
        f"/api/agenda/medicos/{medico['id']}/slots",
        headers=h_paciente,
        params={"inicio": dia.isoformat(), "fim": dia.isoformat()},
    ).json()[0]
    medico_view = agenda.get(
        f"/api/agenda/medicos/{medico['id']}/slots",
        headers=h_medico,
        params={"inicio": dia.isoformat(), "fim": dia.isoformat()},
    ).json()[0]
    assert paciente_view["paciente_nome"] is None
    assert medico_view["paciente_nome"] == paciente["nome"]

    consultas = agenda.get("/api/agenda/minhas-consultas", headers=h_paciente)
    assert consultas.status_code == 200
    assert consultas.json()[0]["medico_nome"] == medico["nome"]

    assert agenda.post(
        f"/api/agenda/slots/{slot['id']}/cancelar", headers=h_paciente
    ).status_code == 204
    assert agenda.get("/api/agenda/health").json()["service"] == "agenda"
