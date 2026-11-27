"""Pull the punches of a ZKTeco device (MB360 and the like) over its TCP port (4370 by default)."""

from __future__ import annotations

import ipaddress
from datetime import datetime

CONNECT_TIMEOUT = 10
PROBE_TIMEOUT = 5  # a connection check must answer quickly: a device that does not reply in this time is shown as not connected


class DeviceError(Exception):
    """The device cannot be reached or refused the request; the message is fit to show to a person."""


def _networks() -> list:
    from app.core.config import get_settings

    found = []
    for item in get_settings().device_networks.split(","):
        if item.strip():
            try:
                found.append(ipaddress.ip_network(item.strip(), strict=False))
            except ValueError:
                raise DeviceError(f"DEVICE_NETWORKS has a network that cannot be read: {item.strip()}.") from None
    return found


def _device_ports() -> set[int]:
    from app.core.config import get_settings

    return {int(item) for item in get_settings().device_ports.split(",") if item.strip().isdigit()} or {4370}


def check_address(host: str, port: int | None = None) -> str:
    """A device address: on the company network (10.100.1.5) or the public address its site forwards to it (113.203.239.254:52561).

    The server connects to whatever is listed in Manage Devices, so the list must not be a way to make it call itself or its neighbours:
    * never this machine (loopback), a link-local address (169.254.x.x, which is where a cloud server's metadata service lives), multicast, broadcast, unspecified or reserved;
    * an IPv6 address that wraps an IPv4 one is judged by the IPv4 address;
    * with DEVICE_NETWORKS set, only an address inside one of those networks;
    * on a private (company network) address only a device port (DEVICE_PORTS, 4370 by default), so the list cannot be used to probe the database or another service
      next to the server; a public address may use the port its site forwards, 1024 or above."""
    try:
        address = ipaddress.ip_address(host.strip())
    except ValueError:
        raise DeviceError("Enter the device's IP address, for example 10.100.3.20.") from None
    mapped = getattr(address, "ipv4_mapped", None)
    if mapped is not None:
        address = mapped
    if address.is_loopback or address.is_link_local or address.is_multicast or address.is_unspecified or address.is_reserved or str(address).endswith(".255"):
        raise DeviceError("That is not a device address.")
    allowed = _networks()
    if allowed and not any(address.version == network.version and address in network for network in allowed):
        raise DeviceError("That address is outside the networks devices may be on (DEVICE_NETWORKS).")
    if port is not None:
        try:
            port = int(port)
        except (TypeError, ValueError):
            raise DeviceError("The device port must be a number.") from None
        ports = _device_ports()
        if not 1 <= port <= 65535 or (port not in ports and (address.is_private or port < 1024)):
            raise DeviceError(f"Port {port} is not a device port. A device on the company network is read on port {', '.join(str(item) for item in sorted(ports))} (DEVICE_PORTS).")
    return str(address)


# The punch state a ZKTeco device stores with each punch (the key the person pressed): 0 Check-In, 1 Check-Out, 2 Break-Out, 3 Break-In, 4 Overtime-In, 5 Overtime-Out.
STATES = {0: "in", 4: "in", 1: "out", 5: "out", 2: "break", 3: "break"}


def fetch_punches(host: str, port: int = 4370, password: str = "") -> list[tuple[str, datetime, str]]:
    """Every punch stored in the device as (user id, time, state: "in", "out", "break" or "" when the device did not say). The device is only read, never changed."""
    from zk import ZK  # imported here so that the app starts without the library when no device is used

    address = check_address(host, port)
    try:
        secret = int(password) if str(password).strip().isdigit() else 0
    except ValueError:
        secret = 0
    device = ZK(address, port=int(port), timeout=CONNECT_TIMEOUT, password=secret, force_udp=False, ommit_ping=True)
    connection = None
    try:
        connection = device.connect()
        records = connection.get_attendance() or []
        return [(str(item.user_id), item.timestamp, STATES.get(getattr(item, "punch", None), "")) for item in records if getattr(item, "timestamp", None)]
    except Exception as error:  # the library raises its own and socket errors
        raise DeviceError(f"Could not read the device at {address}:{port} ({error.__class__.__name__}: {error}).") from None
    finally:
        if connection is not None:
            try:
                connection.disconnect()
            except Exception:  # noqa: BLE001 - nothing to do when the link is already gone
                pass


def set_clock(host: str, port: int = 4370, password: str = "", when: datetime | None = None) -> datetime:
    """Set the device's date and time (a device whose clock was never set stamps every punch in the year 2000)."""
    from zk import ZK

    address = check_address(host, port)
    secret = int(password) if str(password).strip().isdigit() else 0
    stamp = when or datetime.now()
    device = ZK(address, port=int(port), timeout=CONNECT_TIMEOUT, password=secret, force_udp=False, ommit_ping=True)
    connection = None
    try:
        connection = device.connect()
        connection.set_time(stamp)
        return stamp
    except Exception as error:
        raise DeviceError(f"Could not set the time of the device at {address}:{port} ({error.__class__.__name__}: {error}).") from None
    finally:
        if connection is not None:
            try:
                connection.disconnect()
            except Exception:  # noqa: BLE001
                pass


def probe(host: str, port: int = 4370, password: str = "") -> dict:
    """Connect to a device and ask who it is, without reading or changing any punch: its serial number, clock, enrolled users and stored punches."""
    from zk import ZK

    address = check_address(host, port)
    secret = int(password) if str(password).strip().isdigit() else 0
    device = ZK(address, port=int(port), timeout=PROBE_TIMEOUT, password=secret, force_udp=False, ommit_ping=True)
    connection = None
    try:
        connection = device.connect()
        info: dict = {"serial": "", "device_time": "", "users": None, "records": None}
        for key, read in (("serial", connection.get_serialnumber), ("device_time", connection.get_time)):
            try:
                value = read()
                info[key] = value.strftime("%Y-%m-%d %H:%M:%S") if hasattr(value, "strftime") else str(value or "")
            except Exception:  # noqa: BLE001 - an older firmware may not answer one of them; it is still connected
                pass
        try:
            connection.read_sizes()
            info["users"], info["records"] = int(connection.users), int(connection.records)
        except Exception:  # noqa: BLE001
            pass
        return info
    except Exception as error:
        raise DeviceError(f"Could not connect to the device at {address}:{port} ({error.__class__.__name__}: {error}).") from None
    finally:
        if connection is not None:
            try:
                connection.disconnect()
            except Exception:  # noqa: BLE001
                pass
