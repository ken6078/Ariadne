"""Allocate a future 20-block/workflow A/B/C study; no tasks are executed."""
import argparse
import itertools
import random
from pathlib import Path
from experiments.po_reuse.evaluate import write


def main():
    p=argparse.ArgumentParser();p.add_argument('root',type=Path);p.add_argument('--pairs',type=int,default=20);a=p.parse_args()
    if a.pairs<20:raise ValueError('Initial confirmatory target is >=20 pairs per workflow')
    rng=random.Random(20261206);blocks=[]
    methods={
        'A':dict(label='Original CovWebAgent',po=dict(PO_TRACE_ENABLED='0',PO_GENERATION_ENABLED='0',PO_REUSE_ENABLED='0'),memory='disable all reads/writes via verified experiment instrumentation'),
        'B':dict(label='ComponentInteractionMemory',po=dict(PO_TRACE_ENABLED='0',PO_GENERATION_ENABLED='0',PO_REUSE_ENABLED='0'),memory='cold learning, transfer actual original memory to fresh warm context'),
        'C':dict(label='Evidence-Aware PO',po=dict(PO_TRACE_ENABLED='1',PO_GENERATION_ENABLED='1',PO_REUSE_ENABLED='1',PO_RUNTIME_POLICY='context'),memory='production fallback'),
    }
    for workflow in ('project','board','list'):
        orders=list(itertools.permutations('ABC'));rng.shuffle(orders)
        sequence=[orders[i%len(orders)] for i in range(a.pairs)];rng.shuffle(sequence)
        for pair,order in enumerate(sequence,1):
            blocks.append(dict(block_id=f'{workflow}-{pair:03d}',workflow=workflow,method_order=order,status='planned-not-launched',
                initial_snapshot_sha256=None,fixture_resource_ids=None,phases=['cold','warm'],
                task_values={'cold':f'Evaluation {workflow} {pair:03d} cold','warm':f'Evaluation {workflow} {pair:03d} warm'},
                note='Same goal/data within a block across all methods; fresh resource topology per independent block, same snapshot across its methods'))
    rng.shuffle(blocks)
    target=a.root/'confirmatory-plan.json'
    if target.exists():raise ValueError('Allocation already exists')
    write(target,dict(seed=20261206,ready_to_execute=False,reason='method-preflight.json blockers unresolved',pairs_per_workflow=a.pairs,
        methods=methods,blocks=blocks,budget=dict(minutes=3,steps=80),browser_context='fresh per phase',analysis='protocol in EXPERIMENT_DESIGN.md'))

if __name__=='__main__':main()
