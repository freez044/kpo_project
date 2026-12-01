"""Сервисные тесты не должны обращаться к реальным ОРИОКС или ИИ."""
import socket
import pytest

@pytest.fixture(autouse=True)
def local_connections_only(monkeypatch):
    original=socket.socket.connect
    def connect(sock,address):
        if isinstance(address,tuple) and address[0] not in ('127.0.0.1','::1','localhost'):
            raise AssertionError('Внешняя сеть запрещена в сервисных тестах')
        return original(sock,address)
    monkeypatch.setattr(socket.socket,'connect',connect)
