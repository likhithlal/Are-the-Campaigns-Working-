"""Offline scenario forecast from local measurements; no usage is written to the project wallet."""
import math
from decimal import Decimal as D
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from campaign_agent.batch import read, save
from campaign_agent.config import load_config
from campaign_agent.stage_policy import activate,ENVELOPES,EXTRACTION,SYNTHESIS,reservation
from campaign_agent.usage import PRICING_SOURCE


def mean(values):
    vals=list(values)
    return sum(vals,D(0))/len(vals)


def forecast(directory):
    root=Path(__file__).resolve().parents[2]
    config=activate(load_config(root))
    r=read(directory/'measurements.json')
    def cost(inputs,outputs):
        return (inputs*config.input_price_per_million+outputs*config.output_price_per_million)/D(1_000_000)
    # Four earlier creative-only fixtures cannot represent full constraint extraction.
    planned=[d['after_tokens'] for key,d in r['equivalence'].items() if d['validation']=='valid' or r['cases'][key]['status']=='conditional']
    planned.extend(d['tokens'] for d in r['additional_completed_fixtures'].values())
    if r.get('full_reviews'):
        planned=[d['tokens'] for d in r['full_reviews'].values()]
    outputs={EXTRACTION:math.ceil(mean(planned)*D('1.25')),
             SYNTHESIS:math.ceil(mean(d['authored_output_tokens'] for d in r['synthesis'].values())*D('1.25'))}
    inputs={EXTRACTION:mean(d['after']['estimated_input_tokens'] for d in r['extraction'].values()),
            SYNTHESIS:mean(d['after']['estimated_input_tokens'] for d in r['synthesis'].values())}
    expense={s:500*cost(inputs[s],outputs[s]) for s in inputs}
    smoke={}
    for key,review in r['smoke'].items():
        smoke[key]={s:cost(review[k]['estimated_input_tokens'],outputs[s]) for s,k in
                    ((EXTRACTION,'extraction'),(SYNTHESIS,'synthesis'))}
    smoke_extra=sum(sum(smoke[c].values()) for c,s in r['smoke'].items() if s['namespace']!='marketing_requests.csv')
    base=sum(expense.values())+smoke_extra
    repairs=base*D('.05')
    holds={s:reservation(config,s) for s in inputs}
    upper={s:cost(v.input_tokens,v.output_tokens) for s,v in ENVELOPES.items()}
    # No discounted inputs. Attempt cap and stage cap constrain aggregate bounds.
    max_extractions=min(2*(500+sum(s['namespace']!='marketing_requests.csv' for s in r['smoke'].values())),config.max_total_attempts)
    max_syntheses=config.max_total_attempts-max_extractions
    return {'date':'2026-12-12','pricing_source':PRICING_SOURCE,'rates_per_million':{'input':config.input_price_per_million,
        'cached_input':config.cached_input_price_per_million,'output':config.output_price_per_million},
        'mean_estimated_input':inputs,'projected_output_per_call':outputs,'complete_or_conditional_fixture_count':len(planned),
        'assumptions':['One extraction and one synthesis per scored case. Two extra sample cases. Three scored smoke cases reused if checkpoints validate.',
                       'No cached discount. All output includes reasoning. Output estimate uses 125% of mean authored length, rounded up.',
                       '5% stage repair rate at the same expected cost as an initial attempt. Repair messages are metered before dispatch.',
                       'No other provider use planned. Later provider evaluation, rework or invalidated checkpoints draw from the same wallet.',
                       'Synthesis inputs estimated from the available reviewed plans. No autonomous response lengths or success rates measured.'],
        'scored_500':expense,'smoke_by_case':smoke,'five_smoke_expected':sum(sum(v.values()) for v in smoke.values()),
        'extra_smoke_outside_scored':smoke_extra,'expected_repairs':repairs,'expected_project_total':base+repairs,
        'expected_headroom':config.max_budget_usd-base-repairs,'provider_context_holds':holds,'policy_usage_cost_per_attempt':upper,
        'five_smoke_with_repairs_expected':sum(sum(v.values()) for v in smoke.values())*D('1.05'),
        'five_smoke_no_repair_cumulative_holds':5*sum(holds.values()),'five_smoke_20_attempts_cumulative_holds':10*sum(holds.values()),
        'five_smoke_20_attempts_policy_usage_ceiling':10*sum(upper.values()),
        'normal_1004_attempts_cumulative_holds':502*sum(holds.values()),'normal_1004_policy_usage_cost':502*sum(upper.values()),
        'max_1100_attempts_policy_usage_cost':max_extractions*upper[EXTRACTION]+max_syntheses*upper[SYNTHESIS],
        'max_1100_attempts_cumulative_holds':max_extractions*holds[EXTRACTION]+max_syntheses*holds[SYNTHESIS],
        'maximum_simultaneous_hold':max(holds.values()),'configured_total_ceiling':config.max_budget_usd,
        'authorized_live_spend':0,'live_calls':0}


if __name__=='__main__':
    dest=Path(sys.argv[1]).resolve()
    if Path(__file__).resolve().parents[2]/'work/phase3'!=dest:raise ValueError('Phase 3 scratch only')
    save(dest/'cost_forecast.json',forecast(dest))
