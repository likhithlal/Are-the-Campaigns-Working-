"""Offline discovery and evidence inspection; calibration runs the test oracle harness."""
import argparse
from collections import Counter
from dataclasses import fields
from pathlib import Path
import sys
from .constraints import (
    Applicability, ConstraintEntry, ConstraintKind, Resolution, SourceSpan, field_entry,
)
from .loaders import Repository
from .metrics import cpa, net_value, secondary_percentage
from .models import DataError, Status, json_text
from .snapshots import resolve_unambiguous_stream, select_limit, select_snapshot


def source_registry(records):
    registry = {}
    for record in records:
        for field in fields(record):
            value = getattr(record, field.name)
            if field.name != 'source' and value is not None:
                key = (record.source.path, record.source.source_id, field.name)
                registry[key] = dict(record.source.raw_fields).get(field.name, str(value))
    return registry


def case_ledger(bundle):
    request = bundle['request']
    applies = Applicability(case_id=request.case_id)
    entries = []
    for field, kind, value_type, unit in [
        ('objective', ConstraintKind.OBJECTIVE, 'text', 'objective'),
        ('success_event', ConstraintKind.QUALIFYING_EVENT, 'text', 'event'),
        ('secondary_limit_pct', ConstraintKind.SECONDARY_THRESHOLD, 'decimal', 'percent'),
        ('secondary_operator', ConstraintKind.SECONDARY_THRESHOLD, 'text', 'operator'),
        ('secondary_metric', ConstraintKind.SECONDARY_THRESHOLD, 'text', 'metric'),
        ('outcome_value_usd', ConstraintKind.CONTRIBUTION, 'decimal', 'USD/outcome'),
        ('incentive_cost_usd', ConstraintKind.INCENTIVE, 'decimal', 'USD/outcome'),
    ]:
        entry = field_entry(request, field, kind, value_type, unit, applies)
        if entry:
            entries.append(entry)
    for scope in bundle['scopes']:
        target = Applicability(request.case_id, scope.scope_id)
        for field, kind, value_type, unit in [
            ('eligible', ConstraintKind.ELIGIBILITY, 'integer', 'boolean_flag'),
            ('max_spend_usd', ConstraintKind.SCOPE_CAP, 'decimal', 'USD'),
        ]:
            entry = field_entry(scope, field, kind, value_type, unit, target)
            if entry:
                entries.append(entry)
    for limit in bundle['ad_limits']:
        target = Applicability(request.case_id, limit.scope_id, limit.ad_id)
        for field, kind, value_type, unit in [
            ('max_spend_usd', ConstraintKind.AD_CAP, 'decimal', 'USD'),
            ('remaining_capacity', ConstraintKind.CAPACITY, 'integer', 'capacity_units_unresolved'),
        ]:
            entry = field_entry(limit, field, kind, value_type, unit, target)
            if entry:
                entries.append(entry)
    # Mark raw prose for review; no keyword extractor claims complete rule coverage.
    for record, field in [(request, 'question'), (bundle['brief'], 'text')] + [(r, 'reason') for r in bundle['ad_limits']]:
        quote = getattr(record, field)
        entries.append(ConstraintEntry(
            f'{record.source.source_id}.{field}.review', ConstraintKind.RAW_RULES,
            None, applies, SourceSpan(record.source.path, record.source.source_id, field, quote, 0, len(quote)),
            Resolution.UNRESOLVED, 'Raw prose retained for explicit constraint resolution in a later milestone.',
            getattr(record, 'effective_on', None), getattr(record, 'reported_on', None),
        ))
    records = [request, bundle['brief']] + bundle['scopes'] + bundle['ad_limits']
    registry = source_registry(records)
    for entry in entries:
        entry.validate(registry)
    return entries


def inspect_case(repository, request, contribution_terms=None, selectors=None):
    bundle = repository.case_records(request)
    result = {'implementation_status': 'M1 evidence and metrics only', 'records': bundle,
              'constraint_ledger': case_ledger(bundle), 'deliveries': [], 'issues': []}
    selectors = selectors or {}
    for delivery in bundle['deliveries']:
        item = {'delivery': delivery, 'metrics': {}, 'selections': {}, 'issues': []}
        selections = {}
        for name, table, stream, secondary in [
            ('outcome', 'outcome_reports', request.success_event, False),
            ('secondary', 'secondary_reports', request.secondary_metric, True),
        ]:
            records = [r for r in bundle[table] if r.delivery_id == delivery.delivery_id and
                       (r.metric if secondary else r.event) == stream]
            try:
                selector = selectors.get((delivery.delivery_id, name))
                if selector is None:
                    selector = resolve_unambiguous_stream(records, delivery.delivery_id, stream, request.as_of,
                                                          (request.case_id, request.campaign_id), secondary)
                selection = select_snapshot(records, request.as_of, selector)
                selections[name] = selection
                item['selections'][name] = selection
            except DataError as error:
                item['issues'].append(str(error))
                item['selections'][name] = {'status': 'blocked', 'reason': str(error), 'records': records}
        outcome = selections.get('outcome')
        if outcome is not None:
            report = outcome.selected
            count = report.count if report else None
            ids = (delivery.delivery_id,) + ((report.report_id,) if report else ())
            item['metrics']['cost_per_outcome'] = cpa(delivery.spend_usd, count, outcome.status, ids)
            if request.objective == 'net_value':
                if contribution_terms is None:
                    item['issues'].append('Net value blocked: resolve contribution and incentive-inclusion semantics explicitly.')
                else:
                    item['metrics']['net_value'] = net_value(delivery.spend_usd, count, contribution_terms, outcome.status, ids)
        secondary = selections.get('secondary')
        if secondary is not None:
            report = secondary.selected
            item['metrics']['secondary'] = secondary_percentage(
                report.numerator if report else None, report.denominator if report else None,
                request.secondary_operator, request.secondary_limit_pct, secondary.status,
                (report.report_id,) if report else (),
            )
        records = [r for r in bundle['ad_limits'] if r.scope_id == delivery.scope_id and r.ad_id == delivery.ad_id]
        try:
            item['limit'] = select_limit(records, request.as_of, delivery.scope_id, delivery.ad_id)
        except DataError as error:
            item['issues'].append(str(error))
        if delivery.delivery_date > request.as_of:
            item['issues'].append('Delivery date after cutoff: metrics cannot be used as current historical evidence.')
            item['metrics'] = {}
        result['issues'].extend(item['issues'])
        result['deliveries'].append(item)
    result['status'] = 'blocked' if result['issues'] else 'passed'
    result['unresolved_constraints'] = [e for e in result['constraint_ledger'] if e.resolution != Resolution.RESOLVED]
    return result


def validate_inputs(repository):
    counts = Counter(r.case_id for r in repository.requests)
    schemas = repository.db.schemas()
    return {
        'status': 'passed', 'python': sys.version.split()[0], 'dataset': str(repository.dataset),
        'request_files': dict(Counter(r.source.table for r in repository.requests)),
        'overlapping_case_ids': sorted(k for k, n in counts.items() if n > 1),
        'table_counts': {name: len(rows) for name, rows in repository.tables.items()},
        'schemas': schemas, 'brief_count': len(repository.briefs),
        'date_rule': 'Inclusive YYYY-MM-DD cutoff. Timestamped inputs rejected pending timezone resolution.',
        'issues': [],
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description='Offline Phase 3 source packs, validated planning, comparisons and row previews. Application provider calls are disabled.')
    parser.add_argument('--root', type=Path, help='Checkout root, defaults to the location of code/')
    parser.add_argument('--dataset', type=Path, help='Explicit dataset directory')
    commands = parser.add_subparsers(dest='command')
    config_command = commands.add_parser('validate-config', help='Validate local OpenAI settings without contacting any service or revealing credentials')
    config_command.add_argument('--env-file', type=Path, help='Literal env file, defaults to checkout .env')
    commands.add_parser('validate-inputs', help='Validate typed records, dates, schemas and relationships')
    inspect = commands.add_parser('inspect-case', help='Inspect raw evidence, selected/excluded snapshots, metrics and unresolved ledger')
    inspect.add_argument('--case-id', required=True)
    inspect.add_argument('--request-file', choices=['marketing_requests.csv', 'sample_marketing_requests.csv'])
    inspect.add_argument('--format', choices=['json'], default='json')
    plan = commands.add_parser('plan-case', help='Build and validate an M2 preview from a reviewed ledger')
    plan.add_argument('--case-id', required=True)
    plan.add_argument('--ledger', type=Path, required=True)
    plan.add_argument('--output', type=Path, required=True)
    inventory = commands.add_parser('inventory-creative', help='Inventory local catalog assets and optionally extract baseline viewing artifacts')
    inventory.add_argument('--report-dir', type=Path, default=Path('work/m3'))
    inventory.add_argument('--extract-baseline', action='store_true')
    inventory.add_argument('--extract-segments', action='store_true', help='Extract deduplicated table-referenced original-video windows without claiming they were viewed')
    creative = commands.add_parser('inspect-creative', help='Inspect cached factual creative evidence with explicit viewing coverage')
    creative.add_argument('--ad-id', required=True)
    creative.add_argument('--windows-ms', nargs='+', default=[])
    creative.add_argument('--case-id', help='Attach separate scope and cutoff-filtered video-segment evidence')
    creative.add_argument('--output', type=Path, required=True)
    creative.add_argument('--regenerate', action='store_true', help='Use optional media decoders to regenerate viewing artifacts')
    source_pack = commands.add_parser('build-source-pack', help='Build complete cutoff-visible sources without provider calls')
    source_pack.add_argument('--case-id', required=True)
    source_pack.add_argument('--output', type=Path, required=True)
    extraction = commands.add_parser('extract-ledger', help='Extract constraints through guarded strict Responses API; live execution disabled in M4A')
    extraction.add_argument('--case-id', required=True)
    extraction.add_argument('--config', type=Path)
    extraction.add_argument('--vocabulary',type=Path)
    extraction.add_argument('--execute',action='store_true')
    extraction.add_argument('--output', type=Path, required=True)
    coverage = commands.add_parser('audit-coverage', help='Account for every scored request without model calls')
    coverage.add_argument('--all', action='store_true', required=True)
    coverage.add_argument('--report-dir', type=Path, required=True)
    coverage.add_argument('--ledger-dir', type=Path)
    coverage.add_argument('--vocabulary',type=Path,help='Optional local hash-verified o200k_base token vocabulary')
    preview = commands.add_parser('preview-row', help='Assemble and independently validate one offline editorial selection')
    preview.add_argument('--case-id',required=True)
    preview.add_argument('--ledger',type=Path,required=True)
    preview.add_argument('--selection',type=Path,required=True)
    preview.add_argument('--conditional-ledger',type=Path)
    preview.add_argument('--output',type=Path,required=True)
    plan.add_argument('--conditional-ledger', type=Path, help='Separate reviewed conditional authority; never generated by extraction')
    smoke=commands.add_parser('phase3-smoke',help='Run only the five approved cases under the cumulative USD 5 limit')
    smoke.add_argument('--vocabulary',type=Path,required=True)
    smoke.add_argument('--execute',action='store_true',required=True)
    batch=commands.add_parser('phase3-batch',help='Prepare checkpoints or execute an explicitly selected batch under the project guard')
    batch.add_argument('--state-dir',type=Path,required=True)
    batch.add_argument('--vocabulary',type=Path)
    batch.add_argument('--stop-on-block',action='store_true')
    batch.add_argument('--conditional-ledger',type=Path)
    selection=batch.add_mutually_exclusive_group()
    selection.add_argument('--case-ids',nargs='+')
    selection.add_argument('--all',action='store_true')
    mode=batch.add_mutually_exclusive_group(required=True)
    mode.add_argument('--dry-run',action='store_true')
    mode.add_argument('--execute',action='store_true')
    final=commands.add_parser('final-run',help='Resume the authorized scored run and publish when complete')
    final.add_argument('--vocabulary',type=Path)
    final.add_argument('--case-ids',nargs='+')
    final.add_argument('--publish',action='store_true')
    if not argv and len(sys.argv) == 1:
        parser.print_help()
        return 0
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help()
        return 0
    try:
        if args.command == 'validate-config':
            from .config import load_config
            from .exact_json import dumps
            config = load_config(args.root, args.env_file)
            sys.stdout.write(dumps(config.public_summary())+'\n')
            return 0
        repository = Repository(args.root, args.dataset)
        if args.command=='final-run':
            from .full_run import invocation
            from .batch import Batch,scored_ids
            from .exact_json import dumps
            ids=args.case_ids or scored_ids(repository)
            vocabulary=args.vocabulary or repository.root/'code/resources/o200k_base.tiktoken'
            with invocation(repository,vocabulary) as (config,adapter,directory):
                authority=repository.root/'work/phase3/capacity_authority.json'
                runner=Batch(repository,config,directory,adapter,authority)
                manifest=runner.run(ids,execute=True,explicit=True)
                if args.publish:runner.publish(config.output_path)
            from collections import Counter
            print(dumps({'statuses':dict(Counter(v['status'] for v in manifest['cases'].values())),
                         'published':bool(args.publish)}))
            return 0 if all(manifest['cases'][i]['status'] in ('passed','conditional') for i in ids) else 1
        if args.command=='phase3-smoke':
            from .smoke import execute
            from .exact_json import dumps
            statuses=execute(repository,args.vocabulary)
            print(dumps(statuses))
            return int(any(status not in ('passed','conditional') for status in statuses.values()))
        if args.command=='phase3-batch':
            from collections import Counter
            from .batch import Batch,scored_ids
            from .config import load_config
            from .stage_policy import activate
            from .providers.openai_responses import OpenAIResponsesAdapter,require_live_execution
            from .exact_json import dumps
            config=activate(load_config(repository.root))
            adapter=None
            if args.execute:
                require_live_execution(config,True)
                adapter=OpenAIResponsesAdapter(config,vocabulary=args.vocabulary)
            ids=scored_ids(repository) if args.all else args.case_ids or []
            manifest=Batch(repository,config,args.state_dir,adapter,args.conditional_ledger).run(ids,execute=args.execute,explicit=args.execute,stop_on_block=args.stop_on_block)
            counts=Counter(row['status'] for row in manifest['cases'].values())
            print(dumps({'scored_count':len(manifest['scored_ids']),'statuses':dict(counts),'mode':'manifest only' if args.dry_run else 'execution'}))
            return int(args.execute and any(manifest['cases'][i]['status']!='passed' for i in ids))
        if args.command == 'preview-row':
            from .row_validation import row_context, validate_row
            from .output_rows import assemble, write_previews
            from .ledger_validation import strict_loads
            from .synthesis import synthesis_material
            from .exact_json import dumps
            request=repository.request(args.case_id)
            plan,pack,catalog=row_context(repository,request,args.ledger,args.conditional_ledger)
            selected=strict_loads(args.selection.read_text())
            row=assemble(request,plan,catalog,selected,synthesis_material(repository.root)[1])
            verdict=validate_row(row,repository,request,args.ledger,selected,args.conditional_ledger)
            if verdict['status']!='failed':write_previews(args.output,[row],repository.root)
            print(dumps(verdict))
            return int(verdict['status']!='passed')
        if args.command == 'build-source-pack':
            from .source_packs import SourcePackBuilder, safe_output
            from .exact_json import dumps
            result=SourcePackBuilder(repository).build(repository.request(args.case_id))
            safe_output(args.output,repository).write_text(dumps(result)+'\n',encoding='utf-8')
            sys.stdout.write(dumps({'case_id':result['case_id'],'source_pack_hash':result['pack_hash'],'source_count':len(result['sources']),'provider_requests':0})+'\n')
            return 0
        elif args.command == 'extract-ledger':
            from .config import load_config
            from .source_packs import SourcePackBuilder,safe_output
            from .ledger_extraction import extract_ledger
            from .exact_json import dumps
            from .stage_policy import activate
            from .providers.openai_responses import OpenAIResponsesAdapter,require_live_execution
            config=activate(load_config(repository.root,args.config))
            require_live_execution(config,args.execute)
            adapter=OpenAIResponsesAdapter(config,vocabulary=args.vocabulary)
            pack=SourcePackBuilder(repository).build(repository.request(args.case_id))
            document,report=extract_ledger(repository,pack,config,adapter=adapter,explicit_final_run=args.execute)
            if document is not None:safe_output(args.output,repository).write_text(dumps(document)+'\n',encoding='utf-8')
            sys.stdout.write(dumps(report)+'\n')
            return 0 if report['status']=='valid' else 1
        elif args.command == 'audit-coverage':
            from .coverage import audit_coverage
            from .exact_json import dumps
            result=audit_coverage(repository,args.report_dir,args.ledger_dir,args.vocabulary)
            sys.stdout.write(dumps({'total':result['total'],'primary_status_counts':result['primary_status_counts'],'actual_provider_requests':0})+'\n')
            return 0 if result['total']==500 else 1
        elif args.command == 'validate-inputs':
            result = validate_inputs(repository)
        elif args.command == 'inspect-case':
            result = inspect_case(repository, repository.request(args.case_id, args.request_file))
        elif args.command == 'inventory-creative':
            from .creative_inspection import inventory_creative, prepare_viewing_artifacts, prepare_segment_artifacts
            from .exact_json import dumps
            if args.extract_baseline or args.extract_segments:
                result = inventory_creative(repository, args.report_dir)
            else:
                from .creative_assets import cached_inventory
                from .source_packs import safe_output
                result=cached_inventory(repository.tables['ads'],repository.dataset,repository.root/'code/resources/creative_asset_inventory.json')
                safe_output(args.report_dir/'inventory.json',repository).write_text(dumps(result)+'\n',encoding='utf-8')
            if args.extract_baseline:
                prepare_viewing_artifacts(result, args.report_dir)
            if args.extract_segments:
                prepare_segment_artifacts(repository, result, args.report_dir)
            sys.stdout.write(dumps(result) + '\n')
            return 1 if result['missing_references'] or result['unsafe_references'] or result['counts']['decode_failures'] else 0
        elif args.command == 'inspect-creative':
            from .creative_inspection import inspect_creative
            from .exact_json import dumps
            output = args.output.resolve()
            code_root = repository.root/'code'
            if repository.dataset == output or repository.dataset in output.parents or code_root in output.parents or output.name == 'output.csv':
                raise DataError('Creative reports must be outside supplied inputs and code/')
            windows = []
            for value in args.windows_ms:
                parts = value.split(':')
                if len(parts) != 2:
                    raise DataError('Expected start:end in original milliseconds')
                start, end = map(int, parts)
                if not 0 <= start < end:
                    raise DataError('Window must be nonnegative and increasing')
                windows.append((start,end))
            if args.regenerate:
                result = inspect_creative(repository, args.ad_id, output.parent, windows, args.case_id)
            else:
                from .creative_inspection import inspect_cached_creative
                result = inspect_cached_creative(repository,args.ad_id,windows,args.case_id)
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(dumps(result)+'\n', encoding='utf-8')
            sys.stdout.write(dumps(result)+'\n')
            return 1 if any(a['state'] in {'missing_asset','failed_extraction'} for a in result['ordered_assets']) else 0
        elif args.command == 'plan-case':
            from .planning import plan_case
            from .exact_json import dumps
            output = args.output.resolve()
            if repository.dataset == output or repository.dataset in output.parents or output.name == 'output.csv':
                raise DataError('Preview output must be outside dataset/ and cannot be output.csv')
            result = plan_case(repository, repository.request(args.case_id), args.ledger, args.conditional_ledger)
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(dumps(result) + '\n', encoding='utf-8')
            sys.stdout.write(dumps(result) + '\n')
            return 0 if result['status'] == 'optimal' else 1
        sys.stdout.write(json_text(result))
        return 1 if result.get('status') in {'failed', 'blocked'} else 0
    except (DataError, OSError, KeyError, TypeError, ValueError) as error:
        sys.stderr.write(json_text({'status': 'blocked', 'error': str(error)}))
        return 2
