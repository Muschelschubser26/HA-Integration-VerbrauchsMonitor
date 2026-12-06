"""Official Home Assistant backup preparation/resumption platform."""
from homeassistant.core import HomeAssistant
from .backup_gate import gate_for, finish_operation
from .database import prepare_backup_files


async def async_pre_backup(hass: HomeAssistant) -> None:
    """Drain admitted operations before HA enumerates the config directory."""
    gate = gate_for(hass)
    await gate.pause()
    try:
        await finish_operation(hass.async_add_executor_job(prepare_backup_files, hass))
    except BaseException:
        gate.resume()
        raise


async def async_post_backup(hass: HomeAssistant) -> None:
    """Resume pending work after HA's backup lifecycle completes."""
    gate_for(hass).resume()
