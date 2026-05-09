from __future__ import annotations

import math
import re
from typing import Any, Callable

from .models import ObserveField

SCALAR_KIND_MAP = {
    "float": "float32",
    "float32": "float32",
    "double": "float64",
    "float64": "float64",
    "int8": "int8",
    "byte": "int8",
    "char": "uint8",
    "octet": "uint8",
    "uint8": "uint8",
    "int16": "int16",
    "uint16": "uint16",
    "int32": "int32",
    "uint32": "uint32",
    "int64": "int64",
    "uint64": "uint64",
    "bool": "bool",
    "boolean": "bool",
    "string": "string",
    "wstring": "string",
}
CHARTABLE_KINDS = {
    "float32",
    "float64",
    "int8",
    "uint8",
    "int16",
    "uint16",
    "int32",
    "uint32",
    "bool",
}
JS_SAFE_INTEGER_MAX = 9_007_199_254_740_991


def build_field_catalog(
    *,
    type_name: str,
    message_cls: Any,
    resolve_message_class: Callable[[str], Any],
    max_array_indexed_length: int,
    sample: Any | None = None,
) -> list[ObserveField]:
    fields = _get_message_field_types(message_cls)
    catalog: list[ObserveField] = []
    for field_name, field_type in fields.items():
        sample_value = getattr(sample, field_name, None) if sample is not None else None
        catalog.extend(
            _describe_field(
                field_name,
                field_type,
                resolve_message_class=resolve_message_class,
                max_array_indexed_length=max_array_indexed_length,
                sample_value=sample_value,
            )
        )
    if not catalog and type_name:
        catalog.append(
            ObserveField(
                path="__message",
                value_kind="object",
                chartable=False,
                reason=f"Unable to inspect type {type_name}",
            )
        )
    return catalog


def extract_numeric_fields(
    *,
    message_obj: Any,
    message_cls: Any,
    resolve_message_class: Callable[[str], Any],
    max_array_indexed_length: int,
    field_specs: dict[str, ObserveField],
) -> dict[str, tuple[ObserveField, float]]:
    fields = _get_message_field_types(message_cls)
    extracted: dict[str, tuple[ObserveField, float]] = {}
    for field_name, field_type in fields.items():
        value = getattr(message_obj, field_name)
        _extract_field_values(
            prefix=field_name,
            field_type=field_type,
            value=value,
            resolve_message_class=resolve_message_class,
            max_array_indexed_length=max_array_indexed_length,
            field_specs=field_specs,
            target=extracted,
        )
    return extracted


def _extract_field_values(
    *,
    prefix: str,
    field_type: str,
    value: Any,
    resolve_message_class: Callable[[str], Any],
    max_array_indexed_length: int,
    field_specs: dict[str, ObserveField],
    target: dict[str, tuple[ObserveField, float]],
) -> None:
    normalized = _normalize_field_type(field_type)
    kind = normalized["kind"]
    if kind == "scalar":
        scalar_kind = normalized["value_type"]
        if scalar_kind not in CHARTABLE_KINDS:
            return
        numeric_value = _coerce_numeric_scalar(scalar_kind, value)
        if numeric_value is None:
            return
        field_spec = field_specs.get(prefix) or ObserveField(prefix, scalar_kind, scalar_kind in CHARTABLE_KINDS)
        target[prefix] = (field_spec, numeric_value)
        return
    if kind == "message":
        nested_cls = resolve_message_class(normalized["value_type"])
        for nested_name, nested_type in _get_message_field_types(nested_cls).items():
            _extract_field_values(
                prefix=f"{prefix}.{nested_name}",
                field_type=nested_type,
                value=getattr(value, nested_name),
                resolve_message_class=resolve_message_class,
                max_array_indexed_length=max_array_indexed_length,
                field_specs=field_specs,
                target=target,
            )
        return
    if kind in {"array", "sequence"}:
        item_type = normalized["value_type"]
        values = [] if value is None else list(value)
        nested_message = "/" in item_type and item_type not in SCALAR_KIND_MAP
        known_length = normalized.get("length")
        length = len(values) if values is not None else (known_length or 0)
        if nested_message and length <= max_array_indexed_length:
            nested_cls = resolve_message_class(item_type)
            for index, item in enumerate(values):
                for nested_name, nested_type in _get_message_field_types(nested_cls).items():
                    _extract_field_values(
                        prefix=f"{prefix}[{index}].{nested_name}",
                        field_type=nested_type,
                        value=getattr(item, nested_name),
                        resolve_message_class=resolve_message_class,
                        max_array_indexed_length=max_array_indexed_length,
                        field_specs=field_specs,
                        target=target,
                    )
            return
        scalar_kind = SCALAR_KIND_MAP.get(item_type)
        if scalar_kind not in CHARTABLE_KINDS:
            return
        coerced_values = [numeric for item in values if (numeric := _coerce_numeric_scalar(scalar_kind, item)) is not None]
        if length <= max_array_indexed_length:
            for index, numeric_value in enumerate(coerced_values):
                field_path = f"{prefix}[{index}]"
                field_spec = field_specs.get(field_path) or ObserveField(field_path, scalar_kind, True)
                target[field_path] = (field_spec, numeric_value)
            return
        if coerced_values:
            for suffix, numeric_value in (
                (".__len", float(length)),
                (".__min", min(coerced_values)),
                (".__max", max(coerced_values)),
                (".__mean", sum(coerced_values) / len(coerced_values)),
            ):
                field_path = f"{prefix}{suffix}"
                field_spec = field_specs.get(field_path) or ObserveField(field_path, "float64", True, virtual=True)
                target[field_path] = (field_spec, float(numeric_value))


def _describe_field(
    prefix: str,
    field_type: str,
    *,
    resolve_message_class: Callable[[str], Any],
    max_array_indexed_length: int,
    sample_value: Any | None,
) -> list[ObserveField]:
    normalized = _normalize_field_type(field_type)
    kind = normalized["kind"]
    if kind == "scalar":
        value_kind = normalized["value_type"]
        chartable = value_kind in CHARTABLE_KINDS
        reason = None
        if value_kind in {"int64", "uint64"}:
            chartable = False
            reason = "64-bit integers are not charted in V1"
        if value_kind == "string":
            chartable = False
            reason = "string values are not chartable"
        return [ObserveField(path=prefix, value_kind=value_kind, chartable=chartable, reason=reason)]
    if kind == "message":
        nested_cls = resolve_message_class(normalized["value_type"])
        catalog: list[ObserveField] = []
        for nested_name, nested_type in _get_message_field_types(nested_cls).items():
            nested_sample = getattr(sample_value, nested_name, None) if sample_value is not None else None
            catalog.extend(
                _describe_field(
                    f"{prefix}.{nested_name}",
                    nested_type,
                    resolve_message_class=resolve_message_class,
                    max_array_indexed_length=max_array_indexed_length,
                    sample_value=nested_sample,
                )
            )
        return catalog
    if kind in {"array", "sequence"}:
        item_type = normalized["value_type"]
        known_length = normalized.get("length")
        actual_length = (
            len(sample_value) if sample_value is not None and hasattr(sample_value, "__len__") else known_length
        )
        nested_message = "/" in item_type and item_type not in SCALAR_KIND_MAP
        scalar_kind = SCALAR_KIND_MAP.get(item_type, "object")
        if actual_length is None:
            return [
                ObserveField(
                    path=f"{prefix}[]",
                    value_kind=scalar_kind if not nested_message else "object",
                    chartable=False,
                    sample_required=True,
                    reason="sample required to inspect dynamic array length",
                )
            ]
        if nested_message and actual_length <= max_array_indexed_length:
            nested_cls = resolve_message_class(item_type)
            catalog: list[ObserveField] = []
            nested_values = [] if sample_value is None else list(sample_value)
            for index in range(actual_length):
                nested_sample = nested_values[index] if index < len(nested_values) else None
                for nested_name, nested_type in _get_message_field_types(nested_cls).items():
                    catalog.extend(
                        _describe_field(
                            f"{prefix}[{index}].{nested_name}",
                            nested_type,
                            resolve_message_class=resolve_message_class,
                            max_array_indexed_length=max_array_indexed_length,
                            sample_value=(
                                getattr(nested_sample, nested_name, None) if nested_sample is not None else None
                            ),
                        )
                    )
            return catalog
        if actual_length <= max_array_indexed_length and scalar_kind in SCALAR_KIND_MAP.values():
            return [
                ObserveField(
                    path=f"{prefix}[{index}]",
                    value_kind=scalar_kind,
                    chartable=scalar_kind in CHARTABLE_KINDS,
                    reason=None if scalar_kind in CHARTABLE_KINDS else "field is not chartable",
                )
                for index in range(actual_length)
            ]
        if scalar_kind in CHARTABLE_KINDS:
            return [
                ObserveField(path=f"{prefix}.__len", value_kind="uint32", chartable=True, virtual=True),
                ObserveField(path=f"{prefix}.__min", value_kind="float64", chartable=True, virtual=True),
                ObserveField(path=f"{prefix}.__max", value_kind="float64", chartable=True, virtual=True),
                ObserveField(path=f"{prefix}.__mean", value_kind="float64", chartable=True, virtual=True),
            ]
        return [
            ObserveField(
                path=prefix,
                value_kind="object",
                chartable=False,
                reason="array element type is not chartable",
            )
        ]
    return [ObserveField(path=prefix, value_kind="object", chartable=False, reason="unsupported field type")]


def _get_message_field_types(message_cls: Any) -> dict[str, str]:
    raw = getattr(message_cls, "get_fields_and_field_types", None)
    if raw is None:
        return {}
    fields = raw() if callable(raw) else raw
    return {str(name): str(value) for name, value in dict(fields).items()}


def _normalize_field_type(field_type: str) -> dict[str, Any]:
    value = field_type.strip()
    match = re.fullmatch(r"(.+)\[(\d+)\]", value)
    if match:
        return {"kind": "array", "value_type": match.group(1), "length": int(match.group(2))}
    match = re.fullmatch(r"sequence<(.+?)(?:,\s*(\d+))?>", value)
    if match:
        return {
            "kind": "sequence",
            "value_type": match.group(1),
            "length": int(match.group(2)) if match.group(2) else None,
        }
    base = re.sub(r"<=\d+$", "", value)
    scalar_kind = SCALAR_KIND_MAP.get(base)
    if scalar_kind is not None:
        return {"kind": "scalar", "value_type": scalar_kind}
    return {"kind": "message", "value_type": base}


def _coerce_numeric_scalar(value_kind: str, value: Any) -> float | None:
    if value_kind == "bool":
        return 1.0 if bool(value) else 0.0
    if value_kind in {"int64", "uint64"}:
        try:
            numeric = int(value)
        except Exception:
            return None
        return float(numeric) if abs(numeric) <= JS_SAFE_INTEGER_MAX else None
    try:
        if value_kind.startswith("int") or value_kind.startswith("uint"):
            return float(int(value))
        return float(value)
    except Exception:
        return None


def downsample_points(points: list[tuple[int, float]], max_points: int) -> list[tuple[int, float]]:
    if max_points <= 0 or len(points) <= max_points:
        return points
    bucket_count = max(1, max_points // 2)
    bucket_size = len(points) / bucket_count
    reduced: list[tuple[int, float]] = [points[0]]
    for bucket_index in range(bucket_count):
        start = int(math.floor(bucket_index * bucket_size))
        end = int(math.floor((bucket_index + 1) * bucket_size))
        bucket = points[start:end] or points[start : start + 1]
        if not bucket:
            continue
        min_point = min(bucket, key=lambda item: item[1])
        max_point = max(bucket, key=lambda item: item[1])
        if min_point[0] <= max_point[0]:
            reduced.extend([min_point, max_point])
        else:
            reduced.extend([max_point, min_point])
    if reduced[-1] != points[-1]:
        reduced.append(points[-1])
    deduped: list[tuple[int, float]] = []
    seen: set[tuple[int, float]] = set()
    for point in reduced:
        if point in seen:
            continue
        seen.add(point)
        deduped.append(point)
    if len(deduped) <= max_points:
        return deduped
    step = len(deduped) / max_points
    return [deduped[min(int(index * step), len(deduped) - 1)] for index in range(max_points)]


__all__ = ["build_field_catalog", "downsample_points", "extract_numeric_fields"]
