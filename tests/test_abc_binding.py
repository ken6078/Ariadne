import unittest

from agent_framework import CausalRecoveryLogic, ResourceDrivenDispatcher, VerificationAuditor
from agent_framework.ports import IAuditor, IDispatcher, IRecoveryLogic


class TestABCBinding(unittest.TestCase):
    def test_dispatcher_and_recovery_and_auditor_implement_interfaces(self):
        self.assertIsInstance(ResourceDrivenDispatcher(), IDispatcher)
        self.assertIsInstance(CausalRecoveryLogic(), IRecoveryLogic)
        self.assertIsInstance(VerificationAuditor(), IAuditor)

    def test_incomplete_interface_implementation_raises_type_error(self):
        class BrokenDispatcher(IDispatcher):
            pass

        class BrokenRecovery(IRecoveryLogic):
            pass

        class BrokenAuditor(IAuditor):
            pass

        with self.assertRaises(TypeError):
            BrokenDispatcher()

        with self.assertRaises(TypeError):
            BrokenRecovery()

        with self.assertRaises(TypeError):
            BrokenAuditor()


if __name__ == "__main__":
    unittest.main()
