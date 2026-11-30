from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hmac

import bcrypt
import jwt
from fastapi import Depends, Header, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from shared.config import INTERNAL_SERVICE_TOKEN, SECRET_KEY, TOKEN_EXPIRE_HORAS

ALGORITHM = "HS256"
_bearer = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class Principal:
    id: int
    papel: str
    nome: str
    especialidade: str | None = None


def gerar_hash(senha: str) -> str:
    return bcrypt.hashpw(senha.encode()[:72], bcrypt.gensalt()).decode()


def verificar_senha(senha: str, senha_hash: str) -> bool:
    try:
        return bcrypt.checkpw(senha.encode()[:72], senha_hash.encode())
    except ValueError:
        return False


def criar_token(usuario_id: int, papel: str, nome: str, especialidade: str | None = None) -> str:
    expira = datetime.now(timezone.utc) + timedelta(hours=TOKEN_EXPIRE_HORAS)
    payload = {"sub": str(usuario_id), "papel": papel, "nome": nome, "exp": expira}
    if especialidade:
        payload["especialidade"] = especialidade
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)


def usuario_atual(
    cred: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> Principal:
    erro = HTTPException(status_code=401, detail="Sessão inválida ou expirada. Entre novamente.")
    if cred is None:
        raise erro
    try:
        payload = jwt.decode(cred.credentials, SECRET_KEY, algorithms=[ALGORITHM])
        return Principal(
            id=int(payload["sub"]),
            papel=payload["papel"],
            nome=payload["nome"],
            especialidade=payload.get("especialidade"),
        )
    except (jwt.PyJWTError, KeyError, TypeError, ValueError):
        raise erro


def exige_papel(papel: str):
    def _verifica(usuario: Principal = Depends(usuario_atual)) -> Principal:
        if usuario.papel != papel:
            raise HTTPException(status_code=403, detail=f"Ação permitida apenas para {papel}.")
        return usuario

    return _verifica


def validar_servico_interno(
    token: str | None = Header(default=None, alias="X-Internal-Token"),
) -> None:
    if not INTERNAL_SERVICE_TOKEN:
        raise HTTPException(status_code=503, detail="INTERNAL_SERVICE_TOKEN não configurado.")
    if token is None or not hmac.compare_digest(token, INTERNAL_SERVICE_TOKEN):
        raise HTTPException(status_code=403, detail="Chamada interna não autorizada.")
