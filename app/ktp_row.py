"""Bound the two adjacent KTP labels even when OCR emits one text box."""
import re

BLOOD_LABEL = r"GOL(?:ONGAN)?[ \t]*\.?[ \t]*DARAH"
_SEPARATOR = r"(?:[ \t]*[:：=][ \t]*|[ \t]+|$)"
GENDER_ROW = re.compile(
    rf"^[ \t]*(?P<label>(?:JENIS[ \t]*)?KELAMIN){_SEPARATOR}"
    rf"(?P<gender>.*?)(?:(?P<blood_label>{BLOOD_LABEL}){_SEPARATOR}(?P<blood>.*))?$",
    re.IGNORECASE,
)


def normalized_gender(value: str) -> str | None:
    if re.fullmatch(r"LAKI\s*-?\s*LAKI", value, re.IGNORECASE):
        return "LAKI-LAKI"
    if value.upper() == "PEREMPUAN":
        return "PEREMPUAN"
    return None


def is_blood_group(value: str) -> bool:
    return bool(re.fullmatch(r"(?:AB|A|B|O)(?:\s*[+-])?", value, re.IGNORECASE))
