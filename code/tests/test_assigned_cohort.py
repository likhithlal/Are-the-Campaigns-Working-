import unittest
from campaign_agent.semantic_extraction import assigned_cohort


class AssignmentProof(unittest.TestCase):
    def test_exact_two_arm_population(self):
        rows={'s':dict(eligible='1',audience='Returning shoppers',region='West'),
              'a':dict(scope_id='s'),'b':dict(scope_id='s')}
        for key,phrase in [('a','drew its control group at random from'),('b','received a randomized share of')]:
            rows[key+'link']=dict(comparison_id='test',delivery_id=key,
                held_fixed='Both arms shared audience eligibility, placement and dates.',
                assignment_method=f'Arm {key.upper()} {phrase} “Returning shoppers”. Brand ran this ad in West on 2026-01-02.')
        self.assertEqual(assigned_cohort(rows,'b'),['alink','blink'])
        rows['b']['scope_id']='different'
        self.assertFalse(assigned_cohort(rows,'a'))
        rows['b']['scope_id']='s'
        rows['blink']['assignment_method']=rows['blink']['assignment_method'].replace('Returning','New')
        self.assertFalse(assigned_cohort(rows,'a'))

    def test_reviewed_identical_client_scope(self):
        from campaign_agent.recover_saved import same_cohort
        scope=dict(eligible='1',audience='Returning shoppers',case_id='c')
        ad=dict(ad_source='campaign',campaign_id='campaign')
        delivery=dict(scope_id='s',ad_id='ad',delivery_date='2026-01-02')
        rows={'s':scope,'t':scope,'ad':ad,'a':delivery,'b':dict(delivery)}
        pack=dict(case_id='c',campaign_id='campaign',as_of='2026-01-02',
                  sources=[dict(source_id=k,fields=v) for k,v in rows.items()])
        other=dict(audience=False,suitable=False,approved=False)
        wire=dict(issues=[],decisions=dict(delivery_a=dict(audience=True),delivery_b=other))
        rows['b']['scope_id']='t'
        self.assertFalse(same_cohort(pack,wire))
        rows['b'].update(scope_id='s',delivery_date='2026-01-01')
        self.assertFalse(same_cohort(pack,wire))
        rows['b']['delivery_date']=delivery['delivery_date']
        self.assertEqual(same_cohort(pack,wire)['b']['reviewed'],['a'])
        self.assertEqual(other,dict(audience=True,suitable=False,approved=False))

    def test_crop_needs_explicit_authority(self):
        from types import SimpleNamespace
        from campaign_agent.semantic_extraction import signed_render
        atom=dict(source=dict(source_id='c'),unit='percent',value=75)
        compiler=SimpleNamespace(cid='c',question='A signed placement crop displays the top 75%, copy and CTA unchanged.',
                                 e=dict(active_limits=[],quantities={'N1':atom}))
        d=dict(task='creative',ad='a',render='full_image_locked',original_conforms=False,retained_pct=None)
        self.assertEqual(signed_render(compiler,d)['retained_pct'],'N1')
        compiler.question='The top 75% is discussed.'
        self.assertEqual(signed_render(compiler,d),d)
        compiler.question='It must run in full because production is locked.'
        self.assertEqual(signed_render(compiler,dict(d,render='top_fraction_crop')),d)

    def test_fixed_audit_handoff(self):
        from types import SimpleNamespace
        from campaign_agent.semantic_extraction import routing_audit
        q=('A fixed 10-checkout cohort: 8 have been adjudicated and two are unresolved. '
           'The audit handoff records 1 misroutes among the 8 adjudicated. '
           'Require the Spanish variant’s worst-case rate.')
        rows={'s':dict(language='es-US'),'r':dict(denominator='10'),
              'arm':dict(delivery_id='d',changed_element='The treatment in East. Primary ad copy language from English to Spanish.')}
        def atom(word,n):
            return dict(offset=q.index(word),value=n,source=dict(source_id='c',field='question'),unit='count')
        c=SimpleNamespace(question=q,cid='c',rows=rows,
            inv=dict(deliveries={'d':dict(eligible=True,scope_id='s',secondary_reports=['r'])}),
            e=dict(quantities={'X':atom('two',2),'Y':atom('1 misroutes',1)}))
        self.assertEqual(routing_audit(c,{}),dict(batch='d',failures='Y',unresolved='X'))
        rows['r']['denominator']='12'
        self.assertEqual(routing_audit(c,{}),{})

    def test_rejected_peer_requires_compiled_mismatch(self):
        from types import SimpleNamespace
        from campaign_agent.semantic_extraction import resolved_review
        ref=dict(goal_matches=False,audience_matches=False)
        c=SimpleNamespace(question='Can this set an engagement target?',references={'peer':ref})
        issue=dict(task='reference:peer',state='conflicting',
                   reason='A different campaign goal and audience, not a comparable benchmark')
        self.assertTrue(resolved_review(issue,c,[]))
        ref['goal_matches']=None
        self.assertFalse(resolved_review(issue,c,[]))
        ref['goal_matches']=False
        c.question='Fund only if the benchmark is comparable.'
        self.assertFalse(resolved_review(issue,c,[]))

    def test_later_reconciliation_must_be_final_at_cutoff(self):
        from types import SimpleNamespace
        from campaign_agent.semantic_extraction import resolved_review
        definition='Final unique qualifying outcomes after reconciliation.'
        rows={'s':dict(eligible='1',case_id='c'),
              'old':dict(event='order',stage='outcome',count=None,reported_on='2026-01-01',settles_on='2026-01-03'),
              'new':dict(event='order',stage='outcome',count='0',reported_on='2026-01-04',settles_on=None,
                         measurement_definition=definition)}
        c=SimpleNamespace(cid='c',rows=rows,pack=dict(as_of='2026-01-04'),
            selectors={'delivery_1':dict(cohort_scope_id='s',event='order',definitions=[definition])},
            inv=dict(deliveries={'delivery_1':dict(outcome_reports=['old','new'])}))
        issue=dict(task='delivery_delivery_1',state='conflicting',reason='delivery_1 timing/settlement conflict')
        self.assertTrue(resolved_review(issue,c,[]))
        c.pack['as_of']='2026-01-03'
        self.assertFalse(resolved_review(issue,c,[]))
        c.pack['as_of']='2026-01-04'
        rows['new']['count']=None
        self.assertFalse(resolved_review(issue,c,[]))

    def test_scope_review_needs_exact_brief_and_match(self):
        from unittest.mock import patch
        from campaign_agent import cohort_review as cr
        fields=cr.obj(s=cr.obj(audience=cr.enum('Returning customers'),fit=cr.enum('match','unknown'),
                               brief_sentence=dict(type='string')))
        quote='The campaign targets returning customers.'
        data=dict(brief=quote,scopes={'s':dict(deliveries=['delivery_1'])})
        trace=dict(pack_hash='abc',accounting=dict(accounting_status='reported'),raw_response={})
        wire=dict(decisions={'delivery_delivery_1':dict(audience=False,approved=False)})
        answer=dict(s=dict(audience='Returning customers',fit='unknown',brief_sentence=quote))
        with patch.object(cr,'material',return_value=(fields,data)),patch.object(cr,'parse_response',return_value=answer):
            self.assertFalse(cr.bind(dict(pack_hash='abc'),wire,trace))
            answer['s'].update(fit='match',brief_sentence='The campaign targets all customers.')
            self.assertFalse(cr.bind(dict(pack_hash='abc'),wire,trace))
            answer['s']['brief_sentence']=quote
            self.assertTrue(cr.bind(dict(pack_hash='abc'),wire,trace))
            self.assertEqual(wire['decisions']['delivery_delivery_1'],dict(audience=True,approved=False))
