"""No network: real temporary session locks, fake provider transport."""
import asyncio
from unittest.mock import AsyncMock, Mock
import pytest
from calmlib.telegram import telethon_client as tc


@pytest.mark.parametrize('authorized', [False, True])
def test_existing_session_never_logs_in(tmp_path, monkeypatch, authorized):
    async def run():
        session = tmp_path / 'test.session'
        session.write_bytes(b'owner bytes')
        client = Mock()
        client._release_session_lock_on_disconnect = False
        client.connect = AsyncMock()
        client.is_user_authorized = AsyncMock(return_value=authorized)
        client.disconnect = AsyncMock()
        client.send_code_request = AsyncMock()
        client.sign_in = AsyncMock()
        factory = Mock(return_value=client)
        monkeypatch.setattr(tc, '_SessionTelegramClient', factory)
        monkeypatch.setattr(tc, 'ask_user', AsyncMock())
        kwargs = dict(api_id=1, api_hash='fixture', phone='fixture', session_name='test',
                      session_dir=tmp_path, allow_auth=False, lock_timeout_sec=.02)
        if authorized:
            assert await tc.authenticate_telethon_client(**kwargs) is client
            factory.call_args.kwargs['session_lock'].release()
        else:
            with pytest.raises(tc.AuthenticationRequiredError):
                await tc.authenticate_telethon_client(**kwargs)
            client.disconnect.assert_awaited_once()
        client.send_code_request.assert_not_called()
        client.sign_in.assert_not_called()
        tc.ask_user.assert_not_called()
        assert session.read_bytes() == b'owner bytes'
        probe = tc._SessionFileLock(tmp_path / 'test.session.lock', 0, .01)
        await probe.acquire()
        probe.release()
    asyncio.run(run())


def test_missing_session_fails_before_client(tmp_path, monkeypatch):
    factory = Mock(side_effect=AssertionError('must not construct SQLite/client'))
    monkeypatch.setattr(tc, '_SessionTelegramClient', factory)
    with pytest.raises(tc.AuthenticationRequiredError):
        asyncio.run(tc.authenticate_telethon_client(1, 'fixture', 'fixture', 'test',
                    session_dir=tmp_path, allow_auth=False, lock_timeout_sec=0))
    factory.assert_not_called()
    assert not (tmp_path / 'test.session').exists()


def test_timeout_preserves_owner_and_session(tmp_path, monkeypatch):
    async def run():
        path = tmp_path / 'test.session.lock'
        path.write_text('owner breadcrumb')
        session = tmp_path / 'test.session'
        session.write_bytes(b'owner database')
        owner = tc._SessionFileLock(path, 1, .01)
        await owner.acquire()
        factory = Mock(side_effect=AssertionError('must not touch SQLite'))
        monkeypatch.setattr(tc, '_SessionTelegramClient', factory)
        try:
            with pytest.raises(TimeoutError):
                await asyncio.wait_for(tc.authenticate_telethon_client(1, 'fixture', 'fixture', 'test',
                    session_dir=tmp_path, allow_auth=False, lock_timeout_sec=.02), .2)
            factory.assert_not_called()
            assert session.read_bytes() == b'owner database'
            assert path.read_text() == 'owner breadcrumb'
            assert owner._fh is not None
            contender = tc._SessionFileLock(path, 0, .01)
            with pytest.raises(TimeoutError):
                await contender.acquire()
        finally:
            owner.release()
        await contender.acquire()
        contender.release()
    asyncio.run(run())


def test_context_policy_propagation_and_revoked_cached_session(monkeypatch):
    async def run():
        monkeypatch.setattr(tc, '_lease_managers', {})
        client = Mock()
        client.is_connected.return_value = True
        client.is_user_authorized = AsyncMock(side_effect=[True, False])
        client.disconnect = AsyncMock()
        factory = AsyncMock(return_value=client)
        monkeypatch.setattr(tc, 'get_telethon_client_primary', factory)
        monkeypatch.setattr(tc, 'get_telethon_client', AsyncMock(side_effect=AssertionError('interactive cache')))
        ordinary = tc.get_telethon_client_context()
        safe = tc.get_telethon_client_context(allow_auth=False, lock_timeout_sec=.1, idle_timeout=0)
        assert ordinary._manager is not safe._manager
        async with safe as got:
            assert got is client
        factory.assert_awaited_once_with(allow_auth=False, lock_timeout_sec=.1)
        with pytest.raises(tc.AuthenticationRequiredError):
            async with safe:
                pytest.fail('unauthorized client escaped')
        assert safe._manager._active_leases == 0
        assert client.disconnect.await_count == 2
    asyncio.run(run())


@pytest.mark.parametrize('timeout', [-1, float('nan'), float('inf'), True])
def test_invalid_timeout_fails_before_acquisition(timeout):
    with pytest.raises(ValueError):
        tc.get_telethon_client_context(allow_auth=False, lock_timeout_sec=timeout)


def test_default_interactive_login_is_preserved(tmp_path, monkeypatch):
    async def run():
        client = Mock()
        client._release_session_lock_on_disconnect = False
        client.connect = AsyncMock()
        client.is_user_authorized = AsyncMock(side_effect=[False, True])
        client.send_code_request = AsyncMock(return_value=Mock(phone_code_hash='fixture', next_type=None))
        client.sign_in = AsyncMock()
        factory = Mock(return_value=client)
        monkeypatch.setattr(tc, '_SessionTelegramClient', factory)
        monkeypatch.setattr(tc, 'ask_user', AsyncMock(return_value='12345'))
        monkeypatch.setattr(tc, 'notify_user', AsyncMock())
        try:
            assert await tc.authenticate_telethon_client(1, 'fixture', 'fixture', 'test', session_dir=tmp_path) is client
            client.send_code_request.assert_awaited_once_with('fixture')
            client.sign_in.assert_awaited_once_with('fixture', '12345', phone_code_hash='fixture')
        finally:
            factory.call_args.kwargs['session_lock'].release()
    asyncio.run(run())


def test_selected_idle_change_keeps_existing_owner(monkeypatch):
    monkeypatch.setattr(tc, '_lease_managers', {})
    first = tc.get_telethon_client_context(allow_auth=False, lock_timeout_sec=1)
    second = tc.get_telethon_client_context(allow_auth=False, lock_timeout_sec=1, idle_timeout=0)
    assert first._manager is second._manager
    first._manager._active_leases = 1
    with pytest.raises(ValueError, match='leases are active'):
        tc.get_telethon_client_context(allow_auth=False, lock_timeout_sec=1, idle_timeout=4)
    assert first._manager.idle_timeout == 0
