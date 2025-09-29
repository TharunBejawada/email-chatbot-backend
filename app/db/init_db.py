from app.db import Base, engine
from app.db import models  # 👈 ensures models are registered

def init_db():
    print("📦 Creating tables if not exist...")
    Base.metadata.create_all(bind=engine)
    print("✅ Tables created successfully.")

if __name__ == "__main__":
    init_db()
