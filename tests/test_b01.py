from unittest.mock import AsyncMock
from types import SimpleNamespace

from roborock import B01Props
from roborock_mcp import server


async def test_b01_status_reads_device_properties(fake_connection):
    _, device = fake_connection
    device.v1_properties = None
    device.b01_q7_properties = SimpleNamespace(query_values=AsyncMock(return_value=B01Props(quantity=71)))
    result = await server.roborock_get_status()
    assert result['battery_percent'] == 71
    assert result['model'] == device.product.model


async def test_b01_pause_and_room_selection(fake_connection):
    _, device = fake_connection
    device.v1_properties = None
    q7 = SimpleNamespace(start_clean=AsyncMock(), stop_clean=AsyncMock(),
                         pause_clean=AsyncMock(), return_to_dock=AsyncMock())
    device.b01_q7_properties = q7
    assert (await server.roborock_clean('pause'))['sent'] is True
    q7.pause_clean.assert_awaited_once()
    q7.map = SimpleNamespace(refresh=AsyncMock(), map_list=[SimpleNamespace(cur=True)])
    q7.map_content = SimpleNamespace(refresh=AsyncMock(), map_data=SimpleNamespace(
        additional_parameters={"room_names": {14: "Kitchen", 18: "Kitchen annex"}}))
    q7.clean_segments = AsyncMock()
    for names in (["Kit"], ["Kitchen", "Missing"], [" "]):
        assert "error" in await server.roborock_clean("rooms", names)
    q7.clean_segments.assert_not_awaited()
    await server.roborock_clean("rooms", ["kitchen", "Kitchen"])
    q7.clean_segments.assert_awaited_once_with([14])
    q7.start_clean.assert_not_awaited()


async def test_b01_history_newest_first(fake_connection):
    _, device = fake_connection
    device.v1_properties = None
    device.b01_q7_properties = SimpleNamespace(send=AsyncMock(return_value={
        "record_list": [{"detail": '{"record_clean_area": 100}'},
                        {"detail": '{"record_clean_area": 225}'}]}))
    history = await server.roborock_get_history(limit=1)
    assert [r["area_m2"] for r in history["recent"]] == [2.25]
    assert (await server.roborock_get_history(limit=0))["recent"] == []
