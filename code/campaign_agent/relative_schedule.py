"""Review signed same-month test windows without synthesizing calendar years."""
import re
from decimal import Decimal
from .models import DataError


def signed_schedule(e):
    if 'test_date_year_unspecified' not in e['hazards'] or len(e['active_limits'])!=1:return
    sid=e['active_limits'][0]
    text=e['records'][sid]['fields']['reason'] or ''
    q=e['records'][e['case_id']]['fields']['question']
    if 'The start date is day zero.' not in text:return
    months='January February March April May June July August September October November December'.split()
    dates=re.findall(r'\b('+'|'.join(months)+r') (\d{1,2})\b',q)
    if len(dates)!=1:return
    month,deadline=dates[0]
    start=re.search(r'(?:test slot is |Start )'+month+r' (\d{1,2})\b',text)
    iso=re.search(r'clearance for the new overlay begins (\d{4}-(\d{2})-(\d{2}))\.',text)
    if iso and int(iso[2])!=months.index(month)+1:return
    if not start and not iso:return
    first=int(start[1] if start else iso[3])
    if first>int(deadline):return
    atoms={k:a for k,a in e['quantities'].items() if a['source']['source_id']==sid and a['source']['field']=='reason'}
    def keys(role):
        return [k for k,a in atoms.items() if a.get('role')==role]
    prices=[k for k,a in atoms.items() if a['unit']=='USD']
    required,available,daily,delay=map(keys,['required_sample','available_sample','daily_throughput','review_days'])
    if len(delay)!=1 or len(required)!=len(available) or len(required)!=len(daily):return
    fees=[];floor=False
    if 'slots are mutually exclusive' in text:
        if len(required)!=2 or len(prices)!=2 or not re.search(r'Standard costs \$\d+ total.*Accelerated costs \$\d+ total',text):return
        labels=['Standard','Accelerated']
        change='Open with a first line addressed to platform engineering leads. Keep the same general PDF and CTA.'
        if 'platform engineering' not in q:change='Change only the first line to introduce the general guide. Keep the PDF and CTA.'
    elif 'media floor' in text and 'for each arm' in text and 'setup is' in text and 'once' in text:
        if len(required)!=1 or len(prices)!=2 or 'model' not in q:return
        labels=['Media floor'];floor=True
        fees=[dict(fee_id='setup',amount_usd=prices[1],charge_basis='once',applies_to=['comparison'])]
        change='Move the eligible model check to the opening before the kit request.'
    elif 'per arm with no setup charge' in text and 'poster' in q:
        if len(required)!=1 or len(prices)!=1:return
        labels=['Overlay'];floor=True
        change='Show the participating poster instructions earlier in the booth cut.'
    else:return
    slots=[]
    for i,label in enumerate(labels):
        need,cap,rate,review=[int(atoms[k]['value']) for k in [required[i],available[i],daily[i],delay[0]]]
        if min(rate,need)<=0:return
        days=(need+rate-1)//rate
        price=atoms[prices[i]]['value']
        total=price if len(labels)>1 else 2*price+sum(atoms[f['amount_usd']]['value'] for f in fees)
        slots.append(dict(slot=label,required_per_arm=need,available_per_arm=cap,daily_per_arm=rate,
            delivery_days=days,review_days=review,elapsed_days=days+review,
            fits_same_month_window=first+days+review<=int(deadline),sample_sufficient=need<=cap,
            quoted_cost_usd=total,price_is_floor=floor))
    index=min(range(len(slots)),key=lambda i:(not slots[i]['fits_same_month_window'],not slots[i]['sample_sufficient'],-slots[i]['required_per_arm']))
    arms=[dict(arm_id=a,media_price_usd=prices[0] if len(labels)==1 else None,
               pricing_basis='flat' if len(labels)==1 else None,required_sample=required[index],
               available_sample=available[index],daily_throughput=daily[index],sample_unit='people') for a in ('control','challenger')]
    terms=dict(arms=arms,fees=fees,price_schedule_complete=not floor and len(labels)==1,
        throughput_mode='independent_parallel',shared_daily_throughput=None,
        start_date=iso[1] if iso else None,review_days=delay[0],result_deadline=None)
    return dict(terms=terms,slots=slots,index=index,change=change,source=sid,
                start=iso[1] if iso else month+' '+str(first),deadline=month+' '+deadline)


def qualify(plan,pack):
    if not plan.get('test_feasibility'):return
    from .evidence_construction import construct
    schedule=signed_schedule(construct(pack))
    if not schedule:return
    test=plan['test_feasibility']
    for slot in schedule['slots']:
        slot['fits_quoted_budget']=slot['quoted_cost_usd']<=test['available_for_test_usd']
    chosen=schedule['slots'][schedule['index']]
    if chosen['delivery_days']!=test['delivery_days'] or chosen['sample_sufficient']!=test['sample_sufficient']:
        raise DataError('Conflicting schedule operands')
    if len(schedule['slots'])>1:
        test.update(estimated_cost_usd=chosen['quoted_cost_usd'],minimum_known_cost_usd=chosen['quoted_cost_usd'],
                    fits_budget=chosen['fits_quoted_budget'])
    test.update(quoted_slots=schedule['slots'],evaluated_slot=chosen['slot'],start_as_written=schedule['start'],
                deadline_as_written=schedule['deadline'],fits_deadline=None)
    test['issues'].append('Calendar year missing. Relative deadline checks assume the same month and year.')
    test['status']='infeasible' if test['fits_budget'] is False or not chosen['sample_sufficient'] else 'unresolved'
    if plan['status']=='optimal':plan['status']='qualified'
    plan['schedule_review']=schedule
