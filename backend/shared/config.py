import os

SECRET_KEY = os.getenv("SECRET_KEY") or "dev-insecure-key-troque-em-producao-0123456789"
SECRET_KEY_PADRAO = "dev-insecure-key-troque-em-producao-0123456789"
TOKEN_EXPIRE_HORAS = int(os.getenv("TOKEN_EXPIRE_HORAS", "8"))
TZ_CLINICA = os.getenv("TZ_CLINICA", "America/Sao_Paulo")
DATABASE_URL = os.getenv("DATABASE_URL")
if not DATABASE_URL:
    raise RuntimeError("DATABASE_URL é obrigatória. Configure a conexão PostgreSQL deste serviço.")
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = "postgresql://" + DATABASE_URL[len("postgres://"):]
SEED = os.getenv("SEED", "0") == "1"
INTERNAL_SERVICE_TOKEN = os.getenv("INTERNAL_SERVICE_TOKEN", "")
CORS_ORIGINS = [
    origin.strip()
    for origin in os.getenv("CORS_ORIGINS", "http://localhost:5173").split(",")
    if origin.strip()
]
DOCTORS_URL = os.getenv("DOCTORS_URL", "http://localhost:8002").rstrip("/")
CALENDAR_URL = os.getenv("CALENDAR_URL", "http://localhost:8003").rstrip("/")
