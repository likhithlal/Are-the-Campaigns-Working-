"""JSON numbers from Decimal without an intermediate float."""
from dataclasses import fields, is_dataclass
from datetime import date
from decimal import Decimal, localcontext
from fractions import Fraction
import json
from .models import DataError


def dumps(value):
    if is_dataclass(value):
        return dumps({f.name: getattr(value, f.name) for f in fields(value)})
    if value is None:
        return 'null'
    if type(value) is bool:
        return 'true' if value else 'false'
    if isinstance(value, int):
        return str(value)
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise DataError('Non-finite JSON number')
        return format(value, 'f')
    if isinstance(value, Fraction):
        with localcontext() as context:
            context.prec = 50
            return dumps(Decimal(value.numerator) / Decimal(value.denominator))
    if isinstance(value, (str, date)):
        return json.dumps(str(value), ensure_ascii=False)
    if isinstance(value, dict):
        if any(not isinstance(k, str) for k in value):
            raise DataError('JSON object keys must be strings')
        expanded = dict(value)
        for key, child in value.items():
            if isinstance(child, Fraction):
                exact = {'numerator': child.numerator, 'denominator': child.denominator}
                if key == 'exact_ratio' or key.endswith('_exact'):
                    expanded[key] = exact
                else:
                    exact_key = key + '_exact'
                    if exact_key in value and value[exact_key] != exact:
                        raise DataError('Conflicting exact-ratio metadata')
                    expanded[exact_key] = exact
        return '{' + ','.join(dumps(k) + ':' + dumps(expanded[k]) for k in sorted(expanded)) + '}'
    if isinstance(value, (set, frozenset)):
        return dumps(sorted(value))
    if isinstance(value, (list, tuple)):
        return '[' + ','.join(dumps(v) for v in value) + ']'
    raise DataError(f'Unsupported JSON type {type(value).__name__}')


def cents(value):
    if type(value) not in (Decimal, int):
        raise DataError('Money requires Decimal or integer USD')
    scaled = Fraction(value) * 100
    if scaled.denominator != 1 or scaled < 0:
        raise DataError(f'Unsupported money precision or negative amount {value}')
    return scaled.numerator


def usd(value):
    if type(value) is not int:
        raise DataError('Payable cents must be integers')
    digits = tuple(int(digit) for digit in str(abs(value)))
    return Decimal((int(value < 0), digits, -2))
