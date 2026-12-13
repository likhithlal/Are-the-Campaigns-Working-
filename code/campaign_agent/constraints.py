"""Span-verifiable ledger schema. Free-text rule extraction is intentionally unresolved."""
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum
import re
from .models import DataError, decimal_value

NUMBER_WORD_VALUES={word:Decimal(i) for i,word in enumerate(('zero','one','two','three','four','five','six','seven','eight','nine','ten','eleven','twelve','thirteen','fourteen','fifteen','sixteen','seventeen','eighteen','nineteen','twenty'))}

def source_numbers(text):
    result={decimal_value(n.replace(',','')) for n in re.findall(r'(?<![\w.])-?\d+(?:,\d{3})*(?:\.\d+)?(?!\w|\.\d)',text)}
    result.update(NUMBER_WORD_VALUES[w.casefold()] for w in re.findall(r'\b[A-Za-z]+\b',text) if w.casefold() in NUMBER_WORD_VALUES)
    return result


class ConstraintKind(StrEnum):
    RAW_RULES = 'raw_rules'
    OBJECTIVE = 'objective'
    QUALIFYING_EVENT = 'qualifying_event'
    MEASUREMENT_DEFINITION = 'measurement_definition'
    CONTRIBUTION = 'signed_contribution'
    INCENTIVE = 'incentive'
    INCENTIVE_INCLUDED = 'incentive_already_included'
    SCOPE_CAP = 'scope_cap'
    AD_CAP = 'ad_cap'
    SHARED_CAP = 'shared_cap'
    CAPACITY = 'capacity'
    MINIMUM_EVIDENCE = 'minimum_evidence'
    SECONDARY_THRESHOLD = 'secondary_threshold'
    SECONDARY_WINDOW = 'secondary_window'
    AGGREGATION_LEVEL = 'aggregation_level'
    RESERVATION = 'reservation'
    BUNDLE = 'bundle'
    ELIGIBILITY = 'eligibility'
    CREATIVE_APPROVAL = 'creative_approval'
    CROP = 'crop'
    PRODUCTION_LOCK = 'production_lock'
    REFERENCE_COHORT = 'reference_cohort'
    TEST_PRICE = 'future_test_price'
    TEST_SAMPLE = 'future_test_sample'
    TEST_AVAILABILITY = 'future_test_availability'
    TEST_THROUGHPUT = 'future_test_throughput'
    TEST_FEE = 'future_test_fee'
    TEST_DEADLINE = 'future_test_deadline'
    OUTCOME_STAGE = 'outcome_stage'
    ATTRIBUTION_WINDOW = 'attribution_window'
    BOUNDED_AUDIT = 'bounded_audit'
    TEST_DESIGN = 'future_test_design'
    COMPARISON_DESIGN = 'comparison_design'


class Resolution(StrEnum):
    RESOLVED = 'resolved'
    UNRESOLVED = 'unresolved'
    CONFLICTING = 'conflicting'


@dataclass(frozen=True)
class TypedValue:
    type: str  # decimal, integer, text, boolean, date, object, array
    data: Decimal | int | str | bool | date | dict[str, 'TypedValue'] | tuple['TypedValue', ...] | None
    unit: str

    def numbers(self):
        expected = {'decimal': Decimal, 'integer': int, 'text': str, 'boolean': bool, 'null':type(None),
                    'date': date, 'object': dict, 'array': tuple}
        if self.type not in expected or type(self.data) is not expected[self.type]:
            raise DataError(f'Ledger value type mismatch {self.type}: {self.data!r}')
        if not self.unit:
            raise DataError('Ledger value requires an explicit unit')
        if self.type in {'decimal', 'integer'}:
            return [decimal_value(self.data)]
        if self.type == 'object':
            if any(not isinstance(k, str) for k in self.data):
                raise DataError('Ledger object keys must be strings')
            return [n for child in self.data.values() for n in child.numbers()]
        if self.type == 'array':
            return [n for child in self.data for n in child.numbers()]
        return []


@dataclass(frozen=True)
class SourceSpan:
    path: str
    source_id: str
    field: str
    quote: str
    start: int  # Python Unicode code-point offsets, inclusive
    end: int    # exclusive

    def validate(self, sources):
        key = (self.path, self.source_id, self.field)
        if key not in sources:
            raise DataError(f'{self.source_id}.{self.field}: missing original source')
        text = sources[key]
        if not 0 <= self.start < self.end <= len(text) or text[self.start:self.end] != self.quote:
            raise DataError(f'{self.source_id}.{self.field}: source span mismatch')


@dataclass(frozen=True)
class Applicability:
    case_id: str | None = None
    scope_id: str | None = None
    ad_id: str | None = None
    group_id: str | None = None


@dataclass(frozen=True)
class ConstraintEntry:
    entry_id: str
    kind: ConstraintKind
    value: TypedValue | None
    applies_to: Applicability
    source: SourceSpan
    resolution: Resolution
    explanation: str
    effective_on: date | None = None
    published_on: date | None = None
    sources: tuple[SourceSpan, ...] = ()
    binding_key: str | None = None
    conflicts: tuple[str, ...] = ()
    extraction_provenance: dict | None = None

    def validate(self, sources):
        if not isinstance(self.kind, ConstraintKind) or not isinstance(self.resolution, Resolution):
            raise DataError(f'{self.entry_id}: invalid kind/resolution')
        if not any((self.applies_to.case_id, self.applies_to.scope_id, self.applies_to.ad_id, self.applies_to.group_id)):
            raise DataError(f'{self.entry_id}: applicability is required')
        self.source.validate(sources)
        for span in self.sources:
            span.validate(sources)
        for field, value in [('effective_on', self.effective_on), ('reported_on', self.published_on)]:
            if value is not None:
                applicable=self.sources or (self.source,)
                if not any(sources.get((span.path,span.source_id,field))==str(value) or str(value) in span.quote for span in applicable):
                    raise DataError(f'{self.entry_id}: {field} differs from cited source')
        if self.resolution == Resolution.RESOLVED and self.value is None:
            raise DataError(f'{self.entry_id}: resolved entry has no value')
        if not self.explanation:
            raise DataError(f'{self.entry_id}: resolution explanation required')
        if self.value is not None:
            cited = source_numbers('\n'.join(s.quote for s in (self.sources or (self.source,))))
            for number in self.value.numbers():
                if number not in cited:
                    raise DataError(f'{self.entry_id}: numeric value {number} missing from cited span')
            if self.value.type == 'date' and not any(self.value.data.isoformat() in s.quote for s in (self.sources or (self.source,))):
                raise DataError(f'{self.entry_id}: date missing from source span')


def field_entry(record, field, kind, value_type, unit, applies_to, resolution=Resolution.RESOLVED):
    """Only structured fields are extracted in M1. Preserve raw free text separately."""
    raw = getattr(record, field)
    if raw is None:
        return None
    quote = dict(record.source.raw_fields).get(field, str(raw))
    span = SourceSpan(record.source.path, record.source.source_id, field, quote, 0, len(quote))
    return ConstraintEntry(
        f'{record.source.source_id}.{field}', kind, TypedValue(value_type, raw, unit),
        applies_to, span, resolution, 'Direct structured source field.',
        getattr(record, 'effective_on', None), getattr(record, 'reported_on', None),
    )


@dataclass(frozen=True)
class ReviewedFact:
    value: object
    sources: tuple[SourceSpan, ...]
    reason: str
    resolution: Resolution = Resolution.RESOLVED

    def validate(self, registry):
        if self.resolution != Resolution.RESOLVED or not self.sources or not self.reason:
            raise DataError('Unresolved or unsourced reviewed fact')
        for span in self.sources:
            span.validate(registry)
        literals = set()
        for span in self.sources:
            literals.update(source_numbers(span.quote))
        def visit(value, field=None):
            if type(value) in (int, Decimal):
                if decimal_value(value) not in literals:
                    raise DataError(f'Reviewed number {value} missing from cited source spans')
            elif isinstance(value, dict):
                for key, child in value.items():
                    visit(child, key)
            elif isinstance(value, (tuple, list)):
                for child in value:
                    visit(child, field)
            elif isinstance(value, str) and field not in {'delivery_ids', 'compatibility_key', 'option_id', 'arm_id', 'group_id'} and re.fullmatch(r'-?\d+(?:\.\d+)?', value):
                raise DataError('Reviewed numeric values must be JSON numbers, not strings')
            elif isinstance(value, str) and (re.fullmatch(r'\d{4}-\d{2}-\d{2}', value) or re.fullmatch(r'(?:ad|scope|delivery|campaign)_\d+', value)):
                if not any(value in span.quote for span in self.sources):
                    raise DataError(f'Reviewed identifier/date {value} missing from source spans')
            elif value is not None and type(value) not in (str, bool):
                raise DataError(f'Unsupported reviewed value {type(value).__name__}')
        visit(self.value)
        return self.value

    @property
    def evidence_ids(self):
        return tuple(sorted({s.source_id for s in self.sources}))


def read_reviewed_ledger(path, repository, request, conditional_facts=None):
    import json
    from pathlib import Path
    from .cli import source_registry
    records = repository.requests + list(repository.briefs.values())
    records += [r for rows in repository.tables.values() for r in rows]
    registry = source_registry(records)
    for name in ('problem_statement.md',):
        file = repository.root / name
        registry[(str(file), name, 'text')] = file.read_text(encoding='utf-8')
    document = json.loads(Path(path).read_text(encoding='utf-8'), parse_float=Decimal)
    if document.get('ledger_version')=='extracted-ledger-v1':
        from .ledger_validation import read_extracted_ledger
        return read_extracted_ledger(path,repository,request,conditional_facts)
    if any(any(s['source_id'].startswith('observation_') for s in f['sources']) for f in document['facts'].values()):
        from .source_packs import SourcePackBuilder, pack_registry
        for (path,identifier,field),value in pack_registry(SourcePackBuilder(repository).build(request)).items():
            if identifier.startswith('observation_'):
                registry[(str((repository.root/path).resolve()),identifier,field)]=value
    if document['case_id'] != request.case_id:
        raise DataError('Ledger case ownership mismatch')
    for extra in document.get('supplemental_sources', []):
        source_path = (repository.root / extra['path']).resolve()
        allowed = (repository.root / 'work' / 'm2').resolve()
        if allowed not in source_path.parents or source_path.suffix != '.txt' or extra['field'] != 'text':
            raise DataError('Supplemental reviewed sources must be text files under work/m2')
        registry[(str(source_path), extra['source_id'], 'text')] = source_path.read_text(encoding='utf-8')
    facts = {}
    for key, raw in document['facts'].items():
        sources = []
        for span in raw['sources']:
            span = dict(span)
            span['path'] = str((repository.root / span['path']).resolve())
            sources.append(SourceSpan(**span))
        fact = ReviewedFact(raw['value'], tuple(sources), raw['reason'], Resolution(raw['resolution']))
        fact.validate(registry)
        facts[key] = fact
    validate_reviewed_facts(facts, registry, request.as_of)
    return facts, registry


def validate_reviewed_facts(facts, registry, cutoff):
    for key, fact in facts.items():
        fact.validate(registry)
        for source in fact.sources:
            published = registry.get((source.path, source.source_id, 'reported_on'))
            if published and date.fromisoformat(published) > cutoff:
                raise DataError(f'{source.source_id}: reviewed fact cites a future publication')
            effective = registry.get((source.path, source.source_id, 'effective_on'))
            if effective and date.fromisoformat(effective) > cutoff and not key.startswith('shared:'):
                test_start = fact.value.get('start_date') if key == 'test' and isinstance(fact.value, dict) else None
                if test_start is None or test_start < effective:
                    raise DataError(f'{source.source_id}: active reviewed rule cites a future-effective authority')
