"""Read-only provider usage report from the preserved project wallet."""
import argparse
import json
import sqlite3
from collections import defaultdict
from decimal import Decimal
from pathlib import Path


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--root',type=Path,default=Path(__file__).resolve().parents[2])
    args=parser.parse_args()
    root=args.root.resolve()
    wallet=root/'work/final_run/api_budget.sqlite'
    with sqlite3.connect(wallet.resolve().as_uri()+'?mode=ro',uri=True) as db:
        rows=db.execute('SELECT case_id,stage,authorization_scope,accounting_status,reserved_usd,reported_cost_usd,usage_json FROM api_attempts ORDER BY attempt_id').fetchall()
    groups=defaultdict(lambda:dict(calls=0,input=0,output=0,cached=0,known=0,cost=Decimal(0)))
    unsettled=[]
    for case,stage,scope,status,reserved,cost,usage in rows:
        key=scope or 'historical'
        item=groups[key];item['calls']+=1
        if cost is not None:item['cost']+=Decimal(cost)
        if status!='reported':unsettled.append((case,stage,status,reserved))
        if usage:
            u=json.loads(usage)
            if isinstance(u.get('input_tokens'),int) and isinstance(u.get('output_tokens'),int):
                item['known']+=1;item['input']+=u['input_tokens'];item['output']+=u['output_tokens']
                cached=(u.get('input_tokens_details') or {}).get('cached_tokens')
                if isinstance(cached,int):item['cached']+=cached
    total=sum((x['cost'] for x in groups.values()),Decimal(0))
    reserved=sum((Decimal(x[3]) for x in unsettled),Decimal(0))
    final=groups['scored-full-run']
    manifest_path=root/'work/final_run/manifest.json'
    completed=0
    if manifest_path.exists():
        manifest=json.loads(manifest_path.read_text(encoding='utf-8'))
        completed=sum(item.get('status') in ('passed','conditional') for item in manifest['cases'].values()
                      if item.get('namespace')=='marketing_requests.csv')
    heading='Final scored run API usage' if completed==500 else 'Incomplete scored run API usage'
    content=['# '+heading,'',f'The scored run completed {completed} of 500 requests.','',
      'Provider: OpenAI Responses API. Model: `gpt-5.4-mini-2026-03-17`. Reasoning effort: none; service tier: default.',
      'Usage and settled cost come from the project wallet. Cached input is included in input tokens. Unknown response usage is not imputed.',
      'Pricing provenance: https://developers.openai.com/api/docs/models/gpt-5.4-mini . Configured USD per million tokens: input 0.75, cached input 0.075, output 4.50.',
      '', '| Scope | Calls | Known usage | Input | Cached input | Output | Settled USD |',
      '| --- | ---: | ---: | ---: | ---: | ---: | ---: |']
    for scope,item in sorted(groups.items()):
        content.append(f"| {scope} | {item['calls']} | {item['known']} | {item['input']} | {item['cached']} | {item['output']} | {item['cost']:.8f} |")
    known_tokens=final['input']+final['output']
    content += ['',f"Reported scored tokens total {known_tokens:,}, averaging {known_tokens/500:,.2f} per request ({final['input']/500:,.2f} input and {final['output']/500:,.2f} output).",
                f"All project scopes together recorded {sum(v['calls'] for v in groups.values()):,} attempts and {sum(v['input']+v['output'] for v in groups.values()):,} known tokens.",
                f"New scored-run calls: {final['calls']}; settled spending: USD {final['cost']:.8f}.",
                f"Scored-run per-request average across the 500 scored IDs: {Decimal(final['calls'])/500:.3f} calls, USD {final['cost']/500:.8f} settled cost.",
                f'Cumulative settled project spending: USD {total:.8f}.',
                f'Conservative outstanding reservation: USD {reserved:.8f}.',
                f'Available within USD 20 ceiling after settled spend and holds: USD {Decimal(20)-total-reserved:.8f}.',
                'Historical smoke and saved-response reuse are shown separately above; reused responses are not new calls.',
                'Coding-assistant usage is separate and is not represented in this API wallet.','']
    if unsettled:
        content+=['## Unsettled attempts','']
        for case,stage,status,amount in unsettled:
            content.append(f'- {case} / {stage}: {status}; full reservation USD {amount} remains counted conservatively.')
        content.append('')
    report=root/'code/evaluation/usage_report.md'
    report.write_text('\n'.join(content),encoding='utf-8')
    print(f'settled_usd={total:.8f} held_usd={reserved:.8f} calls={len(rows)}')


if __name__=='__main__':main()
