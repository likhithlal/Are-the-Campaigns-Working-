"""Independent source-backed evaluation of the scored CSV."""
import argparse
import csv
from decimal import Decimal
import json
import sys
from collections import Counter
from pathlib import Path

CODE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CODE))
from campaign_agent.batch import scored_ids
from campaign_agent.checkpoint_io import read
from campaign_agent.exact_json import cents
from campaign_agent.ledger_validation import strict_loads
from campaign_agent.loaders import Repository
from campaign_agent.output_rows import HEADER
from campaign_agent.row_validation import validate_row


def evaluate(root, csv_path, run_dir):
    repo = Repository(root)
    ids = scored_ids(repo)
    with csv_path.open(encoding='utf-8', newline='') as stream:
        reader = csv.DictReader(stream)
        header = tuple(reader.fieldnames or ())
        rows = list(reader)
    duplicates = [key for key, n in Counter(r.get('case_id') for r in rows).items() if n > 1]
    by_id = {r.get('case_id'): r for r in rows}
    global_issues = []
    if header != HEADER: global_issues.append('Header differs from the published eight columns')
    if len(rows) != 500: global_issues.append(f'Expected 500 data records; found {len(rows)}')
    if duplicates: global_issues.append(f'Duplicate IDs: {len(duplicates)}')
    if set(by_id) != set(ids): global_issues.append('Scored ID coverage differs from marketing_requests.csv')
    verdicts = []
    for cid in ids:
        row = by_id.get(cid)
        evidence, reasoning, decision = 'fail', 'not established', 'fail'
        reasons = []
        if row is None:
            reasons.append('Missing scored row')
        else:
            try:
                for key in HEADER:
                    if key.endswith('_json'):
                        value = strict_loads(row[key])
                        if not isinstance(value, list) or any(not isinstance(item, dict) for item in value):
                            raise ValueError(key + ' must contain an array of objects')
                request = repo.request(cid, 'marketing_requests.csv')
                allocations = strict_loads(row['allocations_json'])
                if sum(cents(a['allocation_usd']) for a in allocations) + cents(Decimal(row['unallocated_budget_usd'])) != cents(request.budget_usd):
                    raise ValueError('Budget does not reconcile')
                ledger = run_dir/'cases'/cid/'extraction.json'
                selection = run_dir/'cases'/cid/'synthesis.json'
                if not ledger.is_file() or not selection.is_file():
                    raise ValueError('Source-backed extraction or synthesis checkpoint missing')
                authority = root/'work/phase3/capacity_authority.json' if cid == 'case_01' else None
                check = validate_row(row, repo, request, ledger, read(selection), authority)
                if check['status'] == 'failed':
                    reasons.extend(check['violations'])
                else:
                    evidence = 'pass'
                    reasoning = 'qualified: semantic claims are checked through cited compiled decisions; unperformed human review is not certified'
                    qualified=check['status']=='conditional' or check.get('optimality')=='qualified'
                    decision='qualified' if qualified else 'pass'
                    metrics=strict_loads(row['decision_metrics_json'])
                    comparisons=strict_loads(row['comparisons_json'])
                    reasons.append(f"{request.objective} with {len(metrics)} metric records and {len(comparisons)} comparisons. "
                                   f"{len(allocations)} placements funded, USD {row['unallocated_budget_usd']} left.")
                    if check.get('optimality')=='qualified':
                        reasons.append('Qualified use of available evidence. See the row for withheld options or relative test timing.')
                    if check['status'] == 'conditional': reasons.append('Conditional feasibility or capacity')
                    reasons.append('Recomputed source selections, metrics, gates, allocation and row contract')
            except (ValueError, KeyError, TypeError, OSError) as exc:
                reasons.append(str(exc))
        verdicts.append((cid, evidence, reasoning, decision, reasons))
    return global_issues, verdicts


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--root', type=Path, default=CODE.parent)
    parser.add_argument('--csv', type=Path)
    parser.add_argument('--run-dir', type=Path)
    parser.add_argument('--report', type=Path)
    args = parser.parse_args()
    root = args.root.resolve()
    csv_path = args.csv or root/'output.csv'
    run_dir = args.run_dir or root/'work/final_run'
    report = args.report or root/'code/evaluation/evaluation.md'
    issues, verdicts = evaluate(root, csv_path, run_dir)
    counts = Counter(v[3] for v in verdicts)
    lines = ['# Final scored evaluation', '', f"Rows reviewed: {len(verdicts)}. Decision pass: {counts['pass']}; qualified: {counts['qualified']}; fail: {counts['fail']}.",
             'Evidence is reselected from the supplied inputs by cutoff; planning and row checks are recomputed from the saved source-backed ledger. Semantic statements beyond these deterministic checks remain qualified.', '']
    if issues: lines += ['## Global contract issues', ''] + ['- '+item for item in issues] + ['']
    lines += ['## Case verdicts', '']
    for cid, evidence, reasoning, decision, reasons in verdicts:
        lines += [f'### {cid}', '', f'Evidence: {evidence}. Reasoning: {reasoning}. Decision: {decision}.',
                  'Checks: ' + '; '.join(reasons) + '.', '']
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text('\n'.join(lines), encoding='utf-8')
    print(json.dumps({'rows':len(verdicts), 'global_issues':issues, 'decision':dict(counts)}))
    return int(bool(issues) or counts['fail']>0)


if __name__ == '__main__':
    raise SystemExit(main())
