from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import json
import os


DEFAULT_CONFIG_FILE = "datasheetreader.config.json"


@dataclass
class LLMProviderConfig:
    name: str
    provider_type: str = "openai_compatible"
    base_url: str = ""
    api_key_env: str = ""
    api_key: str = ""
    model: str = ""
    temperature: float = 0.0
    max_tokens: int = 65536
    timeout: int = 120
    max_retries: int = 2

    def resolved_api_key(self, explicit_api_key: str | None = None) -> str:
        return explicit_api_key or self.api_key or os.environ.get(self.api_key_env, "")


@dataclass
class SymbolLayoutConfig:
    pin_spacing_mm: float = 3.81
    pin_length_mm: float = 5.08
    max_pins_per_side: int = 32
    font_size_mm: float = 1.0
    split_units: bool = True
    pin_name_mode: str = "full"
    mode: str = "auto"
    ai_decision: bool = True
    single_unit_pin_limit: int = 64
    split_pin_threshold: int = 96


@dataclass
class EvidenceConfig:
    review_roles: list[str] = field(
        default_factory=lambda: [
            "pin_assignment",
            "pin_description",
            "pinout_diagram",
            "package_reference",
            "mechanical_drawing",
            "land_pattern",
        ]
    )
    ai_context_roles: list[str] = field(
        default_factory=lambda: [
            "pin_assignment",
            "pin_description",
            "pinout_diagram",
            "package_reference",
            "mechanical_drawing",
            "land_pattern",
            "ordering",
            "table_of_contents",
        ]
    )
    top_review_pages: int = 16
    top_ai_pages: int = 16


@dataclass
class AppConfig:
    llm_provider: str = "deepseek"
    llm_providers: dict[str, LLMProviderConfig] = field(default_factory=dict)
    backend: str = "kicad"
    kicad_footprint_libraries: list[str] = field(default_factory=list)
    symbol_backend: str = "kipart"
    symbol_layout: SymbolLayoutConfig = field(default_factory=SymbolLayoutConfig)
    evidence: EvidenceConfig = field(default_factory=EvidenceConfig)

    def get_provider(self, name: str | None = None) -> LLMProviderConfig:
        provider_name = name or self.llm_provider
        try:
            return self.llm_providers[provider_name]
        except KeyError as exc:
            known = ", ".join(sorted(self.llm_providers)) or "<none>"
            raise ValueError(f"Unknown LLM provider '{provider_name}'. Configured providers: {known}") from exc


def default_config() -> AppConfig:
    return AppConfig(
        backend="kicad",
        llm_provider="deepseek",
        llm_providers={
            "deepseek": LLMProviderConfig(
                name="deepseek",
                base_url="https://api.deepseek.com",
                api_key_env="DEEPSEEK_API_KEY",
                model="deepseek-chat",
            ),
            "openai": LLMProviderConfig(
                name="openai",
                base_url="https://api.openai.com/v1",
                api_key_env="OPENAI_API_KEY",
                model="gpt-4.1-mini",
            ),
        },
    )


def load_config(path: Path | None = None) -> AppConfig:
    config_path = path or Path(DEFAULT_CONFIG_FILE)
    if not config_path.exists():
        return default_config()
    return app_config_from_dict(json.loads(config_path.read_text(encoding="utf-8")))


def save_config(config: AppConfig, path: Path) -> None:
    path.write_text(json.dumps(app_config_to_dict(config), ensure_ascii=False, indent=2), encoding="utf-8")


def app_config_from_dict(data: dict[str, Any]) -> AppConfig:
    providers_data = data.get("llm_providers") or {}
    providers: dict[str, LLMProviderConfig] = {}
    for name, provider_data in providers_data.items():
        provider_payload = dict(provider_data)
        provider_payload.setdefault("name", name)
        providers[name] = LLMProviderConfig(**provider_payload)
    if not providers:
        providers = default_config().llm_providers
    layout_data = data.get("symbol_layout") or {}
    evidence_data = data.get("evidence") or {}
    return AppConfig(
        backend=data.get("backend", "kicad"),
        llm_provider=data.get("llm_provider", data.get("provider", "deepseek")),
        llm_providers=providers,
        kicad_footprint_libraries=list(data.get("kicad_footprint_libraries") or []),
        symbol_backend=data.get("symbol_backend", "kipart"),
        symbol_layout=SymbolLayoutConfig(**layout_data),
        evidence=EvidenceConfig(**evidence_data),
    )


def app_config_to_dict(config: AppConfig) -> dict[str, Any]:
    return {
        "backend": config.backend,
        "llm_provider": config.llm_provider,
        "llm_providers": {
            name: {
                "provider_type": provider.provider_type,
                "base_url": provider.base_url,
                "api_key_env": provider.api_key_env,
                "api_key": provider.api_key,
                "model": provider.model,
                "temperature": provider.temperature,
                "max_tokens": provider.max_tokens,
                "timeout": provider.timeout,
                "max_retries": provider.max_retries,
            }
            for name, provider in config.llm_providers.items()
        },
        "kicad_footprint_libraries": config.kicad_footprint_libraries,
        "symbol_backend": config.symbol_backend,
        "symbol_layout": {
            "pin_spacing_mm": config.symbol_layout.pin_spacing_mm,
            "pin_length_mm": config.symbol_layout.pin_length_mm,
            "max_pins_per_side": config.symbol_layout.max_pins_per_side,
            "font_size_mm": config.symbol_layout.font_size_mm,
            "split_units": config.symbol_layout.split_units,
            "pin_name_mode": config.symbol_layout.pin_name_mode,
            "mode": config.symbol_layout.mode,
            "ai_decision": config.symbol_layout.ai_decision,
            "single_unit_pin_limit": config.symbol_layout.single_unit_pin_limit,
            "split_pin_threshold": config.symbol_layout.split_pin_threshold,
        },
        "evidence": {
            "review_roles": config.evidence.review_roles,
            "ai_context_roles": config.evidence.ai_context_roles,
            "top_review_pages": config.evidence.top_review_pages,
            "top_ai_pages": config.evidence.top_ai_pages,
        },
    }
