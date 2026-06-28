from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest

from datasheetreader.config import default_config, load_config, save_config
from datasheetreader.cli import _default_output_dir
from datasheetreader.deepseek import normalize_electrical_type
from datasheetreader.llm import parse_json_content
from datasheetreader.extraction import extract_pin_rows, extract_pin_rows_from_pipe_text, extract_pin_rows_from_tables
from datasheetreader.kicad_symbol_writer import write_kicad_symbol
from datasheetreader.footprint import match_footprints
from datasheetreader.models import ComponentTarget, DatasheetPart, PartIR, Pin, PackageCandidate, load_ir, save_ir
from datasheetreader.pdf_pipeline import classify_page
from datasheetreader.symbol_decision import decide_symbol_layout
from datasheetreader.symbol_policy import infer_unit_and_side
from datasheetreader.symbol import write_kipart_csv, write_kipart_csv_with_options


class ExtractionTests(unittest.TestCase):
    def test_extract_pin_rows_from_simple_text(self) -> None:
        text = """
        Pin Name Description
        1 VDD Main supply
        2 PA0 GPIO input output
        3 GND Ground
        """
        pins = extract_pin_rows(text, page=4)
        self.assertEqual([pin.number for pin in pins], ["1", "2", "3"])
        self.assertEqual(pins[0].electrical_type, "power_in")
        self.assertEqual(pins[1].electrical_type, "bidirectional")
        self.assertEqual(pins[1].source.page, 4)

    def test_extract_assignment_table_with_two_column_groups(self) -> None:
        table = """
        Name | Pin No. | Type |  | Name | Pin No. | Type
        GND | 1 | G |  | AVDDH | 21 | AP
        P3MDIAP | 2 | AI/O |  | P4MDIAP | 22 | AI/O
        P3MDIAN | 3 | AI/O |  | P4MDIAN | 23 | AI/O
        """
        pins = extract_pin_rows_from_tables([table], page=18)
        self.assertEqual([pin.number for pin in pins], ["1", "21", "2", "22", "3", "23"])
        self.assertEqual(pins[0].electrical_type, "power_in")
        self.assertEqual(pins[1].electrical_type, "power_in")
        self.assertEqual(pins[3].electrical_type, "bidirectional")

    def test_multifunction_pin_names_are_normalized(self) -> None:
        table = """
        Name | Pin No. | Type
        GPIO02/RG2 TXD2/M2M TXD2/ M2P RXD2/UART TX | 46 | I/O
        GPIO05/RG2 TXCTL/M2M TXE N/M2P RXDV/SPIF D0 | 49 | I/O
        GPIO08/RG2 RXCTL/M2M RXD V/M2P TXEN | 52 | I/O
        GPIO54/SCK/MDC/EN EEE | 87 | I/O
        """
        pins = extract_pin_rows_from_tables([table], page=19)
        self.assertEqual(pins[0].name, "GPIO02/RG2_TXD2/M2M_TXD2/M2P_RXD2/UART_TX")
        self.assertEqual(pins[1].name, "GPIO05/RG2_TXCTL/M2M_TXEN/M2P_RXDV/SPIF_D0")
        self.assertEqual(pins[2].name, "GPIO08/RG2_RXCTL/M2M_RXDV/M2P_TXEN")
        self.assertEqual(pins[3].name, "GPIO54/SCK/MDC/EN_EEE")

    def test_pipe_text_pin_description_rows_are_extracted(self) -> None:
        text = """
        Pin Name | Pin No. | Type | Function
        GPIO0 | 1 | I/O | Boot strapping, ADC2_CH1
        VDD | 5 | P | Power supply
        GND | 6 | G | Ground
        """
        pins = extract_pin_rows_from_pipe_text(text, page=12)
        self.assertEqual([pin.number for pin in pins], ["1", "5", "6"])
        self.assertEqual(pins[0].name, "GPIO0")
        self.assertEqual(pins[0].electrical_type, "bidirectional")


class SymbolTests(unittest.TestCase):
    def test_write_kipart_csv(self) -> None:
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "pins.kipart.csv"
            ir = PartIR(
                part=DatasheetPart(mpn="TEST123", datasheet_file="test.pdf"),
                pins=[Pin(number="1", name="VDD", electrical_type="power_in", unit="Power", side="top")],
            )
            write_kipart_csv(ir, path, footprint="Package_SO:SOIC-8_3.9x4.9mm_P1.27mm")
            text = path.read_text(encoding="utf-8")
            self.assertIn("TEST123", text)
            self.assertIn("Package_SO:SOIC-8_3.9x4.9mm_P1.27mm", text)
            self.assertIn("VDD", text)
            self.assertNotIn("\n\nPin,", text)
            self.assertIn("Pin,Name,Type,Side,Unit,Style,Hidden", text)

    def test_write_kipart_csv_uses_full_pin_name_by_default(self) -> None:
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "pins.kipart.csv"
            ir = PartIR(
                part=DatasheetPart(mpn="TEST123"),
                pins=[
                    Pin(
                        number="1",
                        name="GPIO02/RG2_TXD2/M2M_TXD2/M2P_RXD2/UART_TX",
                        display_name="GPIO02",
                    )
                ],
            )
            write_kipart_csv(ir, path)
            text = path.read_text(encoding="utf-8")
            self.assertIn("GPIO02/RG2_TXD2/M2M_TXD2/M2P_RXD2/UART_TX", text)

            write_kipart_csv_with_options(ir, path, pin_name_mode="primary")
            text = path.read_text(encoding="utf-8")
            self.assertIn(",GPIO02,", text)
            self.assertNotIn("RG2_TXD2", text)

    def test_internal_symbol_writer_outputs_kicad_sym(self) -> None:
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "symbol.kicad_sym"
            ir = PartIR(
                part=DatasheetPart(mpn="TEST123", datasheet_file="test.pdf"),
                pins=[
                    Pin(number="1", name="VDD", electrical_type="power_in", unit="Power", side="top"),
                    Pin(number="2", name="GND", electrical_type="power_in", unit="Power", side="bottom"),
                ],
            )
            write_kicad_symbol(ir, path)
            text = path.read_text(encoding="utf-8")
            self.assertIn("(kicad_symbol_lib", text)
            self.assertIn('(symbol "TEST123"', text)
            self.assertIn('(number "1"', text)

    def test_internal_symbol_writer_splits_large_units(self) -> None:
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "symbol.kicad_sym"
            ir = PartIR(
                part=DatasheetPart(mpn="BIG"),
                pins=[
                    Pin(number=str(i), name=f"GPIO{i}", electrical_type="bidirectional", unit="GPIO")
                    for i in range(1, 41)
                ],
            )
            write_kicad_symbol(ir, path, layout=default_config().symbol_layout)
            text = path.read_text(encoding="utf-8")
            self.assertIn('(symbol "BIG_1_1"', text)
            self.assertIn('(symbol "BIG_2_1"', text)

    def test_split_symbol_reassigns_unit_pin_sides(self) -> None:
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "symbol.kicad_sym"
            ir = PartIR(
                part=DatasheetPart(mpn="SPLIT"),
                pins=[
                    Pin(number="1", name="VDD", electrical_type="power_in", unit="Core", side="left"),
                    Pin(number="2", name="GND", electrical_type="power_in", unit="Core", side="left"),
                    Pin(number="3", name="IN", electrical_type="input", unit="Core", side="left"),
                    Pin(number="4", name="OUT", electrical_type="output", unit="Core", side="left"),
                    Pin(number="5", name="GPIO0", electrical_type="bidirectional", unit="Core", side="left"),
                    Pin(number="6", name="GPIO1", electrical_type="bidirectional", unit="Core", side="left"),
                ],
            )
            write_kicad_symbol(ir, path, layout=default_config().symbol_layout)
            text = path.read_text(encoding="utf-8")
            self.assertIn("(pin power_in line", text)
            self.assertIn(" 270) (length", text)
            self.assertIn(" 90) (length", text)
            self.assertIn("(pin output line", text)
            self.assertIn(" 180) (length", text)


class FootprintTests(unittest.TestCase):
    def test_match_footprints_by_metadata(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            work = root / "work"
            lib = root / "Package_SO.pretty"
            lib.mkdir(parents=True)
            (lib / "SOIC-8_3.9x4.9mm_P1.27mm.kicad_mod").write_text(
                """
                (footprint "SOIC-8_3.9x4.9mm_P1.27mm"
                  (pad "1" smd rect)
                  (pad "2" smd rect)
                  (pad "3" smd rect)
                  (pad "4" smd rect)
                  (pad "5" smd rect)
                  (pad "6" smd rect)
                  (pad "7" smd rect)
                  (pad "8" smd rect))
                """,
                encoding="utf-8",
            )
            ir = PartIR(
                part=DatasheetPart(mpn="TEST_SOIC"),
                pins=[Pin(number=str(i), name=f"P{i}") for i in range(1, 9)],
                packages=[
                    PackageCandidate(
                        package_family="SOIC",
                        pin_count=8,
                        pitch_mm=1.27,
                        body_size_mm=[3.9, 4.9],
                    )
                ],
            )
            save_ir(ir, work / "part.json")
            candidates = match_footprints(work, root)
            self.assertEqual(candidates[0]["footprint"], "Package_SO:SOIC-8_3.9x4.9mm_P1.27mm")
            self.assertGreater(candidates[0]["score"], 0.9)
            self.assertTrue(json.loads((work / "footprint_candidates.json").read_text(encoding="utf-8")))


class DeepSeekParsingTests(unittest.TestCase):
    def test_parse_json_content_accepts_markdown_fenced_json(self) -> None:
        parsed = parse_json_content('```json\n{"pins": [{"number": "1", "name": "VDD"}]}\n```')
        self.assertEqual(parsed["pins"][0]["name"], "VDD")

    def test_normalize_electrical_type_aliases(self) -> None:
        self.assertEqual(normalize_electrical_type("I/O"), "bidirectional")
        self.assertEqual(normalize_electrical_type("Power Input"), "power_in")
        self.assertEqual(normalize_electrical_type("NC"), "no_connect")


class ConfigAndClassificationTests(unittest.TestCase):
    def test_config_roundtrip_has_deepseek_provider(self) -> None:
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            save_config(default_config(), path)
            loaded = load_config(path)
            self.assertEqual(loaded.get_provider("deepseek").model, "deepseek-chat")
            self.assertIn("openai", loaded.llm_providers)

    def test_part_ir_preserves_selected_target(self) -> None:
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "part.json"
            target = ComponentTarget(part_number="STM32F405xx", package="LQFP-64", pin_count=64)
            save_ir(PartIR(part=DatasheetPart(mpn="STM32F405xx"), targets=[target], selected_target=target), path)
            loaded = load_ir(path)
            self.assertEqual(loaded.selected_target.package, "LQFP-64")
            self.assertEqual(loaded.targets[0].pin_count, 64)

    def test_root_config_uses_safe_defaults(self) -> None:
        loaded = load_config(Path("datasheetreader.config.json"))
        self.assertEqual(loaded.llm_provider, "deepseek")
        self.assertEqual(loaded.get_provider().api_key, "")
        self.assertEqual(loaded.get_provider().api_key_env, "DEEPSEEK_API_KEY")
        self.assertEqual(loaded.symbol_layout.pin_name_mode, "full")
        self.assertTrue(loaded.symbol_layout.split_units)
        self.assertIn("pin_description", loaded.evidence.review_roles)
        self.assertNotIn("table_of_contents", loaded.evidence.review_roles)
        self.assertIn("table_of_contents", loaded.evidence.ai_context_roles)

    def test_run_default_output_dir_is_sanitized(self) -> None:
        self.assertEqual(_default_output_dir(Path("docs/My Part?.pdf")), Path("output/My_Part"))
        self.assertEqual(_default_output_dir(Path("ignored.pdf"), "RTL8367S-CG"), Path("output/RTL8367S-CG"))

    def test_classify_assignment_separates_description(self) -> None:
        assignment_roles, _ = classify_page(
            "Name | Pin No. | Type\nGND | 1 | G\nVDD | 2 | P\nGPIO | 3 | I/O"
        )
        description_roles, _ = classify_page(
            "Pin Name | Pin No. | Type | Description\nGPIO | 3 | I/O | General Purpose"
        )
        self.assertIn("pin_assignment", assignment_roles)
        self.assertIn("pin_description", description_roles)
        self.assertNotIn("pin_assignment", description_roles)

    def test_table_of_contents_is_not_a_review_role(self) -> None:
        roles, _ = classify_page(
            """
            Contents
            1 Overview ................ 1
            2 Pin Definitions ........ 10
            3 Package Information .... 22
            4 Electrical Characteristics 31
            """
        )
        config = default_config()
        self.assertIn("table_of_contents", roles)
        self.assertFalse(set(roles).intersection(config.evidence.review_roles))

    def test_esp32_style_pin_description_is_detected(self) -> None:
        roles, _ = classify_page(
            """
            Pin Name | No. | Type | Function
            GPIO0 | 25 | I/O | Boot strapping, RTC GPIO11, ADC2_CH1, TOUCH1
            GPIO1 | 35 | I/O | U0TXD, CLK_OUT3
            GPIO2 | 24 | I/O | ADC2_CH2, TOUCH2, HSPIWP
            GPIO3 | 34 | I/O | U0RXD
            GPIO4 | 26 | I/O | ADC2_CH0, TOUCH0
            GPIO5 | 29 | I/O | VSPICS0
            """
        )
        self.assertIn("pin_description", roles)

    def test_symbol_decision_prefers_single_unit_for_48_pins(self) -> None:
        with TemporaryDirectory() as tmp:
            work = Path(tmp)
            ir = PartIR(
                part=DatasheetPart(mpn="ESP32_STYLE"),
                pins=[
                    Pin(number=str(i), name=f"GPIO{i}", unit="GPIO", side="left" if i <= 24 else "right")
                    for i in range(1, 49)
                ],
            )
            save_ir(ir, work / "part.json")
            layout = default_config().symbol_layout
            decision = decide_symbol_layout(work, layout)
            self.assertFalse(decision.split_units)
            self.assertFalse(layout.split_units)

    def test_symbol_decision_splits_large_pin_count(self) -> None:
        with TemporaryDirectory() as tmp:
            work = Path(tmp)
            ir = PartIR(
                part=DatasheetPart(mpn="LARGE"),
                pins=[Pin(number=str(i), name=f"P{i}", unit="GPIO", side="left") for i in range(1, 129)],
            )
            save_ir(ir, work / "part.json")
            decision = decide_symbol_layout(work, default_config().symbol_layout)
            self.assertTrue(decision.split_units)

    def test_rtl_style_pin_names_map_to_function_units(self) -> None:
        self.assertEqual(infer_unit_and_side("P3MDIAP", "bidirectional")[0], "Ethernet_MDI_Ports")
        self.assertEqual(
            infer_unit_and_side("GPIO06/RG2TXCLK/M2MTXCLK/M2PRXCLK", "bidirectional")[0],
            "Extension_GMAC2_RGMII_MII",
        )
        self.assertEqual(infer_unit_and_side("GPIO55/SDA/MDIO", "bidirectional")[0], "Management_SMI_GPIO")
        self.assertEqual(infer_unit_and_side("EN_SWR", "input")[0], "SerDes_Clock_Reset_Regulator")


if __name__ == "__main__":
    unittest.main()
