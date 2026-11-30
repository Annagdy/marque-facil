import logging
import time
from contextlib import asynccontextmanager

import httpx
from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from services.medicos.models import Base, Medico
from shared.config import (
    CALENDAR_URL,
    CORS_ORIGINS,
    INTERNAL_SERVICE_TOKEN,
    SECRET_KEY,
    SECRET_KEY_PADRAO,
    SEED,
)
from shared.database import SessionLocal, engine, get_db
from shared.schemas import CadastroIn, LoginIn, MedicoOut, TokenOut, UsuarioOut
from shared.security import (
    Principal,
    criar_token,
    exige_papel,
    gerar_hash,
    usuario_atual,
    validar_servico_interno,
    verificar_senha,
)

log = logging.getLogger("marquefacil.medicos")
DEMO_MEDICOS = [
    ("Dr. João Silva", "joao@marquefacil.test", "Cardiologia"),
    ("Dra. Maria Souza", "maria@marquefacil.test", "Ortopedia"),
    ("Dr. Pedro Lima", "pedro@marquefacil.test", "Pediatria"),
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
    if db.query(Medico).first():
        return
    senha_hash = gerar_hash("senha123")
    db.add_all(
        [
            Medico(nome=nome, email=email, senha_hash=senha_hash, especialidade=especialidade)
            for nome, email, especialidade in DEMO_MEDICOS
        ]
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
    title="Serviço de Médicos",
    lifespan=lifespan,
    docs_url="/api/medicos/docs",
    openapi_url="/api/medicos/openapi.json",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["Authorization", "Content-Type"],
)


def resposta(medico: Medico) -> TokenOut:
    usuario = UsuarioOut(
        id=medico.id,
        nome=medico.nome,
        email=medico.email,
        papel="medico",
        especialidade=medico.especialidade,
    )
    return TokenOut(
        access_token=criar_token(medico.id, "medico", medico.nome, medico.especialidade),
        usuario=usuario,
    )


def horarios_livres(medico_id: int) -> int:
    try:
        response = httpx.get(
            f"{CALENDAR_URL}/internal/medicos/{medico_id}/horarios-livres",
            headers={"X-Internal-Token": INTERNAL_SERVICE_TOKEN},
            timeout=3.0,
        )
        response.raise_for_status()
    except httpx.HTTPError as exc:
        log.exception("Serviço de agenda indisponível ao consultar horários livres.")
        raise HTTPException(status_code=503, detail="Serviço de agenda indisponível.") from exc
    return int(response.json()["total"])


@app.get("/api/medicos/health")
def health():
    with engine.connect() as conn:
        conn.exec_driver_sql("SELECT 1")
    return {"status": "ok", "service": "medicos"}


@app.post("/api/medicos/auth/cadastro", response_model=TokenOut, status_code=201)
def cadastro(dados: CadastroIn, db: Session = Depends(get_db)):
    if dados.papel != "medico" or not dados.especialidade:
        raise HTTPException(status_code=422, detail="Este serviço cadastra médicos com especialidade.")
    email = dados.email.strip().lower()
    if db.query(Medico).filter(Medico.email == email).first():
        raise HTTPException(status_code=409, detail="Já existe uma conta com este e-mail.")
    medico = Medico(
        nome=dados.nome.strip(),
        email=email,
        senha_hash=gerar_hash(dados.senha),
        especialidade=dados.especialidade,
    )
    db.add(medico)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Já existe uma conta com este e-mail.")
    db.refresh(medico)
    return resposta(medico)


@app.post("/api/medicos/auth/login", response_model=TokenOut)
def login(dados: LoginIn, db: Session = Depends(get_db)):
    medico = db.query(Medico).filter(Medico.email == dados.email.strip().lower()).first()
    if medico is None or not verificar_senha(dados.senha, medico.senha_hash):
        raise HTTPException(status_code=401, detail="E-mail ou senha inválidos.")
    return resposta(medico)


@app.get("/api/medicos/auth/eu", response_model=UsuarioOut)
def eu(usuario: Principal = Depends(exige_papel("medico")), db: Session = Depends(get_db)):
    medico = db.get(Medico, usuario.id)
    if medico is None:
        raise HTTPException(status_code=401, detail="Sessão inválida ou expirada. Entre novamente.")
    return UsuarioOut(
        id=medico.id, nome=medico.nome, email=medico.email, papel="medico",
        especialidade=medico.especialidade,
    )


@app.get("/api/medicos/especialidades", response_model=list[str])
def listar_especialidades(_: Principal = Depends(usuario_atual), db: Session = Depends(get_db)):
    return [
        especialidade
        for (especialidade,) in db.query(Medico.especialidade).distinct().order_by(Medico.especialidade).all()
    ]


@app.get("/api/medicos", response_model=list[MedicoOut])
def listar_medicos(
    especialidade: str | None = None,
    q: str | None = None,
    _: Principal = Depends(usuario_atual),
    db: Session = Depends(get_db),
):
    query = db.query(Medico)
    if especialidade:
        query = query.filter(Medico.especialidade == especialidade)
    if q:
        query = query.filter(Medico.nome.ilike(f"%{q.strip()}%"))
    return [
        MedicoOut(
            id=medico.id,
            nome=medico.nome,
            especialidade=medico.especialidade,
            horarios_livres=horarios_livres(medico.id),
        )
        for medico in query.order_by(Medico.nome).all()
    ]


@app.get("/api/medicos/{medico_id}", response_model=MedicoOut)
def buscar_medico(
    medico_id: int,
    _: Principal = Depends(usuario_atual),
    db: Session = Depends(get_db),
):
    medico = db.get(Medico, medico_id)
    if medico is None:
        raise HTTPException(status_code=404, detail="Médico não encontrado.")
    return MedicoOut(
        id=medico.id,
        nome=medico.nome,
        especialidade=medico.especialidade,
        horarios_livres=horarios_livres(medico.id),
    )


@app.get("/internal/medicos/{medico_id}", dependencies=[Depends(validar_servico_interno)])
def buscar_interno(medico_id: int, db: Session = Depends(get_db)):
    medico = db.get(Medico, medico_id)
    if medico is None:
        raise HTTPException(status_code=404, detail="Médico não encontrado.")
    return {"id": medico.id, "nome": medico.nome, "especialidade": medico.especialidade}


