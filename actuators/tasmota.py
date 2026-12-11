import ipaddress
from urllib.parse import quote


def build_tasmota_url(actuator, command):
    try:
        address = ipaddress.ip_address(actuator.ip)
    except ValueError as exc:
        raise ValueError("invalid actuator IP") from exc
    if not address.is_private:
        raise ValueError("actuator IP must be local")

    parameters = []
    if actuator.user:
        parameters.append(("user", actuator.user))
    if actuator.password:
        parameters.append(("password", actuator.password))
    parameters.append(("cmnd", command))

    encoded = "&".join(
        f"{quote(str(key), safe='')}={quote(str(value), safe='')}"
        for key, value in parameters
    )
    return f"http://{address}/cm?{encoded}"


def describe_tasmota_url(actuator):
    try:
        address = ipaddress.ip_address(actuator.ip)
    except ValueError as exc:
        raise ValueError("invalid actuator IP") from exc
    if not address.is_private:
        raise ValueError("actuator IP must be local")

    parameters = []
    if actuator.user:
        parameters.append("user=[REDACTED]")
    if actuator.password:
        parameters.append("password=[REDACTED]")
    parameters.append("cmnd=[REDACTED]")
    return f"http://{address}/cm?{'&'.join(parameters)}"
