from sqlalchemy import URL, Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker


def make_engine(url: URL | str) -> Engine:
    return create_engine(url, pool_pre_ping=True)


def make_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(engine, expire_on_commit=False)
