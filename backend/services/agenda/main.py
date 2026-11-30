import logging
import time
from contextlib import asynccontextmanager
from datetime import date, datetime, time as hora, timedelta

import httpx
from fastapi import Depends, FastAPI, HTTPException, Response
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import and_, func, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from services.agenda.models import Base, Slot
from shared.config import CORS_ORIGINS, DOCTORS_URL, INTERNAL_SERVICE_TOKEN, SECRET_KEY, SECRET_KEY_PADRAO, SEED
from shared.database import SessionLocal, engine, get_db
from shared.schemas import ConsultaOut, GerarSlotsIn, GerarSlotsOut, SlotOut
from shared.security import Principal, exige_papel, usuario_atual, validar_servico_interno
from shared.tempo import agora
from slots_logic import filtrar_sobrepostos, gerar_slots

log = logging.getLogger("marquefacil.agenda")
MAX_DIAS_CONSULTA = 400
MEDICOS_DEMO = [
    (1, "Dr. João Silva", "Cardiologia"),
    (2, "Dra. Maria Souza", "Ortopedia"),
    (3, "Dr. Pedro Lima", "Pediatria"),
]


def criar_tabelas(tentativas: int = 30, espera: float = 2.0) -> None:
    for tentativa in range(1, tentativas + 1):
        try:
            Base.metadata.create_all(bind=engine)
            return
        except OperationalError:
            if tentativa == tentativas:
                raise
            time.sleep(espera)


def popular_banco(db: Session) -> None:
    if db.query(Slot).first():
        return
    hoje = agora().date()
    horarios = gerar_slots(
        hoje,
        hoje + timedelta(days=60),
        [0, 1, 2, 3, 4],
        [(hora(8), hora(12)), (hora(14), hora(17))],
        60,
    )
    limite = agora()
    for medico_id, nome, especialidade in MEDICOS_DEMO:
        db.add_all(
            Slot(
                medico_id=medico_id,
                medico_nome=nome,
                especialidade=especialidade,
                inicio=inicio,
                fim=fim,
            )
            for inicio, fim in horarios
            if inicio > limite
        )
    db.commit()


@asynccontextmanager
async def lifespan(_: FastAPI):
    if SECRET_KEY == SECRET_KEY_PADRAO:
        log.warning("SECRET_KEY não definida: usando chave de desenvolvimento (inseguro).")
    if not INTERNAL_SERVICE_TOKEN:
        log.warning("INTERNAL_SERVICE_TOKEN não configurado: chamadas entre serviços falharão.")
    criar_tabelas()
    if SEED:
        with SessionLocal() as db:
            popular_banco(db)
    yield


app = FastAPI(
    title="Serviço de Agenda e Calendário",
    lifespan=lifespan,
    docs_url="/api/agenda/docs",
    openapi_url="/api/agenda/openapi.json",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["Authorization", "Content-Type"],
)


def limites(inicio: date, fim: date) -> tuple[datetime, datetime]:
    return datetime.combine(inicio, hora.min), datetime.combine(fim + timedelta(days=1), hora.min)


def validar_medico(medico_id: int) -> dict:
    try:
        response = httpx.get(
            f"{DOCTORS_URL}/internal/medicos/{medico_id}",
            headers={"X-Internal-Token": INTERNAL_SERVICE_TOKEN},
            timeout=3.0,
        )
    except httpx.HTTPError as exc:
        log.exception("Serviço de médicos indisponível ao validar médico.")
        raise HTTPException(status_code=503, detail="Serviço de médicos indisponível.") from exc
    if response.status_code == 404:
        raise HTTPException(status_code=404, detail="Médico não encontrado.")
    try:
        response.raise_for_status()
    except httpx.HTTPError as exc:
        log.exception("Falha ao consultar o serviço de médicos.")
        raise HTTPException(status_code=503, detail="Serviço de médicos indisponível.") from exc
    return response.json()


def slot_out(slot: Slot, usuario: Principal) -> SlotOut:
    dono = usuario.papel == "medico" and usuario.id == slot.medico_id
    return SlotOut(
        id=slot.id,
        inicio=slot.inicio,
        fim=slot.fim,
        livre=slot.paciente_id is None,
        minha=slot.paciente_id == usuario.id and usuario.papel == "paciente",
        paciente_nome=slot.paciente_nome if dono else None,
    )


@app.get("/api/agenda/health")
def health():
    with engine.connect() as conn:
        conn.exec_driver_sql("SELECT 1")
    return {"status": "ok", "service": "agenda"}


@app.get("/api/agenda/medicos/{medico_id}/slots", response_model=list[SlotOut])
def listar_slots(
    medico_id: int,
    inicio: date,
    fim: date,
    db: Session = Depends(get_db),
    usuario: Principal = Depends(usuario_atual),
):
    if fim < inicio or (fim - inicio).days > MAX_DIAS_CONSULTA:
        raise HTTPException(status_code=400, detail="Período inválido.")
    validar_medico(medico_id)
    de, ate = limites(inicio, fim)
    slots = (
        db.query(Slot)
        .filter(Slot.medico_id == medico_id, Slot.inicio >= de, Slot.inicio < ate)
        .order_by(Slot.inicio)
        .all()
    )
    return [slot_out(slot, usuario) for slot in slots]


@app.post("/api/agenda/slots/gerar", response_model=GerarSlotsOut)
def gerar(
    dados: GerarSlotsIn,
    db: Session = Depends(get_db),
    medico: Principal = Depends(exige_papel("medico")),
):
    if not medico.especialidade:
        raise HTTPException(status_code=401, detail="Sessão inválida ou expirada. Entre novamente.")
    try:
        novos = gerar_slots(
            dados.data_inicio,
            dados.data_fim,
            dados.dias_semana,
            [(faixa.inicio, faixa.fim) for faixa in dados.faixas],
            dados.duracao_min,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    agora_ = agora()
    futuros = [slot for slot in novos if slot[0] > agora_]
    no_passado = len(novos) - len(futuros)
    de, ate = limites(dados.data_inicio, dados.data_fim)
    existentes = (
        db.query(Slot.inicio, Slot.fim)
        .filter(Slot.medico_id == medico.id, Slot.inicio >= de, Slot.inicio < ate)
        .all()
    )
    aceitos, sobrepostos = filtrar_sobrepostos(futuros, [(inicio, fim) for inicio, fim in existentes])
    db.add_all(
        Slot(
            medico_id=medico.id,
            medico_nome=medico.nome,
            especialidade=medico.especialidade,
            inicio=inicio,
            fim=fim,
        )
        for inicio, fim in aceitos
    )
    db.commit()
    return GerarSlotsOut(criados=len(aceitos), ignorados=no_passado + sobrepostos)


@app.delete("/api/agenda/slots/{slot_id}", status_code=204)
def remover(
    slot_id: int,
    db: Session = Depends(get_db),
    medico: Principal = Depends(exige_papel("medico")),
):
    apagados = (
        db.query(Slot)
        .filter(Slot.id == slot_id, Slot.medico_id == medico.id, Slot.paciente_id.is_(None))
        .delete(synchronize_session=False)
    )
    db.commit()
    if apagados == 0:
        slot = db.get(Slot, slot_id)
        if slot is None or slot.medico_id != medico.id:
            raise HTTPException(status_code=404, detail="Horário não encontrado.")
        raise HTTPException(
            status_code=409,
            detail="Há um paciente neste horário. Cancele a consulta antes de remover.",
        )
    return Response(status_code=204)


@app.post("/api/agenda/slots/{slot_id}/marcar", response_model=SlotOut)
def marcar(
    slot_id: int,
    db: Session = Depends(get_db),
    paciente: Principal = Depends(exige_papel("paciente")),
):
    resultado = db.execute(
        update(Slot)
        .where(Slot.id == slot_id, Slot.paciente_id.is_(None), Slot.inicio > agora())
        .values(paciente_id=paciente.id, paciente_nome=paciente.nome)
    )
    db.commit()
    if resultado.rowcount == 0:
        slot = db.get(Slot, slot_id)
        if slot is None:
            raise HTTPException(status_code=404, detail="Horário não encontrado.")
        if slot.paciente_id is not None:
            raise HTTPException(status_code=409, detail="Este horário acabou de ser ocupado.")
        raise HTTPException(status_code=400, detail="Este horário já passou.")
    slot = db.get(Slot, slot_id)
    return slot_out(slot, paciente)


@app.post("/api/agenda/slots/{slot_id}/cancelar", status_code=204)
def cancelar(
    slot_id: int,
    db: Session = Depends(get_db),
    usuario: Principal = Depends(usuario_atual),
):
    if usuario.papel == "paciente":
        dono = Slot.paciente_id == usuario.id
    elif usuario.papel == "medico":
        dono = and_(Slot.medico_id == usuario.id, Slot.paciente_id.isnot(None))
    else:
        raise HTTPException(status_code=403, detail="Ação não permitida.")
    resultado = db.execute(
        update(Slot)
        .where(Slot.id == slot_id, dono, Slot.inicio > agora())
        .values(paciente_id=None, paciente_nome=None)
    )
    db.commit()
    if resultado.rowcount == 0:
        raise HTTPException(status_code=404, detail="Consulta não encontrada ou já realizada.")
    return Response(status_code=204)


@app.get("/api/agenda/minhas-consultas", response_model=list[ConsultaOut])
def minhas_consultas(
    db: Session = Depends(get_db),
    usuario: Principal = Depends(usuario_atual),
):
    query = db.query(Slot).filter(Slot.paciente_id.isnot(None))
    if usuario.papel == "paciente":
        query = query.filter(Slot.paciente_id == usuario.id)
    elif usuario.papel == "medico":
        query = query.filter(Slot.medico_id == usuario.id)
    else:
        raise HTTPException(status_code=403, detail="Ação não permitida.")
    agora_ = agora()
    return [
        ConsultaOut(
            id=slot.id,
            inicio=slot.inicio,
            fim=slot.fim,
            medico_nome=slot.medico_nome,
            especialidade=slot.especialidade,
            paciente_nome=slot.paciente_nome or "",
            passada=slot.inicio <= agora_,
        )
        for slot in query.order_by(Slot.inicio).limit(500).all()
    ]


@app.get(
    "/internal/medicos/{medico_id}/horarios-livres",
    dependencies=[Depends(validar_servico_interno)],
)
def horarios_livres(medico_id: int, db: Session = Depends(get_db)):
    total = (
        db.query(func.count(Slot.id))
        .filter(
            Slot.medico_id == medico_id,
            Slot.paciente_id.is_(None),
            Slot.inicio >= agora(),
        )
        .scalar()
    )
    return {"total": total or 0}
