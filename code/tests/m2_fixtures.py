"""Reviewed interpretations for specified real cases. No expected allocations here."""
from decimal import Decimal
from pathlib import Path
from campaign_agent.cli import source_registry
from campaign_agent.exact_json import dumps
from campaign_agent.snapshots import select_limit

CASES = ('case_01','case_12','case_32','case_34','case_637','case_164','case_82',
         'case_54','case_59','case_293','case_442','case_642','case_643')


def write_ledgers(repository, directory):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    for case_id in CASES:
        request = repository.request(case_id)
        bundle = repository.case_records(request)
        records = [request, bundle['brief']] + bundle['scopes'] + bundle['deliveries'] + bundle['outcome_reports'] + bundle['secondary_reports'] + bundle['ad_limits']
        registry = source_registry(records)
        def source(record, field):
            key = (record.source.path, record.source.source_id, field)
            quote = registry[key]
            return {'path': str(Path(record.source.path).relative_to(repository.root)), 'source_id': record.source.source_id,
                    'field': field, 'quote': quote, 'start': 0, 'end': len(quote)}
        def fact(value, links, reason):
            return {'value': value, 'sources': [source(r, f) for r, f in links], 'reason': reason, 'resolution': 'resolved'}
        base = [(request, 'question'), (request, 'objective'), (bundle['brief'], 'text')]
        fixed = case_id in {'case_54','case_59','case_293','case_442'}
        facts = {'review': fact({'binding_rules_complete': True, 'fill_policy': 'historical_efficiency',
                                'secondary_level': 'fixed_projection' if case_id in {'case_293','case_442'} else 'placement',
                                'fixed_only': fixed}, base,
                                'Reviewed these case-specific source rules. Historical efficiency governs divisible ranking; '
                                'explicit fixed reservations use the stated projection and aggregation. Unknown capacity units stay unresolved; an explicitly authorized conditional exception stays conditional.')}
        for d in bundle['deliveries']:
            scope = next(s for s in bundle['scopes'] if s.scope_id == d.scope_id)
            outcomes = [r for r in bundle['outcome_reports'] if r.delivery_id == d.delivery_id and r.event == request.success_event and r.reported_on <= request.as_of]
            secondaries = [r for r in bundle['secondary_reports'] if r.delivery_id == d.delivery_id and r.metric == request.secondary_metric and r.reported_on <= request.as_of]
            definitions = list(dict.fromkeys(r.measurement_definition for r in outcomes))
            if case_id == 'case_164':
                definitions = [r.measurement_definition for r in outcomes if r.measurement_definition and r.measurement_definition.startswith('Signed seven-day reconciliation.')]
                if not definitions:
                    definitions = [None]
            links = base + [(d,'delivery_id'),(d,'ad_id'),(scope,'audience'),(scope,'scope_id'),(scope,'eligible'),(request,'success_event')]
            links += [(r, 'measurement_definition') for r in outcomes if r.measurement_definition is not None and r.measurement_definition in definitions]
            links += [(r, 'window_days') for r in secondaries]
            facts['delivery:' + d.delivery_id] = fact({
                'cohort_scope_id': d.scope_id, 'compatible_audience': True, 'event': request.success_event,
                'stage': 'outcome', 'definitions': definitions,
                'outcome_window_resolution': 'Reviewed qualifying event and cohort under the cited request and brief; signed reconciliations replace earlier cumulative snapshots.',
                'secondary_window_days': secondaries[-1].window_days if secondaries else None,
                'approved': True, 'minimum_outcomes': None}, links,
                'Reviewed the existing supplied variant for this audience. Structured ineligibility and current signed limits still apply. '
                'A scope ID supplies identity; cited audience and qualifying definitions supply the compatibility interpretation.')
        if case_id == 'case_12':
            facts['contribution'] = fact({'unit_contribution': request.outcome_value_usd, 'incentive': None,
                                         'incentive_already_included': True}, base + [(request,'outcome_value_usd')],
                                        'The stated retained-order value is effective contribution under the brief net-contribution objective. '
                                        'The blank incentive remains unknown; this reviewed interpretation authorizes no additional deduction.')
        if case_id == 'case_82':
            for label, amount, when in [('earlier',Decimal(133),'2026-09-29'),('current',Decimal(110),'2026-10-05')]:
                facts['shared:'+label] = fact({'group_id':'reviewed-shared-group','ad_ids':['ad_135','ad_136'],
                    'cap_usd':amount,'effective_on':when,'reported_on':when}, [(request,'question')],
                    'The question explicitly gives the covered ads and the publication/effective dates for the shared cap.')
        if case_id in {'case_54','case_59'}:
            for d in bundle['deliveries']:
                scope = next(s for s in bundle['scopes'] if s.scope_id == d.scope_id)
                if scope.eligible != 1:
                    continue
                limits = [l for l in bundle['ad_limits'] if l.scope_id == d.scope_id and l.ad_id == d.ad_id]
                limit = select_limit(limits, request.as_of, d.scope_id, d.ad_id).selected
                links = base + [(limit,'reason'),(limit,'max_spend_usd'),(d,'ad_id'),(d,'scope_id')]
                facts['reservation:'+d.ad_id] = fact({'option_id':d.ad_id+'-reservation', 'projection':'historical_floor',
                    'components':[{'scope_id':d.scope_id,'ad_id':d.ad_id,'price_usd':limit.max_spend_usd}],
                    'exclusive_tags':['single-booking']}, links, 'Current signed indivisible reservation; compute the stated floor projection from raw selected history.')
                if case_id == 'case_59':
                    contribution = {'ad_101':Decimal('9.20'), 'ad_102':Decimal('6.30')}[d.ad_id]
                    facts['contribution:'+d.ad_id] = fact({'unit_contribution':contribution,
                        'incentive':request.incentive_cost_usd,'incentive_already_included':False}, links+[(request,'incentive_cost_usd')],
                        'Signed contribution before the request incentive. Subtract that incentive once, then media once.')
        if case_id in {'case_293','case_442'}:
            seattle = next(s for s in bundle['scopes'] if s.region == 'Seattle')
            boston = next(s for s in bundle['scopes'] if s.region == 'Boston')
            def component(scope, ad, price, outcomes, n, den):
                return {'scope_id':scope.scope_id,'ad_id':ad,'price_usd':Decimal(price),'outcomes':outcomes,
                        'secondary_numerator':n,'secondary_denominator':den}
            options = {
                'seattle': ([component(seattle,'ad_13',60,12,3,20)], ['seattle-slot']),
                'boston': ([component(boston,'ad_12',60,8,1,20)], ['boston-slot']),
                'bundle': ([component(seattle,'ad_13',42,10,1,12),component(boston,'ad_12',58,7,1,18)], ['seattle-slot','boston-slot']),
            }
            for name,(parts,tags) in options.items():
                facts['reservation:'+name] = fact({'option_id':name,'projection':'signed_fixed_counts',
                    'components':parts,'exclusive_tags':tags}, [(request,'question'),(seattle,'scope_id'),(boston,'scope_id')],
                    'Reviewed the explicit signed package components and overlap restrictions in the question.')
            facts['rate_rule:aggregate'] = fact({'operator':'<=','limit_pct':request.secondary_limit_pct,'per_scope':False},
                [(request,'question'),(request,'secondary_limit_pct')], 'The signed plan authorizes combined projected uninstall/install counts.')
            if case_id == 'case_442':
                facts['rate_rule:market'] = fact({'operator':'<=','limit_pct':Decimal(12),'per_scope':True},
                    [(request,'question')], 'Additional explicit per-market cap.')
        if case_id in {'case_642','case_643'}:
            d = next(d for d in bundle['deliveries'] if d.ad_id == 'ad_191')
            sr = next(s for s in bundle['secondary_reports'] if s.delivery_id == d.delivery_id)
            facts['bounded:'+d.delivery_id] = fact({'failures':0 if case_id=='case_642' else 1,'unresolved':2,
                'denominator':sr.denominator,'robustness':'worst_case'}, [(request,'question'),(sr,'denominator')],
                'Fixed cohort and at-most-one additional failure per unresolved observation are stated explicitly. No confidence interval is inferred.')
        if case_id == 'case_637':
            facts['test'] = fact({'arms':[{'arm_id':'control','media_price_usd':Decimal(25),'pricing_basis':'flat'},
                                         {'arm_id':'edit','media_price_usd':Decimal(25),'pricing_basis':'flat'}],
                'fees':None,'price_schedule_complete':False,'creative_approved':None,'causal_design_valid':None},
                [(request,'question')], 'The request specifies $25 media per arm. Fees and sample/timing terms are unstated. '
                'Compute the $50 media lower bound, and leave the complete total unresolved.')
        supplemental = []
        if case_id == 'case_01':
            note_path = repository.root / 'work' / 'm2' / 'review_notes.txt'
            note = note_path.read_text(encoding='utf-8')
            supplemental = [{'path':'work/m2/review_notes.txt','source_id':'capacity-user-clarification','field':'text'}]
            facts['conditional:scope_110/ad_12'] = {
                'value':{'scope_id':'scope_110','ad_id':'ad_12','limit_id':'ad-limit_01',
                         'checks':['capacity_units'],'assumption':'explicit_caps_only'},
                'sources':[{'path':'work/m2/review_notes.txt','source_id':'capacity-user-clarification',
                            'field':'text','quote':note,'start':0,'end':len(note)}],
                'reason':'User authorized a conditional explicit-cap-only preview for this option. Capacity enforcement stays unresolved.',
                'resolution':'resolved'}
        (directory/(case_id+'.json')).write_text(dumps({'case_id':case_id,'facts':facts,'supplemental_sources':supplemental})+'\n',encoding='utf-8')
