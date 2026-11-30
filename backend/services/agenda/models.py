from sqlalchemy import Column, DateTime, Integer, String, UniqueConstraint
from sqlalchemy.orm import declarative_base

Base = declarative_base()


class Slot(Base):
    __tablename__ = "slots"
    __table_args__ = (UniqueConstraint("medico_id", "inicio", name="uq_slots_medico_inicio"),)

    id = Column(Integer, primary_key=True)
    medico_id = Column(Integer, nullable=False, index=True)
    medico_nome = Column(String(100), nullable=False)
    especialidade = Column(String(80), nullable=False)
    inicio = Column(DateTime, nullable=False, index=True)
    fim = Column(DateTime, nullable=False)
    paciente_id = Column(Integer, nullable=True, index=True)
    paciente_nome = Column(String(100), nullable=True)
