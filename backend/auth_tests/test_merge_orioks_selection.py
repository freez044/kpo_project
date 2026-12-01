"""Выбор транспорта ОРИОКС после объединения, без внешних запросов."""
from types import SimpleNamespace
from app.accounts import AccountService
from app.orioks import OrioksService
from app.orioks_direct import OrioksClient
from app.orioks_gateway import RemoteOrioksClient
from test_01_authentication import settings


def test_sqlite_keeps_direct_orioks_without_service_configuration(settings):
    assert isinstance(OrioksService(AccountService(settings)).client,OrioksClient)


def test_postgres_keeps_the_service_gateway_boundary(settings):
    accounts=SimpleNamespace(settings=settings,engine=object())
    assert isinstance(OrioksService(accounts).client,RemoteOrioksClient)


def test_explicit_gateway_is_supported_in_sqlite(settings):
    settings=settings.model_copy(update={'orioks_service_url':'http://127.0.0.1:8002'})
    assert isinstance(OrioksService(AccountService(settings)).client,RemoteOrioksClient)
