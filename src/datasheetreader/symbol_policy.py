from __future__ import annotations

import re


POWER_RE = re.compile(r"^(VDD|VCC|VBAT|AVDD|DVDD|PVDD|VIN|VREF|VCCA|VDDD)", re.I)
GROUND_RE = re.compile(r"^(GND|VSS|AGND|DGND|PGND|EP|PAD)$", re.I)
NO_CONNECT_RE = re.compile(r"^(NC|DNC|N\.C\.|DO\s*NOT\s*CONNECT)$", re.I)
INPUT_HINT_RE = re.compile(r"(RESET|NRST|BOOT|ENABLE|^EN$|^CS$|^CLK|SCK|MOSI|RXD?|IN\b)", re.I)
OUTPUT_HINT_RE = re.compile(r"(TXD?|MISO|OUT\b|INT|IRQ|ALERT|READY|DONE)", re.I)
GPIO_RE = re.compile(r"(GPIO|I/O|IO\b|P[A-Z]\d+|PORT)", re.I)
ANALOG_RE = re.compile(r"(ADC|DAC|AIN|AOUT|XTAL|OSC|SENSE|FB|COMP|REF)", re.I)


def infer_pin_type(name: str, description: str = "") -> tuple[str, list[str]]:
    text = f"{name} {description}".strip()
    warnings: list[str] = []
    if NO_CONNECT_RE.search(name):
        return "no_connect", []
    if POWER_RE.search(name) or GROUND_RE.search(name):
        return "power_in", []
    if GPIO_RE.search(text):
        return "bidirectional", ["electrical type inferred from GPIO-like name"]
    if INPUT_HINT_RE.search(text):
        return "input", ["electrical type inferred from pin name/description"]
    if OUTPUT_HINT_RE.search(text):
        return "output", ["electrical type inferred from pin name/description"]
    if ANALOG_RE.search(text):
        return "passive", ["analog/passive pin type needs human confirmation"]
    return "unspecified", ["electrical type could not be inferred"]


def normalize_datasheet_pin_type(raw_type: str) -> tuple[str, list[str]]:
    normalized = raw_type.upper().replace(" ", "").replace("_", "")
    warnings: list[str] = []
    if not normalized:
        return "unspecified", ["missing datasheet pin type"]
    if normalized in {"G", "AG", "P", "AP"}:
        return "power_in", []
    if "I/O" in normalized or "AIO" in normalized or normalized in {"IO", "IOPU", "IOPD"}:
        return "bidirectional", []
    if normalized.startswith("AI"):
        return "input", ["analog input type mapped to KiCad input"]
    if normalized.startswith("AO"):
        return "output", ["analog output type mapped to KiCad output"]
    if normalized.startswith("I"):
        return "input", []
    if normalized.startswith("O"):
        return "output", []
    return "unspecified", [f"unmapped datasheet pin type: {raw_type}"]


def infer_unit_and_side(name: str, electrical_type: str) -> tuple[str, str]:
    upper = name.upper()
    if electrical_type == "power_in" or upper in {"EP", "PAD"}:
        if _is_regulator_pin(upper):
            return "SerDes_Clock_Reset_Regulator", "top" if not upper.startswith("GND") else "bottom"
        if upper.startswith(("GND", "VSS", "AGND", "DGND", "PGND", "SGND", "PLLGND")):
            return "Power_Ground", "bottom"
        return "Power_Ground", "top"
    if re.match(r"^P[0-4]MDI[ABCD][PN]$", upper):
        return "Ethernet_MDI_Ports", "left"
    if upper.startswith(("HSON", "HSOP", "HSIN", "HSIP")):
        return "SerDes_Clock_Reset_Regulator", "right" if electrical_type == "output" else "left"
    if _is_extension_gmac2_pin(upper):
        return "Extension_GMAC2_RGMII_MII", "left" if electrical_type != "output" else "right"
    if _is_led_strap_gpio_pin(upper):
        return "LED_Strapping_GPIO", "left"
    if _is_management_pin(upper):
        return "Management_SMI_GPIO", "left"
    if _is_clock_reset_misc_pin(upper):
        return "SerDes_Clock_Reset_Regulator", "left" if electrical_type != "output" else "right"
    if _is_regulator_pin(upper):
        return "SerDes_Clock_Reset_Regulator", "left" if electrical_type != "output" else "right"
    port_match = re.match(r"P([A-Z])\d+", upper)
    if port_match:
        return f"GPIO{port_match.group(1)}", "left"
    if electrical_type == "output":
        return "Misc", "right"
    if electrical_type == "no_connect":
        return "NC", "left"
    return "Misc", "left"


def _is_extension_gmac2_pin(upper: str) -> bool:
    return bool(
        re.search(r"\bRG2_?|M2M_?|M2P_?", upper)
        or re.match(r"^GPIO(0[1-9]|1[0-2])/", upper)
        or re.match(r"^GPIO(0[1-9]|1[0-2])$", upper)
    )


def _is_led_strap_gpio_pin(upper: str) -> bool:
    return bool(
        re.match(r"^GPIO(39|4[0-9]|5[0-2]|57)\b", upper)
        or "LAN" in upper and "LED" in upper
        or any(token in upper for token in ("EEPROM_MOD", "EN_SPIF", "DIS_8051", "DISAUTOLOAD", "EN_PHY", "LED_DA", "LED_CK", "SMI_SEL", "EN_PWRLIGHT", "INTERRUPT"))
    )


def _is_management_pin(upper: str) -> bool:
    return any(token in upper for token in ("SCK", "MDC", "SDA", "MDIO"))


def _is_clock_reset_misc_pin(upper: str) -> bool:
    return any(token in upper for token in ("XTAL", "NRESET", "RESET", "MDIREF", "RTT"))


def _is_regulator_pin(upper: str) -> bool:
    return any(token in upper for token in ("EN_SWR", "GND_SWR", "HV_SWR", "LX"))
