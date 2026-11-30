from datetime import date, datetime, time, timedelta
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator


class CadastroIn(BaseModel):
    nome: str = Field(min_length=2, max_length=100)
    email: EmailStr
    senha: str = Field(min_length=6, max_length=72)
    papel: Literal["medico", "paciente"]
    especialidade: str | None = Field(default=None, max_length=80)

    @model_validator(mode="after")
    def validar_perfil(self):
        if self.papel == "medico":
            self.especialidade = (self.especialidade or "").strip()
            if not self.especialidade:
                raise ValueError("Informe a especialidade do médico.")
        elif self.especialidade:
            self.especialidade = None
        return self


class LoginIn(BaseModel):
    email: EmailStr
    senha: str


class UsuarioOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    nome: str
    email: str
    papel: str
    especialidade: str | None = None


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    usuario: UsuarioOut


class MedicoOut(BaseModel):
    id: int
    nome: str
    especialidade: str
    horarios_livres: int = 0


class SlotOut(BaseModel):
    id: int
    inicio: datetime
    fim: datetime
    livre: bool
    minha: bool = False
    paciente_nome: str | None = None


class ConsultaOut(BaseModel):
    id: int
    inicio: datetime
    fim: datetime
    medico_nome: str
    especialidade: str | None = None
    paciente_nome: str
    passada: bool


class Faixa(BaseModel):
    inicio: time
    fim: time

    @model_validator(mode="after")
    def fim_depois_inicio(self):
        if self.fim <= self.inicio:
            raise ValueError("Em cada faixa, o fim deve ser depois do início.")
        return self


class GerarSlotsIn(BaseModel):
    data_inicio: date
    data_fim: date
    dias_semana: list[int] = Field(min_length=1)
    faixas: list[Faixa] = Field(min_length=1, max_length=6)
    duracao_min: int = Field(ge=5, le=240)

    @field_validator("dias_semana")
    @classmethod
    def dias_validos(cls, dias: list[int]) -> list[int]:
        if any(dia < 0 or dia > 6 for dia in dias):
            raise ValueError("Dia da semana inválido.")
        return sorted(set(dias))

    @model_validator(mode="after")
    def validar_periodo(self):
        if self.data_fim < self.data_inicio:
            raise ValueError("A data final deve ser igual ou depois da inicial.")
        if self.data_fim - self.data_inicio > timedelta(days=366):
            raise ValueError("O período máximo é de 1 ano.")
        return self


class GerarSlotsOut(BaseModel):
    criados: int
    ignorados: int
