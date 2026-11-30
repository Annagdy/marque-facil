import logging
import time
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from services.pacientes.models import Base, Paciente
from shared.config import (
    CORS_ORIGINS,
    INTERNAL_SERVICE_TOKEN,
    SECRET_KEY,
    SECRET_KEY_PADRAO,
    SEED,
)
from shared.database import SessionLocal, engine, get_db
from shared.schemas import CadastroIn, LoginIn, TokenOut, UsuarioOut
from shared.security import (
    Principal,
    criar_token,
    exige_papel,
    gerar_hash,
    usuario_atual,
    validar_servico_interno,
    verificar_senha,
)

log = logging.getLogger("marquefacil.pacientes")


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
    if db.query(Paciente).first():
        return
    senha_hash = gerar_hash("senha123")
    db.add_all(
        [
            Paciente(nome="Ana Paciente", email="ana@marquefacil.test", senha_hash=senha_hash),
            Paciente(nome="Bruno Paciente", email="bruno@marquefacil.test", senha_hash=senha_hash),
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
    title="Serviço de Pacientes",
    lifespan=lifespan,
    docs_url="/api/pacientes/docs",
    openapi_url="/api/pacientes/openapi.json",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["Authorization", "Content-Type"],
)


def resposta(paciente: Paciente) -> TokenOut:
    usuario = UsuarioOut(
        id=paciente.id, nome=paciente.nome, email=paciente.email, papel="paciente"
    )
    return TokenOut(
        access_token=criar_token(paciente.id, "paciente", paciente.nome),
        usuario=usuario,
    )


@app.get("/api/pacientes/health")
def health():
    with engine.connect() as conn:
        conn.exec_driver_sql("SELECT 1")
    return {"status": "ok", "service": "pacientes"}


@app.post("/api/pacientes/auth/cadastro", response_model=TokenOut, status_code=201)
def cadastro(dados: CadastroIn, db: Session = Depends(get_db)):
    if dados.papel != "paciente":
        raise HTTPException(status_code=422, detail="Este serviço cadastra apenas pacientes.")
    email = dados.email.strip().lower()
    if db.query(Paciente).filter(Paciente.email == email).first():
        raise HTTPException(status_code=409, detail="Já existe uma conta com este e-mail.")
    paciente = Paciente(nome=dados.nome.strip(), email=email, senha_hash=gerar_hash(dados.senha))
    db.add(paciente)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Já existe uma conta com este e-mail.")
    db.refresh(paciente)
    return resposta(paciente)


@app.post("/api/pacientes/auth/login", response_model=TokenOut)
def login(dados: LoginIn, db: Session = Depends(get_db)):
    paciente = db.query(Paciente).filter(Paciente.email == dados.email.strip().lower()).first()
    if paciente is None or not verificar_senha(dados.senha, paciente.senha_hash):
        raise HTTPException(status_code=401, detail="E-mail ou senha inválidos.")
    return resposta(paciente)


@app.get("/api/pacientes/auth/eu", response_model=UsuarioOut)
def eu(usuario: Principal = Depends(exige_papel("paciente")), db: Session = Depends(get_db)):
    paciente = db.get(Paciente, usuario.id)
    if paciente is None:
        raise HTTPException(status_code=401, detail="Sessão inválida ou expirada. Entre novamente.")
    return UsuarioOut(id=paciente.id, nome=paciente.nome, email=paciente.email, papel="paciente")


@app.get("/internal/pacientes/{paciente_id}", dependencies=[Depends(validar_servico_interno)])
def buscar_interno(paciente_id: int, db: Session = Depends(get_db)):
    paciente = db.get(Paciente, paciente_id)
    if paciente is None:
        raise HTTPException(status_code=404, detail="Paciente não encontrado.")
    return {"id": paciente.id, "nome": paciente.nome, "email": paciente.email}


