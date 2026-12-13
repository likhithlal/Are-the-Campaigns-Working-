"""Offline fit checks on the actual wire representation and output reservation."""
from collections import defaultdict
from .exact_json import dumps


def compact_sources(pack):
    """Columnar source records retain every field, null and original source locator."""
    groups = defaultdict(list)
    for source in pack['sources']:
        columns = tuple(sorted(source['fields']))
        groups[source['path'], source['table'], columns].append([
            source['source_id'], source['row_number'], source.get('applicability'),
            *[source['fields'][key] for key in columns]])
    result = {k:v for k,v in pack.items() if k not in {'sources','creative_observations'}}
    result['source_tables'] = [
        {'path':path,'table':table,'columns':['source_id','row_number','applicability',*columns],'rows':rows}
        for (path,table,columns),rows in sorted(groups.items())]
    # Machine-verification hashes, decode settings and derivative records remain
    # retrievable through observation_id. Retain coverage boundaries and actual PTS.
    result['observed_coverage'] = [
        {'id':o['observation_id'],'asset':o['asset_sha256'],'region':o['region'],
         'type':o['coverage']['type'],'window_ms':o['coverage']['parameters'].get('window_ms'),
         'audio':o['coverage']['audio_status'],
         'original_ms':[f['actual_original_ms'] for f in o['coverage'].get('frames',[])],
         'view_events':o['provenance']['view_event_ids']} for o in pack['creative_observations']]
    return result


def assess(payload, input_ceiling):
    wire_bytes = len(dumps(payload).encode('utf-8'))
    bound = wire_bytes + 512
    return {'rendered_utf8_bytes':wire_bytes,'input_upper_bound':bound,'input_allowance':input_ceiling,
            'output_allowance':payload['max_output_tokens'],'total_reserved_bound':bound+payload['max_output_tokens'],
            'status':'proven_fit' if bound<=input_ceiling else 'fit_unproven_dispatch_blocked',
            'method':'UTF-8 bytes of entire serialized request plus 512 envelope tokens. Conservative bound, not exact tokenizer count.'}


def load_offline_tokenizer(vocabulary):
    """Load only caller-provided bytes with the upstream o200k_base digest."""
    import base64
    from hashlib import sha256
    from pathlib import Path
    import tiktoken
    from tiktoken_ext import openai_public
    raw=Path(vocabulary).read_bytes()
    if sha256(raw).hexdigest()!='446a9538cb6c348e3516120d7c08b09f57c36495e2acfffe59a5bf8b0cfb1a2d':
        raise ValueError('Incorrect offline o200k_base vocabulary digest')
    ranks={base64.b64decode(token,validate=True):int(rank) for token,rank in (line.split() for line in raw.splitlines())}
    # Use the installed constructor's regex and special tokens. Substitute a
    # private local function namespace so simultaneous readers cannot fetch or race.
    from types import FunctionType
    constructor=openai_public.o200k_base
    local=FunctionType(constructor.__code__,{**constructor.__globals__,'load_tiktoken_bpe':lambda *a,**kw:ranks})
    return tiktoken.Encoding(**local())


def measured_fit(payload, ceiling, tokenizer):
    result=assess(payload,ceiling)
    count=len(tokenizer.encode_ordinary(dumps(payload)))
    result.update(wire_o200k_tokens=count, estimated_input_with_margin=count+512,
                  tokenizer='o200k_base, original UTF-8 Responses envelope',
                  estimated_total_with_output=count+512+payload['max_output_tokens'],
                  estimate_status='within_reviewed_input_estimate' if count+512<=ceiling else 'exceeds_reviewed_input_estimate',
                  limitation='Wire text tokenization is exact for these bytes. Provider-internal formatting and billed usage are unavailable offline.')
    return result


def share_repeated_text(document):
    """Lossless shared-string table for source spans and repeated prose."""
    from collections import Counter
    counts=Counter()
    def visit(node):
        if isinstance(node,dict):
            for value in node.values():visit(value)
        elif isinstance(node,list):
            for value in node:visit(value)
        elif isinstance(node,str) and len(node)>=48:counts[node]+=1
    # The canonical round trip normalizes dataclasses and tuples before interning.
    from .ledger_validation import strict_loads
    tree=strict_loads(dumps(document))
    visit(tree)
    table=sorted(k for k,count in counts.items() if count>1)
    indexes={v:i for i,v in enumerate(table)}
    def replace(node):
        if isinstance(node,str) and node in indexes:return {'$text':indexes[node]}
        if isinstance(node,dict):
            if set(node)=={'$text'}:raise ValueError('Source contains reserved interning marker')
            return {k:replace(v) for k,v in node.items()}
        if isinstance(node,list):return [replace(v) for v in node]
        return node
    return {'encoding':'Each singleton {$text:index} refers to the exact string in strings[index]. Expand when quoting sources.',
            'strings':table,'document':replace(tree)}
