"""Adapters connect independently read AUT outcomes to the boolean contract.

The generic generator/executor never imports application routes or entity types.
"""


class ReadbackEvidence:
    """Wrap an existing independent persistence reader (not an HTTP status check).

    factory() must capture a fresh before-state and correlate expected inputs,
    ownership and newly created identifiers, as core.form_persistence readers do.
    Only the derived boolean reaches the workflow index; raw evidence stays out.
    """
    facts = {'baseline_available':'precondition', 'result_readback':'business'}

    def __init__(self, factory, *, result_fact="result_readback"):
        self.factory = factory
        self.result_fact = result_fact
        self.facts = {"baseline_available":"precondition", result_fact:"business"}

    def before(self):
        self.reader = self.factory()
        return {'baseline_available': self.reader.initial is not None, self.result_fact: False}

    def after(self):
        return {'baseline_available': self.reader.initial is not None,
                self.result_fact: self.reader() == 'verified'}


class CallableReadbackEvidence:
    """Observe an existing independent task reader before and after exploration.

    A pre-existing expected result cannot prove a new successful operation.
    This wrapper does not turn UI/executor callbacks into independent evidence.
    """
    facts = {'result_initially_absent':'precondition', 'result_readback':'business'}

    def __init__(self, reader):
        self.reader = reader

    def before(self):
        self.absent = self.reader() != 'verified'
        return {'result_initially_absent': self.absent, 'result_readback': False}

    def after(self):
        return {'result_initially_absent': self.absent,
                'result_readback': self.absent and self.reader() == 'verified'}
