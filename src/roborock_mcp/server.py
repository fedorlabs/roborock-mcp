"""Unofficial MCP server for Roborock robot vacuums (V1 and B01 Q7), stdio transport."""

import logging
from types import SimpleNamespace

from roborock import CleanRecordList
from roborock.devices.traits.b01.q7 import Q7PropertiesApi
from roborock.roborock_typing import RoborockB01Q7Methods

from mcp.server.fastmcp import FastMCP
from roborock.roborock_typing import RoborockCommand
from roborock.roborock_message import RoborockB01Props

from .auth import AuthRequiredError
from .connection import Connection, DeviceNotFoundError, UnsupportedProtocolError
from .formatting import (
    UnknownRoomError,
    format_history,
    format_maintenance,
    format_rooms,
    format_status,
    resolve_room_names,
)

logging.basicConfig(level=logging.INFO)  # stderr by default; stdout is the MCP transport

INSTRUCTIONS = """\
This server controls a Roborock robot vacuum (V1 or B01 Q7 protocol).
- If the account has exactly one vacuum it is selected automatically; only pass
  device_name when the account has several.
- Before cleaning specific rooms, call roborock_get_rooms once to learn the
  valid room names (they come from the user's Roborock app setup).
- Error codes and states are already translated to plain text.
- Control actions move or interrupt the robot. B01 Q7 does not support resume here.
- All tools return {"error": "..."} instead of raising; surface that text to the user.
"""

mcp = FastMCP("roborock", instructions=INSTRUCTIONS)

_KNOWN_ERRORS = (AuthRequiredError, DeviceNotFoundError, UnsupportedProtocolError, UnknownRoomError)


def _error_dict(err: Exception) -> dict:
    if isinstance(err, _KNOWN_ERRORS):
        return {"error": str(err)}
    return {"error": f"{type(err).__name__}: {err}"}


@mcp.tool()
async def roborock_get_status(device_name: str | None = None) -> dict:
    """Current vacuum status: state, battery, active job, dock state, errors.

    Args:
        device_name: Only needed when the account has more than one vacuum.
    """
    try:
        conn = Connection.get()
        device = await conn.get_device(device_name)
        if device.b01_q7_properties is not None:
            props = await device.b01_q7_properties.query_values([
                RoborockB01Props.STATUS, RoborockB01Props.FAULT,
                RoborockB01Props.QUANTITY, RoborockB01Props.WIND,
                RoborockB01Props.WATER, RoborockB01Props.NET_STATUS,
                RoborockB01Props.CLEANING_TIME, RoborockB01Props.CLEANING_AREA,
            ])
            if props is None:
                return {"error": "Device returned no status."}
            return {"device": device.name, "model": device.product.model,
                    "state": props.status_name, "battery_percent": props.battery,
                    "error": props.fault_name, "fan_mode": props.wind_name,
                    "cleaning_time_raw": props.cleaning_time,
                    "cleaning_area_raw": props.cleaning_area,
                    "wifi_rssi": props.net_status.rssi if props.net_status else None,
                    "wifi_ping_raw": props.net_status.ping if props.net_status else None,
                    "wifi_loss_raw": props.net_status.loss if props.net_status else None,
                    "connection": "local" if device.is_local_connected else "cloud"}
        v1 = device.v1_properties
        await conn.refresh(device, v1.status, "status")
        return format_status(
            v1.status,
            device_name=device.name,
            model=device.product.model,
            local=device.is_local_connected,
        )
    except Exception as err:  # noqa: BLE001 — tools must never raise at the LLM
        return _error_dict(err)


async def _q7_rooms(q7: Q7PropertiesApi) -> dict:
    # Always resolve on the active map before sending room IDs.
    await q7.map.refresh()
    if not any(entry.cur for entry in q7.map.map_list) and len(q7.map.map_list) != 1:
        raise UnknownRoomError("Cannot determine active map.")
    await q7.map_content.refresh()
    current = q7.map_content.map_data
    names = current.additional_parameters.get("room_names") if current else None
    if not names:
        raise UnknownRoomError("No room IDs on the current map.")
    return {
        key: SimpleNamespace(segment_id=key, raw_name=name.strip() or f"Room {key}")
        for key, name in names.items()
    }


@mcp.tool()
async def roborock_get_rooms(device_name: str | None = None) -> dict:
    """List the vacuum's mapped rooms (segment ids and names).

    Call this before room-specific cleaning if room names are unknown.
    """
    try:
        conn = Connection.get()
        device = await conn.get_device(device_name)
        if device.b01_q7_properties is not None:
            return format_rooms(await _q7_rooms(device.b01_q7_properties))
        v1 = device.v1_properties
        await conn.refresh(device, v1.rooms, "rooms")
        return format_rooms(v1.rooms.room_map)
    except Exception as err:  # noqa: BLE001
        return _error_dict(err)


@mcp.tool()
async def roborock_get_history(limit: int = 5, device_name: str | None = None) -> dict:
    """Cleaning history: lifetime statistics plus the last `limit` cleanings."""
    try:
        conn = Connection.get()
        device = await conn.get_device(device_name)
        if device.b01_q7_properties is not None:
            payload = await device.b01_q7_properties.send(RoborockB01Q7Methods.GET_RECORD_LIST, {})
            if not isinstance(payload, dict):
                return {"error": "Invalid B01 history response."}
            summary = CleanRecordList.from_dict(payload)
            recent = []
            for item in reversed(summary.record_list):
                if len(recent) >= limit:
                    break
                try:
                    detail = item.detail_parsed
                except Exception:
                    return {"error": "Unable to decode B01 cleaning record."}
                if detail is not None:
                    recent.append({
                        "started_at": detail.start_datetime.isoformat() if detail.start_datetime else None,
                        "area_m2": detail.square_meters_area_cleaned,
                        "duration_raw": detail.record_use_time,
                        "fault_code": detail.record_faultcode,
                    })
            return {
                "lifetime": {
                    "total_cleanings": summary.total_count,
                    "total_area_m2": summary.square_meters_area_cleaned,
                    "total_hours": round(summary.total_time / 3600, 1) if summary.total_time is not None else None,
                },
                "recent": recent,
            }
        v1 = device.v1_properties
        await conn.refresh(device, v1.clean_summary, "clean_summary")
        summary = v1.clean_summary
        records = []
        for record_id in (summary.records or [])[: max(0, limit)]:
            record = await summary.get_clean_record(record_id)
            if isinstance(record, list):  # some firmwares return a one-element list
                record = record[0] if record else None
            if record is not None:
                records.append(record)
        return format_history(summary, records)
    except Exception as err:  # noqa: BLE001
        return _error_dict(err)


@mcp.tool()
async def roborock_get_maintenance(device_name: str | None = None) -> dict:
    """Consumables status (brushes, filter, sensors): remaining hours/percent and what is due next."""
    try:
        conn = Connection.get()
        device = await conn.get_device(device_name)
        if device.b01_q7_properties is not None:
            props = await device.b01_q7_properties.query_values([
                RoborockB01Props.MAIN_BRUSH, RoborockB01Props.SIDE_BRUSH,
                RoborockB01Props.HYPA, RoborockB01Props.MOP_LIFE, RoborockB01Props.MAIN_SENSOR])
            if props is None:
                return {"error": "Device returned no maintenance data."}
            return {"remaining_hours": {name: round(value / 60, 1) if value is not None else None
                    for name, value in {"main_brush": props.main_brush_time_left,
                    "side_brush": props.side_brush_time_left, "filter": props.filter_time_left,
                    "mop": props.mop_life_time_left, "sensors": props.sensor_dirty_time_left}.items()}}
        v1 = device.v1_properties
        await conn.refresh(device, v1.consumables, "consumables")
        return format_maintenance(v1.consumables)
    except Exception as err:  # noqa: BLE001
        return _error_dict(err)


_ACTIONS = {
    "start": RoborockCommand.APP_START,
    "stop": RoborockCommand.APP_STOP,
    "pause": RoborockCommand.APP_PAUSE,
    "resume": RoborockCommand.APP_START,  # V1 resumes a paused job via app_start
    "dock": RoborockCommand.APP_CHARGE,
}


@mcp.tool()
async def roborock_clean(
    action: str,
    room_names: list[str] | None = None,
    device_name: str | None = None,
) -> dict:
    """Control cleaning: start | stop | pause | resume | dock | rooms.

    Args:
        action: One of start, stop, pause, resume, dock, rooms.
        room_names: Required for action="rooms" — room names as returned by
            roborock_get_rooms (case-insensitive; unique partial names allowed).
        device_name: Only needed when the account has more than one vacuum.
    """
    try:
        conn = Connection.get()
        device = await conn.get_device(device_name)
        action_key = action.strip().casefold()
        if device.b01_q7_properties is not None:
            q7 = device.b01_q7_properties
            actions = {"start": q7.start_clean, "stop": q7.stop_clean,
                       "pause": q7.pause_clean, "dock": q7.return_to_dock}
            if action_key == "rooms":
                if not room_names or any(not name.strip() for name in room_names):
                    return {"error": "Provide non-empty room_names."}
                rooms = await _q7_rooms(q7)
                if len({room.raw_name.casefold() for room in rooms.values()}) != len(rooms):
                    return {"error": "Duplicate names on the current map. Rename rooms first."}
                segments = resolve_room_names(rooms, room_names)
                await q7.clean_segments(list(dict.fromkeys(segments)))
            elif room_names:
                return {"error": "Use action='rooms' with room_names."}
            elif action_key in actions:
                await actions[action_key]()
            else:
                return {"error": "B01 Q7 supports start, stop, pause, dock and rooms only."}
            conn.invalidate(device)
            return {"action": action_key, "sent": True}
        v1 = device.v1_properties
        if action_key == "rooms":
            if not room_names:
                return {"error": "action='rooms' requires room_names (call roborock_get_rooms for valid names)."}
            await conn.refresh(device, v1.rooms, "rooms")
            segments = resolve_room_names(v1.rooms.room_map, room_names)
            await v1.command.send(RoborockCommand.APP_SEGMENT_CLEAN, [{"segments": segments, "repeat": 1}])
        elif action_key in _ACTIONS:
            await v1.command.send(_ACTIONS[action_key])
        else:
            valid = ", ".join([*_ACTIONS, "rooms"])
            return {"error": f"Unknown action {action!r}. Valid actions: {valid}."}

        conn.invalidate(device)
        await conn.refresh(device, v1.status, "status")
        return {
            "action": action_key,
            "sent": True,
            "status": format_status(
                v1.status,
                device_name=device.name,
                model=device.product.model,
                local=device.is_local_connected,
            ),
        }
    except Exception as err:  # noqa: BLE001
        return _error_dict(err)


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
